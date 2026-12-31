"""
Authentication routes.

Endpoints:
- GET  /login          - Branded login page (username or email + password).
- POST /login          - Authenticate via Supabase, create session, redirect by role.
- POST /login/supabase - Exchange a verified Supabase browser session (handoff
                         from the Admin Panel) for a Flask portal session.
- POST /logout         - Sign out from Supabase, clear local session, revoke tokens.
- GET  /session-status - Return current session status (authenticated user or none).
- POST /refresh        - Refresh the stored Supabase access token.

Public routes: no authentication required.
Protected routes: guarded by the central auth before_request in web/app.py.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import quote

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

import core
from core.auth import (
    authenticate_user,
    create_session,
    validate_session,
    revoke_session,
    create_offline_lease,
    validate_offline_lease,
    revoke_offline_leases,
    upsert_user_cache,
    get_user_cache,
    set_user_active,
    is_authentication_enabled,
    _device_id,
)
from core.config import OFFLINE_LEASE_HOURS
import cloud_sync

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__)

PORTAL_NAME = "Robi Credit operations (International Roaming)"
DEVELOPER_NAME = "Shanjoy Shil"
DEVELOPER_EMAIL = "shillsanjoy87@gmail.com"

_ALLOWED_ROLES = ("admin", "user")
_SAFE_NEXT_MAX_LENGTH = 2048

INVALID_CREDENTIALS_MESSAGE = "Invalid username or password. Please check your details and try again."
INACTIVE_ACCOUNT_MESSAGE = "Your account has been deactivated. Please contact an administrator."
UNAUTHORIZED_MESSAGE = "Your account is not authorized to access this portal."
EXPIRED_SESSION_MESSAGE = "Your session has expired. Please sign in again."
LOGGED_OUT_MESSAGE = "You have been signed out successfully."


def _now_ts() -> int:
    return int(time.time())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _accepts_html() -> bool:
    """True only when the client explicitly accepts an HTML page (browsers).

    ``accept_mimetypes.best`` is unreliable here: with Chrome's form/navigation
    Accept header it can return ``application/signed-exchange; v=b3`` instead of
    ``text/html``, and it treats wildcard-only ``*/*`` API clients as HTML.
    """
    return any(
        value in ("text/html", "application/xhtml+xml") and quality > 0
        for value, quality in request.accept_mimetypes
    )


def _wants_json_response() -> bool:
    """JSON is the default; only explicit browser HTML requests get HTML pages."""
    if request.is_json:
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    if request.path.startswith("/api/"):
        return True
    return not _accepts_html()


def _template_context(**overrides: Any) -> Dict[str, Any]:
    context: Dict[str, Any] = {
        "portal_name": PORTAL_NAME,
        "developer_name": DEVELOPER_NAME,
        "developer_email": DEVELOPER_EMAIL,
        "error": None,
        "error_code": "",
        "identifier": "",
        "remember": True,
        "next_url": "",
        "notice": None,
        "notice_kind": "",
        "auth_enabled": is_authentication_enabled(),
    }
    context.update(overrides)
    return context


def _safe_next(target: Any) -> str:
    """Allow only same-origin relative redirect targets."""
    if not target:
        return ""
    value = str(target).strip()
    if not value or len(value) > _SAFE_NEXT_MAX_LENGTH:
        return ""
    if not value.startswith("/") or value.startswith("//") or value.startswith("/\\"):
        return ""
    if "\\" in value or any(ord(ch) < 32 for ch in value):
        return ""
    path = value.split("?", 1)[0].split("#", 1)[0]
    if path in ("/login", "/login/supabase", "/logout"):
        return ""
    return value


def _normal_user_home(next_url: str = "") -> str:
    safe = _safe_next(next_url)
    if safe:
        return safe
    try:
        return url_for("dashboard.dashboard", team="ir")
    except Exception:
        return "/dashboard?team=ir"


def _admin_panel_url(path: str = "") -> str:
    base = (core.config.ADMIN_PANEL_URL or "").strip().rstrip("/")
    if not base:
        return ""
    return f"{base}{path}"


def _redirect_for_role(role: str, next_url: str, access_token: str,
                       refresh_token: str, remember: bool,
                       allow_admin_handoff: bool = True) -> str:
    """Role-based destination after a successful sign-in."""
    if role == "admin" and allow_admin_handoff:
        panel_login = _admin_panel_url("/login")
        if panel_login:
            fragment = (
                f"access_token={quote(access_token or '', safe='')}"
                f"&refresh_token={quote(refresh_token or '', safe='')}"
                f"&remember={'1' if remember else '0'}&handoff=1"
            )
            return f"{panel_login}#{fragment}"
    return _normal_user_home(next_url)


def _parse_remember(data: Any, is_json: bool) -> bool:
    if data is None:
        return True
    value = data.get("remember", True if is_json else None)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return False
    return bool(value)


def _login_notice(args: Any) -> tuple[Optional[str], str]:
    if args.get("logged_out"):
        return LOGGED_OUT_MESSAGE, "success"
    if args.get("expired"):
        return EXPIRED_SESSION_MESSAGE, "warning"
    if args.get("inactive"):
        return INACTIVE_ACCOUNT_MESSAGE, "error"
    if args.get("unauthorized"):
        return UNAUTHORIZED_MESSAGE, "error"
    return None, ""


def _login_failure(message: str, code: str, status: int, wants_json: bool,
                   identifier: str = "", remember: bool = True,
                   next_url: str = ""):
    if wants_json:
        return jsonify({"success": False, "error": message, "code": code}), status
    return render_template(
        "login.html",
        **_template_context(
            error=message,
            error_code=code,
            identifier=identifier,
            remember=remember,
            next_url=next_url,
        ),
    ), status


def _set_flask_session(user_id: str, username: str, role: str, device_id: str,
                       session_id: str, email: str = "", remember: bool = True) -> None:
    session["user_id"] = user_id
    session["username"] = username
    session["role"] = role
    session["email"] = email
    session["device_id"] = device_id
    session["session_id"] = session_id
    session["remember"] = bool(remember)
    # Remember Me = persistent cookie; unchecked = browser-session cookie.
    session.permanent = bool(remember)


def _stored_tokens(result: Dict[str, Any]) -> Dict[str, Any]:
    try:
        expires_in = int(result.get("expires_in") or 0)
    except (TypeError, ValueError):
        expires_in = 0
    if expires_in <= 0:
        expires_in = 3600
    return {
        "access_token": result.get("access_token"),
        "refresh_token": result.get("refresh_token"),
        "expires_in": expires_in,
        "expires_at": _now_ts() + expires_in,
    }


def _read_stored_tokens(user_id: str) -> Optional[Dict[str, Any]]:
    raw = core.auth.cm_read_secret(f"tokens/{user_id}")
    if not raw:
        return None
    try:
        tokens = json.loads(raw)
    except Exception:
        return None
    return tokens if isinstance(tokens, dict) else None


def get_valid_access_token(user_id: str) -> Optional[str]:
    """Return a usable Supabase access token, refreshing it when near expiry."""
    if not user_id:
        return None
    tokens = _read_stored_tokens(user_id)
    if not tokens:
        return None
    access = tokens.get("access_token")
    refresh = tokens.get("refresh_token")
    try:
        expires_at = int(tokens.get("expires_at") or 0)
    except (TypeError, ValueError):
        expires_at = 0
    if access and (not expires_at or _now_ts() < expires_at - 60):
        return access
    if refresh:
        refreshed = cloud_sync.cloud_refresh_session(refresh)
        if refreshed and refreshed.get("access_token"):
            updated = _stored_tokens({
                "access_token": refreshed["access_token"],
                "refresh_token": refreshed.get("refresh_token") or refresh,
                "expires_in": refreshed.get("expires_in", 0),
            })
            core.auth.cm_write_secret(f"tokens/{user_id}", json.dumps(updated))
            return updated["access_token"]
    # Fail closed once the access token has actually expired.
    if expires_at and _now_ts() >= expires_at:
        return None
    return access


def revalidate_user_session(user_ctx: Dict[str, Any]) -> str:
    """Re-check an authenticated session against the user's Supabase profile.

    Returns "active", "inactive" (revoke immediately) or "unknown" (Supabase
    unreachable; the local offline lease keeps the session usable).
    """
    user_id = str(user_ctx.get("user_id") or "")
    username = str(user_ctx.get("username") or "")
    if not user_id:
        return "unknown"
    cached = get_user_cache(username) if username else None
    if cached and cached.get("user_id") == user_id and not cached.get("is_active", False):
        return "inactive"
    access_token = get_valid_access_token(user_id)
    if not access_token:
        return "unknown"
    profile = cloud_sync.cloud_get_profile(user_id, access_token)
    if profile is None:
        return "unknown"
    if not profile.get("is_active", False):
        if username:
            set_user_active(username, False)
        return "inactive"
    role = str(profile.get("role") or user_ctx.get("role") or "user")
    profile_username = profile.get("username") or username
    if profile_username:
        upsert_user_cache(
            profile_username,
            user_id,
            profile.get("email") or "",
            role,
            True,
        )
    return "active"


def _establish_session(result: Dict[str, Any], profile: Dict[str, Any], remember: bool,
                       next_url: str, allow_admin_handoff: bool = True) -> str:
    """Persist tokens, create local session + offline lease, set Flask session."""
    user_id = result["user_id"]
    access_token = result["access_token"]
    refresh_token = result.get("refresh_token") or ""
    username = profile.get("username") or result.get("username_hint") or ""
    role = str(profile.get("role") or "user").strip().lower()
    email = profile.get("email") or result.get("login_email") or ""

    # Tokens live only in Windows Credential Manager, never in the cookie.
    core.auth.cm_write_secret(f"tokens/{user_id}", json.dumps(_stored_tokens(result)))
    upsert_user_cache(username, user_id, email, role, True)

    device_id = _device_id()
    session_id, _ = create_session(
        user_id=user_id,
        username=username,
        role=role,
        device_id=device_id,
    )
    create_offline_lease(
        user_id=user_id,
        device_id=device_id,
        user_active=True,
        hours=OFFLINE_LEASE_HOURS,
    )

    session.clear()
    _set_flask_session(user_id, username, role, device_id, session_id,
                       email=email, remember=remember)
    session["verified_at"] = _now_ts()

    # Record Login metadata (non-blocking; no PII/passwords stored).
    try:
        from core.report_history import record_activity
        record_activity(session, activity_type="Login", category="System", input_filename=None)
    except Exception:
        pass

    # Flush any previously queued offline history for this user on sign-in.
    try:
        cloud_sync.trigger_history_sync()
    except Exception:
        pass

    return _redirect_for_role(role, next_url, access_token, refresh_token,
                              remember, allow_admin_handoff=allow_admin_handoff)


def _public_user(result: Dict[str, Any], profile: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "user_id": result["user_id"],
        "username": profile.get("username") or "",
        "role": str(profile.get("role") or "user").strip().lower(),
        "email": profile.get("email") or result.get("email") or "",
    }


@auth_bp.route("/login", methods=["GET"])
def login_page():
    """Render the branded portal login page."""
    if not is_authentication_enabled():
        return redirect(url_for("entry_portal"))

    session_id = session.get("session_id")
    if session_id and validate_session(session_id):
        if session.get("role") == "admin":
            panel_dashboard = _admin_panel_url("/dashboard")
            if panel_dashboard:
                return redirect(panel_dashboard)
        return redirect(_normal_user_home(request.args.get("next")))

    notice, notice_kind = _login_notice(request.args)
    return render_template(
        "login.html",
        **_template_context(
            next_url=_safe_next(request.args.get("next")),
            notice=notice,
            notice_kind=notice_kind,
        ),
    )


@auth_bp.route("/login", methods=["POST"])
def login():
    """Authenticate a user with username or email + password.

    JSON body: { "username": "jdoe" | "jdoe@example.com", "password": "...", "remember": true }
    JSON returns: { "success": True, "user": {...}, "redirect": "/..." }
    HTML form posts get a 303 redirect (or the login page with an error).
    """
    wants_json = _wants_json_response()
    if not is_authentication_enabled():
        return _login_failure("Authentication is not enabled.", "auth_disabled", 503, wants_json)

    is_json = request.is_json
    data = request.get_json(silent=True) if is_json else request.form
    if data is None:
        data = {}

    identifier = str(
        data.get("username") or data.get("identifier") or data.get("email") or ""
    ).strip()
    password = str(data.get("password") or "")
    remember = _parse_remember(data, is_json)
    next_url = _safe_next(data.get("next") or request.args.get("next"))

    if not identifier or not password:
        message = (
            "Enter your username or email and password."
            if not identifier
            else "Enter your password."
        )
        return _login_failure(message, "validation_error", 400, wants_json,
                              identifier, remember, next_url)

    # Authenticate via Supabase (anon key). Accepts username or email.
    result = authenticate_user(identifier, password)
    if result is None:
        return _login_failure(INVALID_CREDENTIALS_MESSAGE, "invalid_credentials", 401,
                              wants_json, identifier, remember, next_url)
    if result.get("error_code") == "user_banned":
        return _login_failure(INACTIVE_ACCOUNT_MESSAGE, "account_inactive", 403,
                              wants_json, identifier, remember, next_url)

    access_token = result.get("access_token")
    refresh_token = result.get("refresh_token")
    user_id = result.get("user_id")
    if not user_id or not access_token or not refresh_token:
        return _login_failure("Authentication failed. Please try again.", "auth_failed", 401,
                              wants_json, identifier, remember, next_url)

    # Verify the user's profile (role + active flag) before granting access.
    profile = cloud_sync.cloud_get_profile(user_id, access_token)
    if profile is None:
        return _login_failure(
            "We could not verify your account profile. Please try again or contact an administrator.",
            "profile_unavailable", 403, wants_json, identifier, remember, next_url,
        )

    role = str(profile.get("role") or "").strip().lower()
    if not profile.get("is_active", False):
        revoke_offline_leases(user_id)
        return _login_failure(INACTIVE_ACCOUNT_MESSAGE, "account_inactive", 403,
                              wants_json, identifier, remember, next_url)
    if role not in _ALLOWED_ROLES:
        return _login_failure(UNAUTHORIZED_MESSAGE, "unauthorized_role", 403,
                              wants_json, identifier, remember, next_url)

    redirect_url = _establish_session(result, profile, remember, next_url)
    logger.info("User %s signed in with role %s", profile.get("username") or user_id, role)

    if wants_json:
        return jsonify({
            "success": True,
            "user": _public_user(result, profile),
            "redirect": redirect_url,
        })
    return redirect(redirect_url, code=303)


@auth_bp.route("/login/supabase", methods=["POST"])
def login_with_supabase_session():
    """Exchange a verified Supabase browser session (Admin Panel handoff) for a
    Flask portal session. The access token is verified with Supabase and the
    profile's role/is_active are checked server-side before any session exists.
    """
    if not is_authentication_enabled():
        return jsonify({"success": False, "error": "Authentication is not enabled.", "code": "auth_disabled"}), 503

    data = request.get_json(silent=True) or {}
    access_token = str(data.get("access_token") or "").strip()
    refresh_token = str(data.get("refresh_token") or "").strip()
    remember = _parse_remember(data, True)
    next_url = _safe_next(data.get("next"))
    if not access_token or not refresh_token:
        return jsonify({
            "success": False,
            "error": "Sign-in session is incomplete. Please sign in again.",
            "code": "invalid_handoff",
        }), 400

    verified = core.auth.supabase_get_user(access_token)
    if not verified or not verified.get("user_id"):
        return jsonify({
            "success": False,
            "error": "Your session could not be verified. Please sign in again.",
            "code": "invalid_handoff",
        }), 401

    user_id = verified["user_id"]
    profile = cloud_sync.cloud_get_profile(user_id, access_token)
    if profile is None:
        return jsonify({
            "success": False,
            "error": "We could not verify your account profile. Please try again or contact an administrator.",
            "code": "profile_unavailable",
        }), 403

    role = str(profile.get("role") or "").strip().lower()
    if not profile.get("is_active", False):
        revoke_offline_leases(user_id)
        return jsonify({"success": False, "error": INACTIVE_ACCOUNT_MESSAGE, "code": "account_inactive"}), 403
    if role not in _ALLOWED_ROLES:
        return jsonify({"success": False, "error": UNAUTHORIZED_MESSAGE, "code": "unauthorized_role"}), 403

    result = {
        "user_id": user_id,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": data.get("expires_in") or 3600,
        "email": profile.get("email") or verified.get("email") or "",
    }
    redirect_url = _establish_session(result, profile, remember, next_url,
                                      allow_admin_handoff=False)
    logger.info("User %s signed in via Admin Panel session handoff", profile.get("username") or user_id)
    return jsonify({
        "success": True,
        "user": _public_user(result, profile),
        "redirect": redirect_url,
    })


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Log out the current user.

    - Sign out from Supabase.
    - Delete tokens from Credential Manager.
    - Revoke local session and offline leases.
    - Clear Flask session.
    """
    wants_json = _wants_json_response()
    user_id = session.get("user_id")
    access_token = None

    if user_id:
        # Record Logout before revoking local session and stored tokens.
        try:
            from core.report_history import record_activity
            record_activity(session, activity_type="Logout", category="System", input_filename=None)
            cloud_sync.trigger_history_sync()
        except Exception:
            pass
        tokens = _read_stored_tokens(user_id) or {}
        access_token = tokens.get("access_token")
        try:
            core.auth.cm_delete_secret(f"tokens/{user_id}")
        except Exception:
            pass
        revoke_offline_leases(user_id)
        revoke_session(session.get("session_id"))

    if access_token:
        try:
            cloud_sync.cloud_sign_out(access_token)
        except Exception:
            logger.warning("Supabase sign-out failed during logout")

    _clear_flask_session()
    logger.info("User %s signed out", user_id or "unknown")

    if wants_json:
        return jsonify({"success": True, "message": "Logged out."})
    return redirect(url_for("auth.login_page", logged_out=1), code=303)


def _clear_flask_session() -> None:
    session.clear()


@auth_bp.route("/session-status", methods=["GET"])
def session_status():
    """Return the current session status.

    Returns: { "authenticated": True/False, "user": {...} }
    """
    if not is_authentication_enabled():
        return jsonify({"authenticated": False, "reason": "auth_not_enabled"}), 200

    session_id = session.get("session_id")
    if not session_id:
        return jsonify({"authenticated": False}), 200

    user_ctx = validate_session(session_id)
    if not user_ctx:
        # Session invalid or expired - clear Flask session
        _clear_flask_session()
        return jsonify({"authenticated": False}), 200

    # Check offline lease validity (for offline mode support)
    device_id = session.get("device_id", "")
    if not validate_offline_lease(user_ctx["user_id"], device_id):
        # Offline lease invalid or expired
        return jsonify({
            "authenticated": False,
            "reason": "offline_lease_expired",
        }), 200

    # Best-effort automatic token refresh when the access token is near expiry.
    try:
        get_valid_access_token(user_ctx["user_id"])
    except Exception:
        logger.debug("Token refresh check failed", exc_info=False)

    return jsonify({
        "authenticated": True,
        "user": {
            "user_id": user_ctx["user_id"],
            "username": user_ctx["username"],
            "role": user_ctx["role"],
            "email": session.get("email", ""),
            "device_id": user_ctx["device_id"],
        },
    })


@auth_bp.route("/refresh", methods=["POST"])
def refresh():
    """Refresh the Supabase access token using the stored refresh token."""
    if not is_authentication_enabled():
        return jsonify({"success": False, "error": "Authentication is not enabled."}), 503

    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"success": False, "error": "Not authenticated."}), 401

    tokens = _read_stored_tokens(user_id)
    if not tokens:
        return jsonify({"success": False, "error": "No stored tokens."}), 401

    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        return jsonify({"success": False, "error": "No refresh token."}), 401

    result = cloud_sync.cloud_refresh_session(refresh_token)
    if result is None:
        return jsonify({"success": False, "error": "Token refresh failed."}), 401

    updated = _stored_tokens({
        "access_token": result["access_token"],
        "refresh_token": result.get("refresh_token") or refresh_token,
        "expires_in": result.get("expires_in", 0),
    })
    core.auth.cm_write_secret(f"tokens/{user_id}", json.dumps(updated))
    session["verified_at"] = _now_ts()

    return jsonify({"success": True})
