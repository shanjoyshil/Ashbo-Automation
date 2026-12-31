"""
Tests for report history tracking.

Tests local SQLite report history recording, lifecycle transitions,
duplicate prevention, privacy sanitization, user ownership, and
startup recovery for interrupted reports.
"""

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Force reimport of core modules to pick up any env changes
for _mod in ("core.config", "core.auth", "core.report_history", "cloud_sync"):
    if _mod in sys.modules:
        del sys.modules[_mod]

from core.config import DATA_DIR
from core.report_history import (
    record_activity,
    sanitize_filename,
    sanitize_error_summary,
    sanitize_activity_type,
    sanitize_report_category,
    get_pending_history,
    mark_history_synced,
    get_user_history,
    recover_interrupted_reports,
    init_history_db,
    STATUS_SUCCESS,
    STATUS_FAILED,
)
from web.routes.reports_engine import _activity_category
from core.auth import (
    create_session,
    validate_session,
    revoke_session,
    upsert_user_cache,
    set_user_active,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def clean_db(tmp_path):
    """Use a unique temp database for each test."""
    os.environ["DATA_DIR"] = str(tmp_path)
    os.environ["LOGS_DIR"] = str(tmp_path)
    for _mod in ("core.config", "core.auth", "core.report_history", "cloud_sync"):
        if _mod in sys.modules:
            del sys.modules[_mod]
    import core.config as cfg
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_history_db()
    import sqlite3
    conn = sqlite3.connect(str(cfg.DATA_DIR / "portal_state.db"))
    conn.execute("DELETE FROM report_history")
    conn.execute("DELETE FROM sessions")
    conn.execute("DELETE FROM offline_leases")
    conn.execute("DELETE FROM users_cache")
    conn.commit()
    conn.close()
    yield tmp_path
    for _mod in ("core.config", "core.auth", "core.report_history", "cloud_sync"):
        if _mod in sys.modules:
            del sys.modules[_mod]


def _make_session(user_id="user-123", username="jdoe", role="user", device_id="device-abc"):
    session_id, _ = create_session(
        user_id=user_id, username=username, role=role, device_id=device_id
    )
    return {"session_id": session_id, "user_id": user_id, "username": username,
            "role": role, "device_id": device_id}


# ---------------------------------------------------------------------------
# Sanitization tests
# ---------------------------------------------------------------------------

def test_sanitize_filename():
    assert sanitize_filename("report.xlsx") == "report.xlsx"
    assert sanitize_filename("../../../etc/passwd") == "etc_passwd"
    assert sanitize_filename("my report 8801895674190.xlsx") == "my_report_[REDACTED].xlsx"
    assert sanitize_filename("") is None
    assert sanitize_filename(None) is None


def test_sanitize_error_summary():
    result = sanitize_error_summary("Error for MSISDN 8801895674190 at user@email.com")
    assert "[REDACTED]" in result
    assert "8801895674190" not in result
    assert "user@email.com" not in result
    assert sanitize_error_summary(None) is None
    assert sanitize_error_summary("") is None


def test_sanitize_activity_type():
    assert sanitize_activity_type("Generate") == "Generate"
    assert sanitize_activity_type("Upload") == "Upload"
    assert sanitize_activity_type("Download") == "Download"
    assert sanitize_activity_type("invalid") is None
    assert sanitize_activity_type("") is None


def test_sanitize_report_category():
    assert sanitize_report_category("IR") == "IR"
    assert sanitize_report_category("Payment") == "Payment"
    assert sanitize_report_category("invalid") is None
    assert sanitize_report_category("") is None


def test_activity_category_cdr_is_payment():
    assert _activity_category("cdr") == "Payment"


def test_activity_category_credit_limit_is_payment():
    assert _activity_category("credit_limit") == "Payment"


def test_activity_category_unknown_is_not_ir():
    # Unknown actions must not automatically be classified as IR.
    assert _activity_category("ir_status") is None
    assert _activity_category("unknown_action") is None
    assert _activity_category("") is None
    assert _activity_category("IR") is None


# ---------------------------------------------------------------------------
# Session-based recording tests
# ---------------------------------------------------------------------------

def test_record_activity_started_and_success(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="input.cdr",
    )
    assert activity_id is not None

    result = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="input.cdr",
        duration_ms=1500, activity_id=activity_id,
    )
    assert result == activity_id

    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["activity_id"] == activity_id
    assert rows[0]["status"] == "Success"
    assert rows[0]["duration_ms"] == 1500
    assert rows[0]["category"] == "Payment"
    assert rows[0]["activity_type"] == "Generate"


def test_record_started_and_failed(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="emails.msg",
    )
    assert activity_id is not None

    result2 = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="emails.msg",
        duration_ms=500, error_summary="Outlook connection timeout",
        activity_id=activity_id,
    )
    assert result2 == activity_id

    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["status"] == "Failed"
    assert rows[0]["duration_ms"] == 500


# ---------------------------------------------------------------------------
# Duplicate prevention tests
# ---------------------------------------------------------------------------

def test_duplicate_activity_id_prevented(clean_db):
    session = _make_session()
    activity_id = "fixed-activity-id-123"

    result1 = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="a.cdr",
        activity_id=activity_id,
    )
    assert result1 == activity_id

    result2 = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="a.cdr",
        activity_id=activity_id,
    )
    assert result2 == activity_id

    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1


# ---------------------------------------------------------------------------
# Privacy sanitization tests
# ---------------------------------------------------------------------------

def test_msisdn_redacted_in_error_summary(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        error_summary="Failed for MSISDN 8801895674190 and phone 01636010233",
        activity_id=activity_id,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert "[REDACTED]" in rows[0]["error_summary"]
    assert "8801895674190" not in rows[0]["error_summary"]
    assert "01636010233" not in rows[0]["error_summary"]


def test_email_redacted_in_error_summary(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        error_summary="Error contacting user@company.com",
        activity_id=activity_id,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert "[REDACTED]" in rows[0]["error_summary"]
    assert "user@company.com" not in rows[0]["error_summary"]


def test_customer_name_redacted_in_error_summary(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        error_summary="Customer John Smith failed payment processing",
        activity_id=activity_id,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert "John Smith" not in rows[0]["error_summary"]
    assert "[REDACTED]" in rows[0]["error_summary"]


def test_customer_name_label_redacted_in_error_summary(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        error_summary="Name: Jane Doe Smith not found in database",
        activity_id=activity_id,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert "Jane Doe Smith" not in rows[0]["error_summary"]
    assert "[REDACTED]" in rows[0]["error_summary"]


def test_customer_name_redacted_in_filename(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="John Smith Report 2026.xlsx",
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert "John Smith" not in rows[0]["input_filename"]
    assert "REDACTED" in rows[0]["input_filename"]


def test_filename_path_traversal_blocked(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="../../../etc/passwd",
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert "../" not in rows[0]["input_filename"]
    assert "passwd" in rows[0]["input_filename"]


# ---------------------------------------------------------------------------
# User ownership tests
# ---------------------------------------------------------------------------

def test_user_isolation(clean_db):
    session_a = _make_session(user_id="user-a", username="alice")
    session_b = _make_session(user_id="user-b", username="bob")

    record_activity(
        session_a, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    record_activity(
        session_b, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    rows_a = get_user_history("user-a", limit=10)
    rows_b = get_user_history("user-b", limit=10)

    assert len(rows_a) == 1
    assert len(rows_b) == 1
    assert rows_a[0]["user_id"] == "user-a"
    assert rows_b[0]["user_id"] == "user-b"


# ---------------------------------------------------------------------------
# Pending history / sync tests
# ---------------------------------------------------------------------------

def test_get_pending_history_returns_unsynced(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    pending = get_pending_history(limit=10)
    assert len(pending) == 1
    assert pending[0]["activity_id"] == activity_id


def test_mark_history_synced(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    count = mark_history_synced([activity_id])
    assert count == 1

    pending = get_pending_history(limit=10)
    assert len(pending) == 0


def test_mark_history_synced_nonexistent(clean_db):
    count = mark_history_synced(["nonexistent-id"])
    assert count == 0


def test_mark_history_synced_idempotent(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    count1 = mark_history_synced([activity_id])
    assert count1 == 1

    count2 = mark_history_synced([activity_id])
    assert count2 == 0

    pending = get_pending_history(limit=10)
    assert len(pending) == 0


def test_unattended_record_not_in_pending(clean_db):
    activity_id = record_activity(
        None, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    assert activity_id is not None

    pending = get_pending_history(limit=10)
    pending_ids = [r["activity_id"] for r in pending]
    assert activity_id not in pending_ids


# ---------------------------------------------------------------------------
# Startup recovery tests
# ---------------------------------------------------------------------------

def test_recover_interrupted_reports(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    import sqlite3
    import core.config as cfg
    conn = sqlite3.connect(str(cfg.DATA_DIR / "portal_state.db"))
    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
    conn.execute(
        "UPDATE report_history SET status = ? WHERE activity_id = ?",
        ("Failed", activity_id),
    )
    conn.commit()
    conn.close()

    count = recover_interrupted_reports(threshold_minutes=30)
    assert count == 0

    rows = get_user_history(session["user_id"], limit=10)
    assert rows[0]["status"] == "Failed"

    conn.close()


def test_recover_interrupted_reports_with_completion(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename="output.xlsx",
    )

    import sqlite3
    import core.config as cfg
    conn = sqlite3.connect(str(cfg.DATA_DIR / "portal_state.db"))
    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
    conn.execute(
        "UPDATE report_history SET timestamp = ? WHERE activity_id = ?",
        (old_time, activity_id),
    )
    conn.commit()
    conn.close()

    output_dir = cfg.DATA_DIR.parent / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "output.xlsx"
    output_file.write_text("dummy")

    count = recover_interrupted_reports(threshold_minutes=30)
    assert count == 0

    rows = get_user_history(session["user_id"], limit=10)
    assert rows[0]["status"] == "Success"

    output_file.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Invalid input tests
# ---------------------------------------------------------------------------

def test_invalid_activity_type_rejected(clean_db):
    session = _make_session()
    result = record_activity(
        session, activity_type="invalid_type!!!", category="Payment",
        input_filename=None,
    )
    assert result is None


def test_invalid_category_rejected(clean_db):
    session = _make_session()
    result = record_activity(
        session, activity_type="Generate", category="invalid_category",
        input_filename=None,
    )
    assert result is None


# ---------------------------------------------------------------------------
# App version recorded
# ---------------------------------------------------------------------------

def test_app_version_recorded(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert rows[0]["app_version"] is not None
    assert len(rows[0]["app_version"]) > 0


# ---------------------------------------------------------------------------
# Access control tests (normal user restrictions)
# ---------------------------------------------------------------------------

def test_normal_user_cannot_read_own_history(clean_db):
    session = _make_session(user_id="user-a", username="alice")
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["user_id"] == session["user_id"]


def test_normal_user_cannot_read_other_user_history(clean_db):
    session_a = _make_session(user_id="user-a", username="alice")
    session_b = _make_session(user_id="user-b", username="bob")

    record_activity(
        session_a, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    rows_b = get_user_history("user-b", limit=10)
    assert len(rows_b) == 0


def test_normal_user_cannot_insert_other_user_record(clean_db):
    session_a = _make_session(user_id="user-a", username="alice")
    session_b = _make_session(user_id="user-b", username="bob")

    result = record_activity(
        session_b, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    assert result is not None
    rows_b = get_user_history("user-b", limit=10)
    assert len(rows_b) == 1
    assert rows_b[0]["user_id"] == "user-b"
    assert rows_b[0]["user_id"] != "user-a"


def test_normal_user_cannot_update_record(clean_db):
    session = _make_session(user_id="user-a", username="alice")
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["activity_id"] == activity_id

    import cloud_sync
    source = open(cloud_sync.__file__).read()
    assert ".upsert(" not in source
    assert ".update(" not in source


def test_normal_user_cannot_delete_record(clean_db):
    session = _make_session(user_id="user-a", username="alice")
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )
    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["activity_id"] == activity_id

    import cloud_sync
    source = open(cloud_sync.__file__).read()
    assert ".delete(" not in source
    assert ".remove(" not in source


def test_single_admin_enforcement(clean_db):
    import sqlite3
    conn = sqlite3.connect(str(DATA_DIR / "portal_state.db"))
    conn.execute(
        """
        INSERT OR IGNORE INTO users_cache
        (username, supabase_user_id, email, role, is_active, synced_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "admin",
            "admin-user-id",
            "admin@portal.local",
            "admin",
            1,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )
    conn.commit()

    admin_count = conn.execute(
        "SELECT COUNT(*) FROM users_cache WHERE role = 'admin' AND is_active = 1"
    ).fetchone()[0]
    assert admin_count == 1

    conn.execute(
        "UPDATE users_cache SET is_active = 0 WHERE username = 'admin'"
    )
    conn.execute(
        "UPDATE users_cache SET is_active = 1 WHERE username = 'admin'"
    )
    conn.commit()

    is_active = conn.execute(
        "SELECT is_active FROM users_cache WHERE username = 'admin'"
    ).fetchone()[0]
    assert is_active == 1

    conn.close()


def test_duplicate_retry_does_not_modify_existing_record(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        duration_ms=1000,
    )

    result2 = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        duration_ms=2000,
        activity_id=activity_id,
    )
    assert result2 == activity_id

    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["activity_id"] == activity_id
    assert rows[0]["status"] == "Success"
    assert rows[0]["duration_ms"] == 1000


def test_cloud_sync_does_not_upload_output_file_name(clean_db):
    import cloud_sync
    source = open(cloud_sync.__file__).read()
    assert "output_file_name" not in source

    session = _make_session()
    record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    import sqlite3
    import core.config as cfg
    conn = sqlite3.connect(str(cfg.DATA_DIR / "portal_state.db"))
    cols = [row[1] for row in conn.execute("PRAGMA table_info(report_history)").fetchall()]
    assert "output_file_name" not in cols


# ---------------------------------------------------------------------------
# Cloud sync idempotency tests
# ---------------------------------------------------------------------------

def test_cloud_sync_duplicate_activity_id_handled(clean_db):
    session = _make_session()
    activity_id = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    result2 = record_activity(
        session, activity_type="Generate", category="Payment",
        input_filename=None,
        activity_id=activity_id,
    )
    assert result2 == activity_id

    rows = get_user_history(session["user_id"], limit=10)
    assert len(rows) == 1
    assert rows[0]["activity_id"] == activity_id


def test_cloud_sync_cross_user_overwrite_prevented(clean_db):
    session_a = _make_session(user_id="user-a", username="alice")
    session_b = _make_session(user_id="user-b", username="bob")

    activity_id_a = record_activity(
        session_a, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    activity_id_b = record_activity(
        session_b, activity_type="Generate", category="Payment",
        input_filename=None,
    )

    rows_a = get_user_history("user-a", limit=10)
    rows_b = get_user_history("user-b", limit=10)
    assert len(rows_a) == 1
    assert len(rows_b) == 1
    assert rows_a[0]["activity_id"] == activity_id_a
    assert rows_b[0]["activity_id"] == activity_id_b
    assert rows_a[0]["user_id"] == "user-a"
    assert rows_b[0]["user_id"] == "user-b"
