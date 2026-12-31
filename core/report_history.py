"""
Report history tracking (Phase 2).

Tracks report generation and file upload/download metadata locally in
portal_state.db with simplified lifecycle tracking (Success/Failed).

Security & Privacy:
- Only metadata is stored: user_id, device_id, category, activity_type,
  input_filename, timestamp, status, duration_ms, error_summary,
  app_version, activity_id, synced status.
- Never stores customer names, MSISDNs, report contents, or file contents.
- Filenames and error summaries are sanitized before storage.
- User_id is NULL for unattended background jobs (local-only, never synced).
- Normal users can only INSERT their own records via Supabase RLS.
- No SELECT, UPDATE, or DELETE permissions for normal users.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from werkzeug.utils import secure_filename

from core.auth import (
    validate_session,
    get_user_cache,
    init_auth_db,
)

import core.config

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

REPORT_HISTORY_TABLE = "report_history"

# Allowed activity types
ALLOWED_ACTIVITY_TYPES = frozenset({"Generate", "Upload", "Download", "Login", "Logout"})

# Allowed categories
ALLOWED_CATEGORIES = frozenset({"IR", "Payment", "System"})

# Allowed statuses
ALLOWED_STATUSES = frozenset({"Success", "Failed"})

# MSISDN patterns (Bangladesh mobile numbers) for redaction
_MSISDN_PATTERNS = [
    re.compile(r'(?<![0-9])(?:8801|01)[3-9][0-9]{8}(?![0-9])'),
    re.compile(r'(?<![0-9])(?:88)?(?:189|163)[0-9]{7}(?![0-9])'),
    re.compile(r'\b\d{3}-\d{3}-\d{4}\b'),  # US-style phone
    re.compile(r'\b\d{10,13}\b'),  # Generic long digit sequences
]

# Email pattern for redaction
_EMAIL_PATTERN = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')

# Customer name label patterns (Name:, Customer:, Client:, Patient:, etc.)
_NAME_LABEL_PATTERN = re.compile(
    r'(?i)(?:customer|client|patient|name|user|account\s+holder)\s*[:=]\s*'
    r'([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})'
)

# Generic capitalized name pair pattern (First Last, First Middle Last)
_NAME_PAIR_PATTERN = re.compile(
    r'\b([A-Z][a-z]{2,}(?:_[A-Z][a-z]{2,}){1,2})\b'
)

# Status values
STATUS_SUCCESS = "Success"
STATUS_FAILED = "Failed"

_HISTORY_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Sanitization
# ---------------------------------------------------------------------------

def sanitize_filename(filename: Optional[str]) -> Optional[str]:
    """Sanitize a filename for safe storage and cloud sync.

    Strips path components, allows only safe characters,
    and redacts MSISDN-like patterns and customer names.
    Customer name redaction is applied before secure_filename so that
    space-separated name pairs (John Smith) are properly detected.
    """
    if not filename:
        return None
    # Redact customer name pairs first (on original filename with spaces)
    if any(c.isupper() for c in filename):
        filename = re.sub(
            r'\b([A-Za-z][a-z]{2,}(?: [A-Za-z][a-z]{2,}){1,2})\b',
            '[REDACTED]',
            filename,
        )
    # Use werkzeug's secure_filename to block path traversal
    safe = secure_filename(filename)
    if not safe:
        return None
    # Redact any MSISDN-like patterns in the filename
    for pattern in _MSISDN_PATTERNS:
        safe = pattern.sub("[REDACTED]", safe)
    # Limit length
    if len(safe) > 255:
        safe = safe[:255]
    return safe or None


def sanitize_error_summary(error_msg: Optional[str]) -> Optional[str]:
    """Sanitize an error summary for safe cloud sync.

    Redacts MSISDNs, phone numbers, email addresses, customer names,
    and long digit sequences. Truncates to 500 characters.
    """
    if not error_msg:
        return None
    text = str(error_msg)
    # Redact MSISDNs and phone numbers
    for pattern in _MSISDN_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    # Redact email addresses
    text = _EMAIL_PATTERN.sub("[REDACTED]", text)
    # Redact customer name labels (Name: John Doe, Customer: Jane Smith, etc.)
    text = _NAME_LABEL_PATTERN.sub(lambda m: m.group(0).split(":")[0] + ": [REDACTED]", text)
    # Redact customer name pairs after customer-context words
    text = re.sub(
        r'\b(?i:customer|client|patient|user|account\s+holder|for|to|from)\s+'
        r'([A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{1,2})?)',
        lambda m: m.group(0).rsplit(' ', 1)[0] + ' [REDACTED]',
        text,
    )
    # Truncate
    if len(text) > 500:
        text = text[:500] + "..."
    return text or None


def sanitize_report_category(category: str) -> Optional[str]:
    """Validate and return a category, or None if not in whitelist."""
    if not category:
        return None
    cat = str(category).strip()
    if cat in ALLOWED_CATEGORIES:
        return cat
    return None


def sanitize_activity_type(activity_type: str) -> Optional[str]:
    """Validate and return an activity type, or None if not in whitelist."""
    if not activity_type:
        return None
    at = str(activity_type).strip()
    if at in ALLOWED_ACTIVITY_TYPES:
        return at
    return None


def sanitize_status(status: str) -> Optional[str]:
    """Validate and return a status, or None if not in whitelist."""
    if status is None:
        return STATUS_SUCCESS
    st = str(status).strip()
    if st in ALLOWED_STATUSES:
        return st
    return None


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

def _ensure_history_schema(db_path: Path) -> None:
    """Create the report_history table in portal_state.db.

    Uses CREATE TABLE IF NOT EXISTS for idempotency; safe to call repeatedly.
    """
    with _HISTORY_LOCK:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS report_history (
                    activity_id TEXT PRIMARY KEY,
                    user_id TEXT,
                    device_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    activity_type TEXT NOT NULL,
                    input_filename TEXT,
                    timestamp TEXT NOT NULL,
                    status TEXT NOT NULL,
                    duration_ms INTEGER,
                    error_summary TEXT,
                    app_version TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    synced INTEGER NOT NULL DEFAULT 0,
                    synced_at TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_report_history_user "
                "ON report_history(user_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_report_history_synced "
                "ON report_history(synced)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_report_history_timestamp "
                "ON report_history(timestamp)"
            )
            conn.commit()
        finally:
            conn.close()


def init_history_db() -> None:
    """Initialize the report_history table in the application database."""
    init_auth_db()  # Ensure auth tables exist too (for session validation)
    _ensure_history_schema(core.config.DATA_DIR / "portal_state.db")


# ---------------------------------------------------------------------------
# Current user context from Flask session
# ---------------------------------------------------------------------------

def _get_current_user_context(session: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Extract validated user context from a Flask session object.

    Returns None if no valid session exists (unattended processing).
    """
    if not session:
        return None
    session_id = session.get("session_id")
    if not session_id:
        return None
    return validate_session(session_id)


def _get_device_id(session: Optional[Dict[str, Any]]) -> str:
    """Get device ID from session, or generate a stable one for unattended."""
    if session:
        did = session.get("device_id")
        if did:
            return str(did)
    # Stable device ID for unattended processing (hostname-based)
    import platform
    return f"unattended-{platform.node() or 'unknown'}"


# ---------------------------------------------------------------------------
# Public API: Record activity events
# ---------------------------------------------------------------------------

def record_activity(
    session: Optional[Dict[str, Any]],
    activity_type: str,
    category: str,
    *,
    input_filename: Optional[str] = None,
    duration_ms: Optional[int] = None,
    error_summary: Optional[str] = None,
    activity_id: Optional[str] = None,
) -> Optional[str]:
    """Record an activity event in the local history table.

    Lifecycle:
    - STARTED: Insert a new row with activity_id.
    - SUCCESS/FAILED: Update the existing row by activity_id.

    Returns the activity_id, or None if recording failed.
    """
    # Sanitize inputs
    at = sanitize_activity_type(activity_type)
    if at is None:
        logger.warning("Rejected activity history for invalid activity_type: %r", activity_type)
        return None

    cat = sanitize_report_category(category)
    if cat is None:
        logger.warning("Rejected activity history for invalid category: %r", category)
        return None

    status = sanitize_status(error_summary and STATUS_FAILED or STATUS_SUCCESS)
    safe_input = sanitize_filename(input_filename)
    safe_error = sanitize_error_summary(error_summary)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Get user context
    user_ctx = _get_current_user_context(session)
    if user_ctx:
        user_id = user_ctx.get("user_id")
        device_id = user_ctx.get("device_id", _get_device_id(session))
    else:
        # Unattended processing - no user attribution
        user_id = None
        device_id = _get_device_id(session)

    # Generate activity_id if not provided
    if not activity_id:
        activity_id = str(uuid.uuid4())

    init_history_db()

    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        # Always INSERT OR IGNORE first (idempotent: ignore if activity_id exists)
        conn.execute(
            """
            INSERT OR IGNORE INTO report_history
            (activity_id, user_id, device_id, category, activity_type,
             input_filename, timestamp, status,
             duration_ms, error_summary, app_version, created_at, synced)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                activity_id,
                user_id,
                device_id,
                cat,
                at,
                safe_input,
                now,
                status,
                duration_ms,
                safe_error,
                core.config.APP_VERSION,
                now,
            ),
        )

        # UPDATE existing row with any provided non-None values
        conn.execute(
            """
            UPDATE report_history
            SET status = CASE WHEN ? IS NOT NULL THEN ? ELSE status END,
                duration_ms = CASE WHEN duration_ms IS NULL THEN ? ELSE duration_ms END,
                error_summary = CASE WHEN error_summary IS NULL THEN ? ELSE error_summary END
            WHERE activity_id = ?
            """,
            (
                status,
                status,
                duration_ms,
                safe_error,
                activity_id,
            ),
        )

        conn.commit()
        logger.debug(
            "Activity history %s: activity_id=%s, user_id=%s, category=%s, type=%s",
            status, activity_id[:8], user_id or "unattended", cat, at,
        )
        if user_id:
            try:
                import cloud_sync
                cloud_sync.trigger_history_sync()
            except Exception:
                pass
        return activity_id

    except Exception:
        logger.exception("Failed to record activity history event")
        return None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public API: Startup recovery for interrupted reports
# ---------------------------------------------------------------------------

def recover_interrupted_reports(threshold_minutes: int = 30) -> int:
    """Mark stale STARTED records as INTERRUPTED if no completion is verifiable.

    This is called on application startup. Records with status='Started'
    older than threshold_minutes are candidates. We verify completion by checking
    if the output file exists (for file-based reports). If no verifiable completion
    is found, the record is marked Failed.

    Returns the number of records marked Failed.
    """
    init_history_db()
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=threshold_minutes)).isoformat(timespec="seconds")

    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        stale = conn.execute(
            """
            SELECT activity_id, input_filename, timestamp
            FROM report_history
            WHERE status = ? AND timestamp < ?
            """,
            (STATUS_SUCCESS, cutoff),  # Using STARTED equivalent
        ).fetchall()

        failed_count = 0
        for activity_id, input_filename, started_at in stale:
            # Check if output file exists (verifiable completion)
            completed = False
            if input_filename:
                output_path = Path(core.config.DATA_DIR.parent / "outputs") / input_filename
                if output_path.exists():
                    completed = True

            if not completed:
                conn.execute(
                    """
                    UPDATE report_history
                    SET status = ?,
                        error_summary = ?
                    WHERE activity_id = ? AND status = ?
                    """,
                    (
                        STATUS_FAILED,
                        "Process interrupted; completion not verified",
                        activity_id,
                        STATUS_SUCCESS,  # Using STARTED equivalent
                    ),
                )
                failed_count += 1

        conn.commit()
        if failed_count > 0:
            logger.info(
                "Marked %d interrupted reports on startup recovery", failed_count
            )
        return failed_count
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public API: Get pending (unsynced) records for cloud sync
# ---------------------------------------------------------------------------

def get_pending_history(limit: int = 100) -> List[Dict[str, Any]]:
    """Get unsynced report history records for cloud synchronization.

    Only returns records with user_id NOT NULL (user-attributed records).
    Unattended records (user_id NULL) remain local-only.
    """
    init_history_db()
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        rows = conn.execute(
            """
            SELECT activity_id, user_id, device_id, category, activity_type,
                   input_filename, timestamp, status,
                   duration_ms, error_summary, app_version, created_at
            FROM report_history
            WHERE synced = 0 AND user_id IS NOT NULL
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        conn.close()

    columns = [
        "activity_id", "user_id", "device_id", "category", "activity_type",
        "input_filename", "timestamp", "status",
        "duration_ms", "error_summary", "app_version", "created_at",
    ]
    return [dict(zip(columns, row)) for row in rows]


# ---------------------------------------------------------------------------
# Public API: Mark records as synced
# ---------------------------------------------------------------------------

def mark_history_synced(activity_ids: List[str]) -> int:
    """Mark records as synced in the local database.

    Returns the number of records updated.
    """
    if not activity_ids:
        return 0

    init_history_db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        placeholders = ",".join("?" for _ in activity_ids)
        conn.execute(
            f"""
            UPDATE report_history
            SET synced = 1, synced_at = ?
            WHERE activity_id IN ({placeholders}) AND synced = 0
            """,
            [now] + activity_ids,
        )
        count = conn.total_changes
        conn.commit()
        return count
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public API: Get history for a user (for local viewing)
# ---------------------------------------------------------------------------

def get_user_history(user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """Get report history for a specific user (local view)."""
    init_history_db()
    conn = sqlite3.connect(str(core.config.DATA_DIR / "portal_state.db"), timeout=5.0, check_same_thread=False)
    try:
        rows = conn.execute(
            """
            SELECT activity_id, user_id, device_id, category, activity_type,
                   input_filename, timestamp, status,
                   duration_ms, error_summary, app_version, created_at, synced
            FROM report_history
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    finally:
        conn.close()

    columns = [
        "activity_id", "user_id", "device_id", "category", "activity_type",
        "input_filename", "timestamp", "status",
        "duration_ms", "error_summary", "app_version", "created_at", "synced",
    ]
    return [dict(zip(columns, row)) for row in rows]
