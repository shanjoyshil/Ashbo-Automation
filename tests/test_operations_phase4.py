"""Phase 4 Operations, Readiness & Immutable Audit Trail Tests."""

import json
from pathlib import Path

from core.audit import get_recent_audit_logs, record_audit_event
from web.app import create_app


def test_ready_endpoint():
    app = create_app()
    client = app.test_client()
    resp = client.get("/ready")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ready"
    assert data["storage_ready"] is True
    assert data["db_ready"] is True


def test_audit_trail_writes_jsonl_and_sqlite_with_masking(tmp_path: Path):
    jsonl_file = tmp_path / "audit.jsonl"
    db_file = tmp_path / "audit.db"

    record_audit_event(
        action="upload_db",
        category="database",
        target="card 4111222233334444",
        details={"note": "4111-2222-3333-9999"},
        actor_ip="127.0.0.1",
        jsonl_path=jsonl_file,
        db_path=db_file,
    )
    record_audit_event(
        action="save_rule",
        category="rules_studio",
        target="prebar_null",
        actor_ip="127.0.0.1",
        jsonl_path=jsonl_file,
        db_path=db_file,
    )

    assert jsonl_file.exists()
    lines = jsonl_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert "4111222233334444" not in first["target"]
    assert "****-****-****-4444" in first["target"]
    assert "****-****-****-9999" in first["details"]["note"]

    all_logs = get_recent_audit_logs(limit=10, db_path=db_file)
    assert len(all_logs) == 2
    assert all_logs[0]["action"] == "save_rule"

    db_only = get_recent_audit_logs(limit=10, category="database", db_path=db_file)
    assert len(db_only) == 1
    assert db_only[0]["action"] == "upload_db"


def test_audit_logs_endpoint_is_local_only_without_password():
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    # Local operators do not need a Rules Studio password
    resp_ok = client.get("/reports-engine/api/audit-logs?limit=5")
    assert resp_ok.status_code == 200
    assert resp_ok.get_json()["success"] is True

    # Non-local clients are blocked
    resp_remote = client.get(
        "/reports-engine/api/audit-logs?limit=5",
        environ_base={"REMOTE_ADDR": "203.0.113.20"},
    )
    assert resp_remote.status_code == 403
