"""
Authentication core (Phase 1).

Responsibilities:
- Initialize Supabase client using the anon key only (never service-role key).
- Deterministic username -> internal-email mapping for Supabase Auth sign-in.
- Windows Credential Manager storage for access/refresh tokens and HMAC signing key.
- DPAPI-protected HMAC integrity for offline leases and local session rows.
- Session lease issuance, validation, refresh, and revocation.
- Offline authorization lease (max 24 hours) with integrity verification.
- Disabled-user checks against local cache (refreshed online).

Security boundaries:
- Access tokens and refresh tokens are NEVER stored in Flask session cookies or SQLite.
- Flask session contains only: session_id, user_id, username, role.
- HMAC signing key is stored in Windows Credential Manager (DPAPI-bound).
- No public endpoint exposes real email addresses.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import core
import core.config  # noqa: F401  (ensure core.config is loaded before default args below)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Windows Credential Manager (advapi32.dll)
# ---------------------------------------------------------------------------

if os.name == "nt":
    _advapi32 = ctypes.windll.advapi32
    _kernel32 = ctypes.windll.kernel32

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", ctypes.c_wchar_p),
            ("Comment", ctypes.c_wchar_p),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(wintypes.BYTE)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", ctypes.c_wchar_p),
            ("UserName", ctypes.c_wchar_p),
        ]


    def _credential_write(target_name: str, credential_blob: bytes, user_name: str = "portal") -> bool:
        """Write a credential to Windows Credential Manager."""
        try:
            blob = credential_blob
            blob_size = len(blob)
            credential = _CREDENTIAL()
            credential.Type = 1  # CRED_TYPE_GENERIC
            credential.TargetName = target_name
            credential.CredentialBlobSize = blob_size
            credential.CredentialBlob = ctypes.cast(
                ctypes.create_string_buffer(blob), ctypes.POINTER(wintypes.BYTE)
            )
            credential.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE
            credential.UserName = user_name
            result = _advapi32.CredWriteW(ctypes.byref(credential), 0)
            return bool(result)
        except Exception:
            logger.exception("Failed to write Credential Manager entry")
            return False


    def _credential_read(target_name: str) -> Optional[bytes]:
        """Read a credential from Windows Credential Manager."""
        try:
            pointer = ctypes.POINTER(_CREDENTIAL)()
            result = _advapi32.CredReadW(target_name, 1, 0, ctypes.byref(pointer))
            if not result:
                return None
            cred = pointer.contents
            if cred.CredentialBlobSize == 0 or not cred.CredentialBlob:
                _advapi32.CredFree(pointer)
                return None
            data = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            _advapi32.CredFree(pointer)
            return data
        except Exception:
            return None


    def _credential_delete(target_name: str) -> bool:
        """Delete a credential from Windows Credential Manager."""
        try:
            result = _advapi32.CredDeleteW(target_name, 1, 0)
            return bool(result)
        except Exception:
            return False
else:
    _credential_write = None  # type: ignore[assignment]
    _credential_read = None  # type: ignore[assignment]
    _credential_delete = None  # type: ignore[assignment]


def _cm_target(suffix: str) -> str:
    return f"{core.config.CREDENTIAL_MANAGER_TARGET}/{suffix}"


def cm_write_secret(suffix: str, value: str) -> bool:
    """Encrypt with DPAPI and store in Windows Credential Manager."""
    if _credential_write is None:
        return False
    encrypted = dpapi_encrypt(value)
    return _credential_write(_cm_target(suffix), encrypted.encode("utf-8"))


def cm_read_secret(suffix: str) -> Optional[str]:
    """Read from Windows Credential Manager and DPAPI-decrypt."""
    if _credential_read is None:
        return None
    raw = _credential_read(_cm_target(suffix))
    if raw is None:
        return None
    return dpapi_decrypt(raw.decode("utf-8"))


def cm_delete_secret(suffix: str) -> bool:
    """Delete a secret from Windows Credential Manager."""
    if _credential_delete is None:
        return False
    return _credential_delete(_cm_target(suffix))


# ---------------------------------------------------------------------------
# DPAPI helper (reuse from core.security)
# ---------------------------------------------------------------------------

def dpapi_encrypt(plaintext: str) -> str:
    if not plaintext:
        return ""
    from core.security import dpapi_encrypt as _dpapi_encrypt
    return _dpapi_encrypt(plaintext)


def dpapi_decrypt(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    from core.security import dpapi_decrypt as _dpapi_decrypt
    return _dpapi_decrypt(ciphertext)


# ---------------------------------------------------------------------------
# HMAC signing key (DPAPI-protected in Credential Manager)
# ---------------------------------------------------------------------------

_SIGNING_KEY: Optional[bytes] = None
_KEY_LOCK = threading.Lock()


def _get_signing_key() -> Optional[bytes]:
    """Retrieve or generate the HMAC signing key from Credential Manager."""
    global _SIGNING_KEY
    with _KEY_LOCK:
        if _SIGNING_KEY is not None:
            return _SIGNING_KEY
        raw = cm_read_secret("signing_key")
        if raw:
            try:
                _SIGNING_KEY = base64.b64decode(raw)
                return _SIGNING_KEY
            except Exception:
                pass
        key = secrets.token_bytes(32)
        if cm_write_secret("signing_key", base64.b64encode(key).decode("ascii")):
            _SIGNING_KEY = key
            return key
        return None


def _sign_payload(version: int, fields: Dict[str, Any]) -> str:
    """Create a versioned canonical-JSON HMAC signature."""
    key = _get_signing_key()
    if key is None:
        return ""
    canonical = json.dumps({"v": version, **fields}, sort_keys=True, separators=(",", ":"))
    signed = b"\x01" + canonical.encode("utf-8")
    sig = hmac.new(key, signed, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")


def _verify_signature(version: int, fields: Dict[str, Any], signature: str) -> bool:
    """Constant-time HMAC verification."""
    key = _get_signing_key()
    if key is None:
        return False
    try:
        expected = _sign_payload(version, fields)
        if not expected:
            return False
        return hmac.compare_digest(expected, signature)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Supabase client (anon key only)
# ---------------------------------------------------------------------------

_supabase_client: Optional[Any] = None
_CLIENT_LOCK = threading.Lock()


def get_supabase_client() -> Optional[Any]:
    """Get a Supabase client using the anon key only."""
    global _supabase_client
    with _CLIENT_LOCK:
        if _supabase_client is not None:
            return _supabase_client
        if not core.config.SUPABASE_URL or not core.config.SUPABASE_ANON_KEY:
            logger.warning("Supabase URL or anon key not configured; auth disabled.")
            return None
        try:
            from supabase import create_client
            _supabase_client = create_client(core.config.SUPABASE_URL, core.config.SUPABASE_ANON_KEY)
            return _supabase_client
        except Exception:
            # The optional supabase-py package may not be installed. Auth and
            # profile lookups fall back to the Supabase REST API with the anon
            # key, so the portal still works with only the standard library.
            logger.info("supabase-py client unavailable; using Supabase REST fallback")
            return None


# ---------------------------------------------------------------------------
# Supabase REST fallback (anon key only; used when supabase-py is unavailable)
# ---------------------------------------------------------------------------

def _supabase_rest_config() -> Optional[Tuple[str, str]]:
    base = (core.config.SUPABASE_URL or "").strip().rstrip("/")
    anon = (core.config.SUPABASE_ANON_KEY or "").strip()
    if not base or not anon:
        return None
    return base, anon


def _rest_json(method: str, url: str, headers: Dict[str, str],
               payload: Optional[Dict[str, Any]] = None,
               timeout: float = 15.0) -> Tuple[Optional[int], Dict[str, Any]]:
    """Small stdlib HTTP helper for Supabase Auth/PostgREST.

    Returns (status_code, parsed_json). Never logs headers, tokens or secrets.
    """
    data = None
    req_headers = {"Accept": "application/json", **headers}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            parsed = json.loads(body.decode("utf-8")) if body else {}
            return response.status, parsed if isinstance(parsed, dict) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
            parsed = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            parsed = {}
        return exc.code, parsed if isinstance(parsed, dict) else {"data": parsed}
    except Exception as exc:
        logger.warning("Supabase request failed: %s", type(exc).__name__)
        return None, {}


def _is_banned_error(exc: Exception) -> bool:
    code = str(getattr(exc, "code", "") or "").lower()
    return code == "user_banned" or "banned" in str(exc).lower()


def _rest_sign_in(email: str, password: str) -> Optional[Dict[str, Any]]:
    config = _supabase_rest_config()
    if config is None:
        return None
    base, anon = config
    status, payload = _rest_json(
        "POST",
        f"{base}/auth/v1/token?grant_type=password",
        {"apikey": anon},
        {"email": email, "password": password},
    )
    if status == 200 and payload.get("access_token"):
        user = payload.get("user") or {}
        return {
            "access_token": payload.get("access_token"),
            "refresh_token": payload.get("refresh_token"),
            "expires_in": payload.get("expires_in", 0),
            "user_id": user.get("id"),
            "email": user.get("email") or email,
        }
    code = str(payload.get("error_code") or payload.get("code") or "").lower()
    message = str(payload.get("error_description") or payload.get("msg") or payload.get("error") or "").lower()
    if code == "user_banned" or "banned" in message:
        return {"error_code": "user_banned"}
    if status is not None:
        logger.warning("Supabase sign-in rejected with status %s", status)
    return None


def _rest_refresh(refresh_token: str) -> Optional[Dict[str, Any]]:
    config = _supabase_rest_config()
    if config is None:
        return None
    base, anon = config
    status, payload = _rest_json(
        "POST",
        f"{base}/auth/v1/token?grant_type=refresh_token",
        {"apikey": anon},
        {"refresh_token": refresh_token},
    )
    if status == 200 and payload.get("access_token"):
        return {
            "access_token": payload.get("access_token"),
            "refresh_token": payload.get("refresh_token") or refresh_token,
            "expires_in": payload.get("expires_in", 0),
        }
    return None


def _rest_get_user(access_token: str) -> Optional[Dict[str, Any]]:
    config = _supabase_rest_config()
    if config is None:
        return None
    base, anon = config
    status, payload = _rest_json(
        "GET",
        f"{base}/auth/v1/user",
        {"apikey": anon, "Authorization": f"Bearer {access_token}"},
    )
    if status == 200 and payload.get("id"):
        return {"user_id": payload.get("id"), "email": payload.get("email") or ""}
    return None


def _rest_get_profile(user_id: str, access_token: str) -> Optional[Dict[str, Any]]:
    config = _supabase_rest_config()
    if config is None:
        return None
    base, anon = config
    query = urllib.parse.urlencode({
        "id": f"eq.{user_id}",
        "select": "username,email,role,is_active",
        "limit": "1",
    })
    status, payload = _rest_json(
        "GET",
        f"{base}/rest/v1/profiles?{query}",
        {"apikey": anon, "Authorization": f"Bearer {access_token}"},
    )
    if status != 200:
        if status is not None:
            logger.warning("Supabase profile lookup rejected with status %s", status)
        return None
    rows = payload.get("data") if isinstance(payload.get("data"), list) else []
    if not rows or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    return {
        "username": row.get("username") or "",
        "email": row.get("email") or "",
        "role": row.get("role") or "user",
        "is_active": bool(row.get("is_active", False)),
    }


def set_supabase_session(access_token: str, refresh_token: str) -> None:
    """Set the Supabase client auth session from user tokens."""
    client = get_supabase_client()
    if client is None:
        return
    try:
        client.auth.set_session(access_token, refresh_token)
    except Exception:
        logger.exception("Failed to set Supabase session")


# ---------------------------------------------------------------------------
# Username -> email mapping (deterministic, no profiles lookup before login)
# ---------------------------------------------------------------------------

def normalize_username(username: str) -> str:
    """Normalize username: strip, lowercase, replace spaces with dots."""
    return username.strip().lower().replace(" ", ".")


def username_to_email(username: str) -> str:
    """Deterministic mapping: username@portal.local. No profiles query needed."""
    return f"{normalize_username(username)}@{core.config.SUPABASE_EMAIL_DOMAIN}"


# ---------------------------------------------------------------------------
# Local SQLite schema for auth tables (portal_state.db)
# ---------------------------------------------------------------------------

_AUTH_LOCK = threading.Lock()


def _ensure_auth_schema(db_path: Path) -> None:
    """Create auth tables in portal_state.db (WAL mode, same pattern as job_store).

    Uses CREATE TABLE IF NOT EXISTS for idempotency; safe to call repeatedly.
    """
    with _AUTH_LOCK:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users_cache (
                    username TEXT PRIMARY KEY,
                    supabase_user_id TEXT NOT NULL UNIQUE,
                    email TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    synced_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    supabase_user_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    hmac_signature TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS offline_leases (
                    lease_id TEXT PRIMARY KEY,
                    supabase_user_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    issued_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    user_active_at_issue INTEGER NOT NULL DEFAULT 1,
                    hmac_signature TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(supabase_user_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_offline_leases_user ON offline_leases(supabase_user_id)"
            )
            conn.commit()
        finally:
            conn.close()


def init_auth_db() -> None:
    """Initialize auth tables in the application database."""
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _device_id() -> str:
    import platform
    node = platform.node() or "unknown"
    return f"{node}-{secrets.token_hex(8)}"


def _session_fields(session_id: str, user_id: str, username: str, role: str,
                    device_id: str, expires_at: str, revoked: int,
                    created_at: str) -> Dict[str, Any]:
    return {
        "session_id": session_id,
        "supabase_user_id": user_id,
        "username": username,
        "role": role,
        "device_id": device_id,
        "expires_at": expires_at,
        "revoked": revoked,
        "created_at": created_at,
    }


def _sign_session(fields: Dict[str, Any]) -> str:
    return _sign_payload(1, fields)


def create_session(user_id: str, username: str, role: str, device_id: str,
                   expires_in_seconds: int = core.config.SESSION_LIFETIME_SECONDS) -> Tuple[str, str]:
    """Create a signed local session. Returns (session_id, session_cookie_value)."""
    now = _now_iso()
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in_seconds)).isoformat(timespec="seconds")
    session_id = secrets.token_urlsafe(32)
    fields = _session_fields(session_id, user_id, username, role, device_id, expires_at, 0, now)
    signature = _sign_session(fields)
    fields["hmac_signature"] = signature

    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        conn.execute(
            """
            INSERT INTO sessions (session_id, supabase_user_id, username, role, device_id,
                                  expires_at, revoked, hmac_signature, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields["session_id"], fields["supabase_user_id"], fields["username"],
                fields["role"], fields["device_id"], fields["expires_at"],
                fields["revoked"], fields["hmac_signature"], fields["created_at"],
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return session_id, session_id


def validate_session(session_id: str) -> Optional[Dict[str, Any]]:
    """Validate a local session by HMAC signature and expiry."""
    if not session_id:
        return None
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        row = conn.execute(
            "SELECT supabase_user_id, username, role, device_id, expires_at, revoked, hmac_signature, created_at "
            "FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    (user_id, username, role, device_id, expires_at, revoked, signature, created_at) = row
    if revoked:
        return None
    if datetime.fromisoformat(expires_at) <= datetime.now(timezone.utc):
        return None
    fields = _session_fields(session_id, user_id, username, role, device_id, expires_at, revoked, created_at)
    if not _verify_signature(1, fields, signature or ""):
        logger.warning("Session HMAC verification failed for session %s", session_id[:8])
        return None
    return {
        "user_id": user_id,
        "username": username,
        "role": role,
        "device_id": device_id,
    }


def revoke_session(session_id: str) -> None:
    """Revoke a local session."""
    if not session_id:
        return
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        conn.execute("UPDATE sessions SET revoked = 1 WHERE session_id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Offline authorization lease
# ---------------------------------------------------------------------------

def _lease_fields(lease_id: str, user_id: str, device_id: str, issued_at: str,
                  expires_at: str, user_active: int, created_at: str) -> Dict[str, Any]:
    return {
        "lease_id": lease_id,
        "supabase_user_id": user_id,
        "device_id": device_id,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "user_active_at_issue": user_active,
        "created_at": created_at,
    }


def create_offline_lease(user_id: str, device_id: str, user_active: bool,
                         hours: int = core.config.OFFLINE_LEASE_HOURS) -> str:
    """Create a signed offline authorization lease. Returns lease_id."""
    now = _now_iso()
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
    lease_id = secrets.token_urlsafe(32)
    fields = _lease_fields(lease_id, user_id, device_id, now, expires_at,
                           1 if user_active else 0, now)
    signature = _sign_payload(1, fields)
    fields["hmac_signature"] = signature

    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        conn.execute(
            """
            INSERT INTO offline_leases (lease_id, supabase_user_id, device_id, issued_at,
                                        expires_at, user_active_at_issue, hmac_signature, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields["lease_id"], fields["supabase_user_id"], fields["device_id"],
                fields["issued_at"], fields["expires_at"], fields["user_active_at_issue"],
                fields["hmac_signature"], fields["created_at"],
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return lease_id


def validate_offline_lease(user_id: str, device_id: str) -> bool:
    """Validate an offline lease for a user on this device. Returns True if valid."""
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        row = conn.execute(
            "SELECT lease_id, supabase_user_id, device_id, issued_at, expires_at, "
            "user_active_at_issue, hmac_signature, created_at "
            "FROM offline_leases WHERE supabase_user_id = ? AND expires_at > ? "
            "ORDER BY expires_at DESC LIMIT 1",
            (user_id, _now_iso()),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return False
    (lid, uid, dev, issued, exp, active, signature, created) = row
    if uid != user_id or dev != device_id:
        return False
    if not active:
        return False
    fields = _lease_fields(lid, uid, dev, issued, exp, active, created)
    if not _verify_signature(1, fields, signature or ""):
        logger.warning("Offline lease HMAC verification failed for user %s", user_id[:8])
        return False
    return True


def revoke_offline_leases(user_id: str) -> None:
    """Revoke all offline leases for a user (called on user disable)."""
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        conn.execute("DELETE FROM offline_leases WHERE supabase_user_id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Users cache (read-only mirror of Supabase profiles)
# ---------------------------------------------------------------------------

def upsert_user_cache(username: str, supabase_user_id: str, email: str,
                      role: str, is_active: bool) -> None:
    """Upsert a user into the local cache (updated after online verification)."""
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        conn.execute(
            """
            INSERT INTO users_cache (username, supabase_user_id, email, role, is_active, synced_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                supabase_user_id = excluded.supabase_user_id,
                email = excluded.email,
                role = excluded.role,
                is_active = excluded.is_active,
                synced_at = excluded.synced_at
            """,
            (username, supabase_user_id, email, role, 1 if is_active else 0, _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def get_user_cache(username: str) -> Optional[Dict[str, Any]]:
    """Get a user from the local cache."""
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        row = conn.execute(
            "SELECT username, supabase_user_id, email, role, is_active, synced_at "
            "FROM users_cache WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {
        "username": row[0],
        "user_id": row[1],
        "email": row[2],
        "role": row[3],
        "is_active": bool(row[4]),
        "synced_at": row[5],
    }


def set_user_active(username: str, is_active: bool) -> None:
    """Set a user's active status in the local cache."""
    _ensure_auth_schema(core.config.DATA_DIR / "portal_state.db")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        conn.execute(
            "UPDATE users_cache SET is_active = ? WHERE username = ?",
            (1 if is_active else 0, username),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Supabase authentication operations
# ---------------------------------------------------------------------------

def supabase_sign_in(email: str, password: str) -> Optional[Dict[str, Any]]:
    """Sign in with Supabase Auth using email + password (anon key).

    Returns a token dict, ``{"error_code": "user_banned"}`` when Supabase
    reports a banned account, or None for any other failure.
    """
    client = get_supabase_client()
    if client is None:
        return _rest_sign_in(email, password)
    try:
        resp = client.auth.sign_in_with_password({"email": email, "password": password})
        session_obj = getattr(resp, "session", None)
        user_obj = getattr(resp, "user", None)
        if session_obj is None:
            return None
        return {
            "access_token": session_obj.access_token,
            "refresh_token": session_obj.refresh_token,
            "expires_in": getattr(session_obj, "expires_in", 0),
            "user_id": getattr(user_obj, "id", None),
            "email": getattr(user_obj, "email", None),
        }
    except Exception as e:
        logger.warning("Supabase sign-in failed: %s", type(e).__name__)
        if _is_banned_error(e):
            return {"error_code": "user_banned"}
        return None


def supabase_sign_out(access_token: str) -> bool:
    """Sign out from Supabase for this specific session token (scope=local).

    Uses direct REST with the caller's access token instead of calling
    ``client.auth.sign_out()`` on the shared singleton client, which could
    otherwise revoke an unrelated session or globally kill active sessions
    on other devices (such as the online Admin Portal).
    """
    client = get_supabase_client()
    if client is not None and not type(client).__module__.startswith("supabase"):
        # Test/mock client injected via get_supabase_client().
        try:
            try:
                client.auth.sign_out({"scope": "local"})
            except TypeError:
                client.auth.sign_out()
            return True
        except Exception:
            logger.exception("Supabase sign-out failed")
            return False
    config = _supabase_rest_config()
    if config is None or not access_token:
        return False
    base, anon = config
    status, _ = _rest_json(
        "POST",
        f"{base}/auth/v1/logout?scope=local",
        {"apikey": anon, "Authorization": f"Bearer {access_token}"},
    )
    return status is not None and 200 <= status < 300


def supabase_refresh_session(refresh_token: str) -> Optional[Dict[str, Any]]:
    """Refresh Supabase session using refresh token."""
    client = get_supabase_client()
    if client is None:
        return _rest_refresh(refresh_token)
    try:
        resp = client.auth.refresh_session(refresh_token)
        session_obj = getattr(resp, "session", None)
        if session_obj is None:
            return None
        return {
            "access_token": session_obj.access_token,
            "refresh_token": session_obj.refresh_token,
            "expires_in": getattr(session_obj, "expires_in", 0),
        }
    except Exception as e:
        logger.warning("Supabase refresh failed: %s", type(e).__name__)
        return None


def supabase_get_user(access_token: str) -> Optional[Dict[str, Any]]:
    """Verify a Supabase access token and return its user id/email."""
    if not access_token:
        return None
    client = get_supabase_client()
    if client is not None:
        try:
            get_user = getattr(client.auth, "get_user", None)
            if get_user is None:
                return _rest_get_user(access_token)
            resp = get_user(access_token)
            user_obj = getattr(resp, "user", None)
            if user_obj is None:
                return None
            return {"user_id": getattr(user_obj, "id", None), "email": getattr(user_obj, "email", "") or ""}
        except Exception:
            return _rest_get_user(access_token)
    return _rest_get_user(access_token)


def supabase_get_profile(user_id: str, access_token: str) -> Optional[Dict[str, Any]]:
    """Fetch the authenticated user's own profile (RLS-protected)."""
    if not user_id or not access_token:
        return None
    client = get_supabase_client()
    if client is not None:
        try:
            try:
                client.auth.set_session(access_token, "")
            except TypeError:
                client.auth.set_session(access_token)
            resp = client.table("profiles").select("username, email, role, is_active").eq("id", user_id).execute()
            rows = getattr(resp, "data", None) or []
            if rows:
                row = rows[0]
                return {
                    "username": row.get("username") or "",
                    "email": row.get("email") or "",
                    "role": row.get("role") or "user",
                    "is_active": bool(row.get("is_active", False)),
                }
        except Exception as e:
            logger.warning("Cloud profile fetch via client failed: %s", type(e).__name__)
    return _rest_get_profile(user_id, access_token)


# ---------------------------------------------------------------------------
# High-level auth operations used by routes
# ---------------------------------------------------------------------------

def identifier_to_email(identifier: str) -> str:
    """Map a login identifier to the Supabase auth email.

    A full email address is used as-is (lowercased); a bare username maps
    deterministically to ``<username>@SUPABASE_EMAIL_DOMAIN``.
    """
    value = (identifier or "").strip()
    if not value:
        return ""
    if "@" in value:
        return value.lower()
    return username_to_email(value)


def authenticate_user(identifier: str, password: str) -> Optional[Dict[str, Any]]:
    """Sign in with Supabase Auth using a username or email + password.

    The caller must still load the user's profile and check ``is_active`` and
    ``role``; this function does not grant access on its own.
    """
    value = (identifier or "").strip()
    if not value or not password:
        return None
    email = identifier_to_email(value)
    if not email or email.startswith("@"):
        return None
    result = supabase_sign_in(email, password)
    if result is None or result.get("error_code"):
        return result
    user_id = result.get("user_id")
    if not user_id:
        return None
    result["login_email"] = email
    result["username_hint"] = value.split("@", 1)[0].strip().lower() if "@" in value else normalize_username(value)
    return result


def is_authentication_enabled() -> bool:
    return core.config.AUTH_ENABLED
