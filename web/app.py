"""
Web / Presentation Layer.

Flask application factory and route blueprints.

Access control model (single-user local desktop portal):
- The portal binds to localhost and only accepts loopback clients by default.
  Remote access is refused unless an operator explicitly sets
  ``PORTAL_ALLOW_REMOTE=1`` in the environment (for example on an approved
  authenticated reverse proxy / Vercel deployment with its own access layer).
- State-changing requests require a same-origin ``Origin``/``Referer`` header
  (or a JSON body that cannot be sent cross-site without a CORS preflight).
- Rules Studio has no separate password anymore; all rule management routes
  are protected by the same local-only + same-origin controls as the rest of
  the application.
"""

import ipaddress
import os
import logging
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode, urlparse

from flask import Flask, jsonify, redirect, request, render_template, session
from flask.testing import FlaskClient
from werkzeug.datastructures import Headers
from werkzeug.middleware.proxy_fix import ProxyFix

from core.config import DATA_DIR, OUTPUT_DIR
import core.config as _config
from core.security import get_or_create_secret_key, SensitiveDataFilter

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS", "TRACE")
_LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _is_loopback(host: str) -> bool:
    value = (host or "").strip().strip("[]").lower()
    if not value:
        return False
    if value in _LOCAL_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _hostname_from_header(host_header: str) -> str:
    raw = (host_header or "").strip().lower()
    if raw.startswith("["):
        # IPv6 literal, e.g. [::1]:5000
        return raw[1:].split("]", 1)[0]
    return raw.split(":", 1)[0]


def _is_allowed_host(host_header: str) -> bool:
    hostname = _hostname_from_header(host_header)
    if _is_loopback(hostname):
        return True
    extra = os.environ.get("PORTAL_ALLOWED_HOSTS", "")
    allowed = {h.strip().lower() for h in extra.split(",") if h.strip()}
    return hostname in allowed


def _remote_access_allowed() -> bool:
    return _env_flag("PORTAL_ALLOW_REMOTE", False)


class _SameOriginTestClient(FlaskClient):
    """Flask test client that simulates a same-origin browser request.

    Browser POSTs always carry an ``Origin`` (or ``Referer``) header. Flask's
    test client does not add one, so we add ``Origin: http://localhost`` for
    mutation requests unless the test explicitly provides origin/referer
    headers. This keeps CSRF enforcement active in tests instead of bypassing
    it whenever ``TESTING`` is True.
    """

    def open(self, *args, **kwargs):
        http_methods = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
        method = kwargs.get("method")
        if method is None and len(args) > 1 and isinstance(args[1], str) and args[1].upper() in http_methods:
            method = args[1]
        if method is None and args and isinstance(args[0], str) and args[0].upper() in http_methods:
            method = args[0]
        method = (method or "GET").upper()
        if method not in _SAFE_METHODS:
            headers = Headers(kwargs.get("headers") or {})
            if not any(
                headers.get(h)
                for h in ("Origin", "Referer", "Sec-Fetch-Site")
            ):
                headers.set("Origin", "http://localhost")
            kwargs["headers"] = headers
        return super().open(*args, **kwargs)


def create_app() -> Flask:
    """
    Create and configure the Flask application.

    Returns:
        Configured Flask app instance.
    """
    app = Flask(__name__)
    app.test_client_class = _SameOriginTestClient

    # Only trust reverse-proxy headers when explicitly deployed behind a
    # trusted proxy. Blindly trusting X-Forwarded-Host lets clients spoof the
    # host/origin used by same-origin checks.
    if _env_flag("PORTAL_TRUST_PROXY", False):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    secret_key = os.environ.get("FLASK_SECRET_KEY")
    if os.environ.get("VERCEL") and not secret_key:
        raise RuntimeError("FLASK_SECRET_KEY must be configured for Vercel deployments.")
    app.secret_key = secret_key or get_or_create_secret_key()

    # Never auto-reload/cache-disable templates in production; enable only for
    # explicit local development.
    debug_reload = _env_flag("PORTAL_DEBUG", False) or _env_flag("FLASK_DEBUG", False)
    app.config["TEMPLATES_AUTO_RELOAD"] = debug_reload
    app.jinja_env.auto_reload = debug_reload

    # Session Cookie Security (marked Secure when served over HTTPS or when
    # explicitly requested for a TLS-terminated deployment).
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = _env_flag("PORTAL_COOKIE_SECURE", False) or bool(
        os.environ.get("VERCEL")
    )
    app.config["SESSION_COOKIE_NAME"] = "robi_portal_session"

    # Remember Me sessions persist for the configured session lifetime.
    try:
        app.permanent_session_lifetime = timedelta(
            seconds=max(300, int(getattr(_config, "SESSION_LIFETIME_SECONDS", 2592000)))
        )
    except (TypeError, ValueError):
        app.permanent_session_lifetime = timedelta(days=30)

    # 500 MB max upload limit for large operational report ZIPs/CSVs/Excels
    app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024

    # Install log sanitizer
    sensitive_filter = SensitiveDataFilter()
    app.logger.addFilter(sensitive_filter)
    logging.getLogger().addFilter(sensitive_filter)

    @app.template_filter("format_display_date")
    def _format_display_date(value):
        if not value:
            return ""
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(value)
            return f"{dt.strftime('%d %b %Y')} {dt.strftime('%I:%M %p').lstrip('0')}"
        except Exception:
            return value

    from web.routes.dashboard import dashboard_bp
    from web.routes.credit_limit import credit_limit_bp
    from web.routes.ir_evening import ir_evening_bp
    from web.routes.ir_unbill import ir_unbill_bp
    from web.routes.ir_status import ir_status_bp
    from web.routes.files import files_bp
    from web.routes.source_files import source_files_bp
    from web.routes.reports_engine import reports_engine_bp
    from web.routes.database import database_bp
    from web.routes.payment import payment_bp
    from web.routes.auth import auth_bp

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(credit_limit_bp)
    app.register_blueprint(ir_evening_bp)
    app.register_blueprint(ir_unbill_bp)
    app.register_blueprint(ir_status_bp)
    app.register_blueprint(files_bp)
    app.register_blueprint(source_files_bp)
    app.register_blueprint(reports_engine_bp)
    app.register_blueprint(database_bp)
    app.register_blueprint(payment_bp)
    app.register_blueprint(auth_bp)

    @app.route("/", methods=["GET"])
    def entry_portal():
        return render_template("entry_portal.html")

    @app.route("/health", methods=["GET"])
    def health_check():
        """Lightweight liveness/readiness endpoint for startup probes and monitoring."""
        data_ok = DATA_DIR.is_dir()
        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            storage_ok = OUTPUT_DIR.is_dir()
        except OSError:
            storage_ok = False
        status_code = 200 if (data_ok and storage_ok) else 503
        return jsonify({
            "status": "ok" if status_code == 200 else "degraded",
            "data_ready": data_ok,
            "storage_ready": storage_ok,
        }), status_code

    @app.route("/ready", methods=["GET"])
    def readiness_check():
        """Deep readiness check verifying storage directory and SQLite WAL state DB."""
        data_ok = DATA_DIR.is_dir()
        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            storage_ok = OUTPUT_DIR.is_dir()
        except OSError:
            storage_ok = False
        db_ok = False
        try:
            from core.job_store import DEFAULT_DB_PATH, _connect, _ensure_schema
            _ensure_schema(DEFAULT_DB_PATH)
            with _connect(DEFAULT_DB_PATH) as conn:
                conn.execute("SELECT 1").fetchone()
            db_ok = True
        except Exception:
            db_ok = False
        ready = data_ok and storage_ok and db_ok
        return jsonify({
            "status": "ready" if ready else "not_ready",
            "data_ready": data_ok,
            "storage_ready": storage_ok,
            "db_ready": db_ok,
        }), 200 if ready else 503

    def _wants_json_error() -> bool:
        return (
            request.is_json
            or request.path.startswith("/api/")
            or "/api/" in request.path
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or request.accept_mimetypes.best == "application/json"
        )

    def _wants_html_redirect() -> bool:
        """True for browser page navigations (not fetch/XHR/JSON/API calls)."""
        if request.method not in ("GET", "HEAD"):
            return False
        if request.path.startswith("/api/") or "/api/" in request.path:
            return False
        # Explicit text/html or application/xhtml+xml (q > 0). Do not use
        # `.best`: Chrome's full Accept header can make it return
        # "application/signed-exchange; v=b3", and `*/*` API clients are not browsers.
        return any(
            value in ("text/html", "application/xhtml+xml") and quality > 0
            for value, quality in request.accept_mimetypes
        )

    def _login_redirect(reason: str = ""):
        """Send an unauthenticated browser to the branded login page."""
        params: dict = {}
        if reason:
            params[reason] = "1"
        next_target = request.full_path if request.query_string else request.path
        if next_target.endswith("?"):
            next_target = next_target[:-1]
        if next_target and next_target != "/":
            params["next"] = next_target
        target = "/login"
        if params:
            target = f"{target}?{urlencode(params)}"
        return redirect(target, code=302)

    def _forbidden(message: str):
        if _wants_json_error():
            return jsonify({"success": False, "error": message}), 403
        return message, 403

    @app.before_request
    def _enforce_local_access():
        """Deny non-loopback clients and untrusted Host headers unless explicitly allowed."""
        remote_addr = (request.remote_addr or "").strip()
        if not _remote_access_allowed() and not _is_loopback(remote_addr):
            app.logger.warning(
                "Blocked non-local request from %s to %s", remote_addr or "unknown", request.path
            )
            return _forbidden("This portal only accepts local (localhost) connections.")
        if not _is_allowed_host(request.host):
            app.logger.warning("Blocked request with untrusted Host header: %r", request.host)
            return _forbidden("Untrusted Host header.")
        return None

    @app.before_request
    def _verify_same_origin_csrf():
        """Block cross-site state-changing requests (CSRF defense-in-depth)."""
        if request.method in _SAFE_METHODS:
            return None

        sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_fetch_site == "cross-site":
            return jsonify({"success": False, "error": "Cross-site request blocked."}), 403

        origin = request.headers.get("Origin")
        if origin:
            if origin == "null":
                return jsonify({"success": False, "error": "Null origin blocked."}), 403
            parsed = urlparse(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc != request.host:
                return jsonify({"success": False, "error": "Origin mismatch."}), 403
            return None

        referer = request.headers.get("Referer")
        if referer:
            if urlparse(referer).netloc != request.host:
                return jsonify({"success": False, "error": "Referer mismatch."}), 403
            return None

        # Browsers always send Origin on cross-site POST/PUT/PATCH/DELETE.
        # A request with neither Origin nor Referer is only acceptable when it
        # carries a valid per-session CSRF token or a JSON body (JSON cannot be
        # submitted cross-site without a CORS preflight, which this app denies).
        token = request.headers.get("X-CSRF-Token")
        expected = session.get("csrf_token")
        if token and expected and secrets.compare_digest(str(token), str(expected)):
            return None
        if request.is_json:
            return None
        return jsonify({"success": False, "error": "Missing same-origin verification."}), 403

    _PUBLIC_PATHS = {
        "/login",
        "/login/supabase",
        "/logout",
        "/session-status",
        "/refresh",
        "/health",
        "/ready",
    }

    @app.before_request
    def _enforce_authentication():
        """Central auth gate: all protected business/report routes require a valid session."""
        if not _config.AUTH_ENABLED:
            return None
        if request.path in _PUBLIC_PATHS:
            return None
        if request.path.startswith("/static/"):
            return None
        if request.path.startswith("/auth/"):
            return None
        session_id = session.get("session_id")
        if not session_id:
            if _wants_html_redirect():
                return _login_redirect()
            return jsonify({"success": False, "error": "Authentication required."}), 401
        from core.auth import validate_session
        user_ctx = validate_session(session_id)
        if not user_ctx:
            session.clear()
            if _wants_html_redirect():
                return _login_redirect("expired")
            return jsonify({"success": False, "error": "Session expired or invalid."}), 401

        # Periodically re-check the user's profile so deactivated accounts lose
        # access promptly even with an existing session cookie.
        try:
            interval = int(getattr(_config, "AUTH_PROFILE_REVALIDATE_SECONDS", 60))
            last_verified = float(session.get("verified_at") or 0)
            if interval >= 0 and (time.time() - last_verified) >= interval:
                from web.routes.auth import revalidate_user_session
                status = revalidate_user_session(user_ctx)
                if status == "inactive":
                    from core.auth import revoke_session, revoke_offline_leases
                    revoke_session(session_id)
                    revoke_offline_leases(user_ctx["user_id"])
                    session.clear()
                    if _wants_html_redirect():
                        return _login_redirect("inactive")
                    return jsonify({
                        "success": False,
                        "error": "Your account has been deactivated. Please contact an administrator.",
                        "code": "account_inactive",
                    }), 403
                if status == "active":
                    session["verified_at"] = time.time()
        except Exception:
            app.logger.debug("Session revalidation skipped", exc_info=False)
        return None

    @app.context_processor
    def _inject_auth_context():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        current_user = None
        if _config.AUTH_ENABLED and session.get("user_id"):
            current_user = {
                "user_id": session.get("user_id"),
                "username": session.get("username", ""),
                "role": session.get("role", "user"),
                "email": session.get("email", ""),
            }
        admin_panel_url = ""
        if current_user and current_user.get("role") == "admin":
            admin_panel_url = (getattr(_config, "ADMIN_PANEL_URL", "") or "").strip().rstrip("/")
        return {
            "csrf_token": session.get("csrf_token", ""),
            "auth_enabled": bool(_config.AUTH_ENABLED),
            "current_user": current_user,
            "admin_panel_url": admin_panel_url,
            "portal_name": "Robi Credit operations (International Roaming)",
            "developer_name": "Shanjoy Shil",
            "developer_email": "shillsanjoy87@gmail.com",
        }

    @app.errorhandler(404)
    def handle_404(err):
        if _wants_json_error():
            return jsonify({"success": False, "error": "Resource not found."}), 404
        return "Not Found", 404

    @app.errorhandler(413)
    def handle_413(err):
        if _wants_json_error():
            return jsonify({"success": False, "error": "Uploaded file exceeds 500 MB limit."}), 413
        return "Uploaded file exceeds 500 MB limit.", 413

    @app.errorhandler(500)
    def handle_500(err):
        app.logger.exception("Unhandled internal server error")
        if _wants_json_error():
            return jsonify({"success": False, "error": "Internal server error."}), 500
        return "Internal Server Error", 500

    @app.after_request
    def _add_security_and_cache_headers(response):
        """Prevent stale browser caching, record mutation footprints, and apply security headers."""
        try:
            from core.activity_footprint import record_mutation_footprint
            record_mutation_footprint(request, response)
        except Exception:
            pass

        if not response.headers.get("Cache-Control") and (
            response.mimetype in ("text/html", "application/json")
        ):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        # Security Headers
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'self'",
        )
        return response

    return app
