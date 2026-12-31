"""
Cloud sync module (Phase 1/2).

Supabase anon-key wrapper for authentication operations and activity history sync:
- sign_in_with_password (email + password)
- sign_out
- refresh_session
- User profile read (after auth, via RLS-protected profiles table)
- sync_pending_history() - INSERT-only activity history sync

All cloud calls use the logged-in user's JWT (access token). The service-role
key is never used in the desktop application.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

import core.config
from core.auth import (
    get_supabase_client,
    set_supabase_session,
    supabase_sign_in,
    supabase_sign_out,
    supabase_refresh_session,
    supabase_get_profile,
    upsert_user_cache,
    get_user_cache,
    set_user_active,
    revoke_offline_leases,
    username_to_email,
    normalize_username,
    cm_read_secret,
    cm_write_secret,
)
from core.report_history import get_pending_history, mark_history_synced

logger = logging.getLogger(__name__)

_SYNC_LOCK = threading.Lock()
_SYNC_WAKE_EVENT = threading.Event()
_SYNC_THREAD: Optional[threading.Thread] = None
_SYNC_THREAD_STOP = threading.Event()
_SYNC_HTTP_TIMEOUT = 15


def cloud_sign_in(email: str, password: str) -> Optional[Dict[str, Any]]:
    """Sign in to Supabase Auth with email + password (anon key)."""
    result = supabase_sign_in(email, password)
    if not result or result.get("error_code"):
        return None
    try:
        set_supabase_session(result["access_token"], result["refresh_token"])
    except Exception:
        pass
    return result


def cloud_sign_out(access_token: str) -> bool:
    """Sign out from Supabase (anon key)."""
    return supabase_sign_out(access_token)


def cloud_refresh_session(refresh_token: str) -> Optional[Dict[str, Any]]:
    """Refresh Supabase session using refresh token."""
    result = supabase_refresh_session(refresh_token)
    if result is None:
        return None
    try:
        set_supabase_session(result["access_token"], result["refresh_token"])
    except Exception:
        pass
    return result


def cloud_get_profile(user_id: str, access_token: str) -> Optional[Dict[str, Any]]:
    """Read the authenticated user's profile from Supabase (RLS-protected, own row only)."""
    return supabase_get_profile(user_id, access_token)


def cloud_sync_user_profile(username: str, user_id: str, access_token: str) -> None:
    """Fetch user profile from Supabase and update local cache."""
    profile = cloud_get_profile(user_id, access_token)
    if profile is None:
        return
    upsert_user_cache(
        username=profile.get("username", username),
        supabase_user_id=user_id,
        email=profile.get("email", ""),
        role=profile.get("role", "user"),
        is_active=bool(profile.get("is_active", False)),
    )


def cloud_check_user_active(user_id: str, access_token: str) -> bool:
    """Check if the user is still active in Supabase (online authorization)."""
    profile = cloud_get_profile(user_id, access_token)
    if profile is None:
        return False
    return bool(profile.get("is_active", False))


def _is_activity_id_duplicate(error: Exception) -> bool:
    """Return True only if the error is a confirmed unique violation of activity_id.

    The Supabase client may not expose structured constraint details reliably.
    Fail safely: only treat it as an activity_id duplicate when the error code is
    23505 AND the error text explicitly references activity_id. Any other unique
    violation (e.g. a different constraint) or any unrelated database error
    returns False so the caller counts it as failed - never assumes success.
    """
    error_code = getattr(error, "code", None)
    if error_code != "23505":
        return False
    parts = []
    for attr in ("message", "details", "hint"):
        value = getattr(error, attr, None)
        if value:
            parts.append(str(value))
    if not parts:
        parts.append(str(error))
    error_text = " ".join(parts).lower()
    return "activity_id" in error_text


def _get_fresh_access_token(user_id: str) -> Optional[str]:
    """Read stored user tokens from Credential Manager and refresh if expired."""
    raw = cm_read_secret(f"tokens/{user_id}")
    if not raw:
        logger.warning("No stored token for user %s; skipping history sync", user_id[:8])
        return None

    try:
        tokens = json.loads(raw)
    except Exception:
        logger.warning("Invalid stored token for user %s; skipping", user_id[:8])
        return None

    if not isinstance(tokens, dict):
        return None

    access_token = tokens.get("access_token")
    refresh_token = tokens.get("refresh_token")
    try:
        expires_at = int(tokens.get("expires_at") or 0)
    except (TypeError, ValueError):
        expires_at = 0

    now_ts = int(time.time())
    if access_token and (not expires_at or now_ts < expires_at - 60):
        return str(access_token)

    if refresh_token:
        refreshed = cloud_refresh_session(str(refresh_token))
        if refreshed and refreshed.get("access_token"):
            try:
                expires_in = int(refreshed.get("expires_in") or 0)
            except (TypeError, ValueError):
                expires_in = 0
            if expires_in <= 0:
                expires_in = 3600
            new_tokens = {
                "access_token": refreshed["access_token"],
                "refresh_token": refreshed.get("refresh_token") or refresh_token,
                "expires_in": expires_in,
                "expires_at": int(time.time()) + expires_in,
            }
            cm_write_secret(f"tokens/{user_id}", json.dumps(new_tokens))
            return str(new_tokens["access_token"])

    return str(access_token) if access_token else None


def _is_rest_activity_id_duplicate(status_code: int, body_text: str) -> bool:
    """Return True only when PostgREST reports a 23505 violation on activity_id."""
    if status_code != 409 or not body_text:
        return False
    try:
        payload = json.loads(body_text)
    except Exception:
        return False
    if not isinstance(payload, dict) or payload.get("code") != "23505":
        return False
    parts = [str(payload.get(k) or "") for k in ("message", "details", "hint")]
    return "activity_id" in " ".join(parts).lower()


def _rest_insert_history_record(cloud_record: Dict[str, Any], access_token: str) -> str:
    """Thread-safe INSERT-only POST to Supabase REST report_history with user JWT.

    Returns 'synced', 'retry_auth', or 'failed'.
    """
    base_url = (core.config.SUPABASE_URL or "").strip().rstrip("/")
    anon_key = (core.config.SUPABASE_ANON_KEY or "").strip()
    if not base_url or not anon_key:
        return "failed"

    endpoint = f"{base_url}/rest/v1/report_history"
    data = json.dumps(cloud_record).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        method="POST",
        headers={
            "apikey": anon_key,
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_SYNC_HTTP_TIMEOUT) as resp:
            if 200 <= resp.status < 300:
                return "synced"
            return "failed"
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        if _is_rest_activity_id_duplicate(e.code, body):
            return "synced"
        if e.code == 401:
            return "retry_auth"
        logger.warning(
            "History sync HTTP %s for activity %s: %s",
            e.code,
            str(cloud_record.get("activity_id", ""))[:8],
            body[:200],
        )
        return "failed"
    except Exception as e:
        logger.warning(
            "History sync request failed for activity %s: %s",
            str(cloud_record.get("activity_id", ""))[:8],
            type(e).__name__,
        )
        return "failed"


def _refresh_user_access_token(user_id: str) -> Optional[str]:
    """Force-refresh a user's access token using the stored refresh token."""
    raw = cm_read_secret(f"tokens/{user_id}")
    if not raw:
        return None
    try:
        tokens = json.loads(raw)
    except Exception:
        return None
    refresh_token = tokens.get("refresh_token") if isinstance(tokens, dict) else None
    if not refresh_token:
        return None
    refreshed = cloud_refresh_session(str(refresh_token))
    if not refreshed or not refreshed.get("access_token"):
        return None
    try:
        expires_in = int(refreshed.get("expires_in") or 0)
    except (TypeError, ValueError):
        expires_in = 0
    if expires_in <= 0:
        expires_in = 3600
    new_tokens = {
        "access_token": refreshed["access_token"],
        "refresh_token": refreshed.get("refresh_token") or refresh_token,
        "expires_in": expires_in,
        "expires_at": int(time.time()) + expires_in,
    }
    cm_write_secret(f"tokens/{user_id}", json.dumps(new_tokens))
    return str(new_tokens["access_token"])


def sync_pending_history(batch_size: int = 50) -> Dict[str, int]:
    """Sync pending report history records to Supabase cloud.

    Each record is inserted via thread-safe HTTPS REST POST using the creating
    user's JWT (retrieved from Windows Credential Manager and auto-refreshed
    when expired). RLS on Supabase ensures users can only insert their own
    rows (user_id = auth.uid()).

    Unattended records (user_id IS NULL) are skipped and remain local-only.

    Idempotency: activity_id is the primary key; duplicate inserts
    (unique violation on activity_id) are treated as already synced.

    Returns a dict with 'synced', 'failed', 'skipped' counts.
    """
    base_url = (core.config.SUPABASE_URL or "").strip()
    anon_key = (core.config.SUPABASE_ANON_KEY or "").strip()
    if not base_url or not anon_key:
        logger.debug("Supabase URL/anon key not configured; skipping history sync")
        return {"synced": 0, "failed": 0, "skipped": 0}

    with _SYNC_LOCK:
        pending = get_pending_history(limit=batch_size)
        synced = 0
        failed = 0
        skipped = 0
        synced_ids: list = []

        for record in pending:
            user_id = record.get("user_id")
            if not user_id:
                skipped += 1
                continue

            access_token = _get_fresh_access_token(user_id)
            if not access_token:
                skipped += 1
                continue

            # Prepare the record for cloud insert (INSERT only; RLS enforced)
            cloud_record = {
                "activity_id": record["activity_id"],
                "user_id": record["user_id"],
                "device_id": record["device_id"],
                "category": record["category"],
                "activity_type": record["activity_type"],
                "input_filename": record.get("input_filename"),
                "timestamp": record["timestamp"],
                "status": record["status"],
                "duration_ms": record.get("duration_ms"),
                "error_summary": record.get("error_summary"),
                "app_version": record.get("app_version"),
                "created_at": record["created_at"],
            }

            outcome = _rest_insert_history_record(cloud_record, access_token)
            if outcome == "retry_auth":
                refreshed_token = _refresh_user_access_token(user_id)
                if refreshed_token:
                    outcome = _rest_insert_history_record(cloud_record, refreshed_token)

            if outcome == "synced":
                synced_ids.append(record["activity_id"])
                synced += 1
            else:
                failed += 1

        if synced_ids:
            try:
                mark_count = mark_history_synced(synced_ids)
                logger.info("Synced %d report history records to cloud", mark_count)
            except Exception as e:
                logger.warning("Failed to mark synced records: %s", e)

        return {"synced": synced, "failed": failed, "skipped": skipped}


def is_history_sync_running() -> bool:
    """Return True if the background history sync worker thread is alive."""
    return _SYNC_THREAD is not None and _SYNC_THREAD.is_alive()


def trigger_history_sync() -> None:
    """Wake the background history sync worker thread immediately (non-blocking)."""
    if is_history_sync_running():
        _SYNC_WAKE_EVENT.set()


def start_history_sync_thread(interval_seconds: int = 30) -> bool:
    """Start the daemon thread that periodically syncs pending report history."""
    global _SYNC_THREAD
    if is_history_sync_running():
        return True
    base_url = (core.config.SUPABASE_URL or "").strip()
    anon_key = (core.config.SUPABASE_ANON_KEY or "").strip()
    if not base_url or not anon_key:
        return False

    _SYNC_THREAD_STOP.clear()
    wait_seconds = max(5, int(interval_seconds))

    def _worker() -> None:
        logger.info("Cloud report history sync worker started (interval=%ss)", wait_seconds)
        # Flush any previously queued records shortly after startup.
        while not _SYNC_THREAD_STOP.is_set():
            try:
                result = sync_pending_history()
                if result["synced"] > 0 or result["failed"] > 0:
                    logger.info("Cloud history sync tick: %s", result)
            except Exception:
                logger.exception("Cloud history sync tick failed unexpectedly")
            _SYNC_WAKE_EVENT.wait(timeout=wait_seconds)
            _SYNC_WAKE_EVENT.clear()

    _SYNC_THREAD = threading.Thread(target=_worker, name="cloud-history-sync", daemon=True)
    _SYNC_THREAD.start()
    return True


def sync_pending_history_wrapper() -> None:
    """Wrapper for background thread execution. Catches all exceptions."""
    try:
        result = sync_pending_history()
        logger.debug("Cloud sync completed: %s", result)
    except Exception:
        logger.exception("Cloud sync failed unexpectedly")
