"""Focused tests for cloud history sync reliability, server guards, and IR Status fast path."""

from __future__ import annotations

import io
import json
import os
import socket
import sqlite3
import time
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

import cloud_sync
import core.config as cfg
import core.report_history as rh
import run_server
from processes.ir_status.service import IRStatusService


def _init_temp_db(monkeypatch, tmp_path: Path) -> Path:
    import importlib
    import sys

    global cloud_sync, rh
    # Handle sys.modules reloads triggered by earlier auth/history test modules.
    active_cfg = sys.modules.get("core.config", cfg)
    monkeypatch.setattr(active_cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr(active_cfg, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(active_cfg, "SUPABASE_ANON_KEY", "anon-test-key")
    rh = importlib.import_module("core.report_history")
    cloud_sync = importlib.import_module("cloud_sync")
    monkeypatch.setattr(rh.core.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cloud_sync.core.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cloud_sync.core.config, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(cloud_sync.core.config, "SUPABASE_ANON_KEY", "anon-test-key")
    rh.init_history_db()
    return tmp_path / "portal_state.db"


def _insert_history_row(db_path: Path, activity_id: str, user_id: str | None, category: str = "Payment") -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT INTO report_history
            (activity_id, user_id, device_id, category, activity_type,
             input_filename, timestamp, status, duration_ms, error_summary,
             app_version, created_at, synced)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                activity_id,
                user_id,
                "dev-1",
                category,
                "Generate",
                "sample.xlsx",
                now,
                "Success",
                120,
                None,
                "1.4.2",
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


class _FakeResponse:
    def __init__(self, status: int = 201):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_load_auth_enabled_from_env_file_respects_existing_env(monkeypatch, tmp_path: Path):
    fake_server = tmp_path / "run_server.py"
    fake_server.write_text("", encoding="utf-8")
    (tmp_path / ".env").write_text("AUTH_ENABLED=true\n", encoding="utf-8")
    monkeypatch.setattr(run_server, "__file__", str(fake_server))

    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    run_server._load_auth_enabled_from_env_file()
    assert os.environ["AUTH_ENABLED"] == "true"

    monkeypatch.setenv("AUTH_ENABLED", "false")
    run_server._load_auth_enabled_from_env_file()
    assert os.environ["AUTH_ENABLED"] == "false"


def test_ensure_port_available_exits_when_port_already_bound():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        busy_port = sock.getsockname()[1]
        with pytest.raises(SystemExit) as exc_info:
            run_server._ensure_port_available("127.0.0.1", busy_port)
        assert exc_info.value.code == 1
    finally:
        sock.close()


def test_sync_pending_history_posts_with_user_jwt_and_marks_synced(monkeypatch, tmp_path: Path):
    db_path = _init_temp_db(monkeypatch, tmp_path)
    _insert_history_row(db_path, "act-1", "user-1", category="Payment")
    _insert_history_row(db_path, "act-unattended", None, category="IR")

    captured = []

    def fake_urlopen(req, timeout=15):
        captured.append((req.full_url, req.get_method(), dict(req.header_items()), json.loads(req.data.decode("utf-8"))))
        return _FakeResponse(status=201)

    tokens = json.dumps({"access_token": "jwt-123", "refresh_token": "ref-123", "expires_at": 9999999999})
    with patch.object(cloud_sync, "cm_read_secret", return_value=tokens), patch.object(
        cloud_sync.urllib.request, "urlopen", side_effect=fake_urlopen
    ):
        result = cloud_sync.sync_pending_history()

    assert result == {"synced": 1, "failed": 0, "skipped": 0}
    assert len(captured) == 1
    url, method, headers, payload = captured[0]
    assert url == "https://example.supabase.co/rest/v1/report_history"
    assert method == "POST"
    assert headers["Authorization"] == "Bearer jwt-123"
    assert headers["Apikey"] == "anon-test-key"
    assert payload["activity_id"] == "act-1"
    assert payload["user_id"] == "user-1"
    assert payload["category"] == "Payment"

    conn = sqlite3.connect(str(db_path))
    try:
        synced_flag = conn.execute("SELECT synced FROM report_history WHERE activity_id='act-1'").fetchone()[0]
        unattended_flag = conn.execute("SELECT synced FROM report_history WHERE activity_id='act-unattended'").fetchone()[0]
    finally:
        conn.close()
    assert synced_flag == 1
    assert unattended_flag == 0


def test_sync_pending_history_handles_duplicate_activity_id_only(monkeypatch, tmp_path: Path):
    db_path = _init_temp_db(monkeypatch, tmp_path)
    _insert_history_row(db_path, "act-dup", "user-1")
    _insert_history_row(db_path, "act-other-409", "user-1")

    def fake_urlopen(req, timeout=15):
        payload = json.loads(req.data.decode("utf-8"))
        if payload["activity_id"] == "act-dup":
            body = json.dumps({"code": "23505", "message": "duplicate key violates report_history_activity_id_key"})
        else:
            body = json.dumps({"code": "23505", "message": "duplicate key violates some_other_constraint"})
        raise urllib.error.HTTPError(req.full_url, 409, "Conflict", {}, io.BytesIO(body.encode("utf-8")))

    tokens = json.dumps({"access_token": "jwt-123", "refresh_token": "ref-123", "expires_at": 9999999999})
    with patch.object(cloud_sync, "cm_read_secret", return_value=tokens), patch.object(
        cloud_sync.urllib.request, "urlopen", side_effect=fake_urlopen
    ):
        result = cloud_sync.sync_pending_history()

    assert result == {"synced": 1, "failed": 1, "skipped": 0}


def test_sync_pending_history_refreshes_expired_token_on_401(monkeypatch, tmp_path: Path):
    db_path = _init_temp_db(monkeypatch, tmp_path)
    _insert_history_row(db_path, "act-refresh", "user-1")

    calls = []

    def fake_urlopen(req, timeout=15):
        auth = req.get_header("Authorization")
        calls.append(auth)
        if auth == "Bearer stale-jwt":
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"{}"))
        return _FakeResponse(status=201)

    tokens = json.dumps({"access_token": "stale-jwt", "refresh_token": "ref-123", "expires_at": 9999999999})
    written = {}

    def fake_write(suffix, val):
        written[suffix] = val
        return True

    with patch.object(cloud_sync, "cm_read_secret", return_value=tokens), patch.object(
        cloud_sync, "cm_write_secret", side_effect=fake_write
    ), patch.object(
        cloud_sync, "cloud_refresh_session", return_value={"access_token": "fresh-jwt", "refresh_token": "ref-456", "expires_in": 3600}
    ), patch.object(
        cloud_sync.urllib.request, "urlopen", side_effect=fake_urlopen
    ):
        result = cloud_sync.sync_pending_history()

    assert result == {"synced": 1, "failed": 0, "skipped": 0}
    assert calls == ["Bearer stale-jwt", "Bearer fresh-jwt"]
    assert "tokens/user-1" in written
    assert json.loads(written["tokens/user-1"])["access_token"] == "fresh-jwt"


def test_get_valid_access_token_fails_closed_when_expired_and_refresh_fails(monkeypatch):
    import web.routes.auth as auth_routes

    expired_tokens = {
        "access_token": "expired-jwt",
        "refresh_token": "dead-refresh",
        "expires_at": int(time.time()) - 300,
    }
    monkeypatch.setattr(auth_routes, "_read_stored_tokens", lambda uid: expired_tokens)
    monkeypatch.setattr(auth_routes.cloud_sync, "cloud_refresh_session", lambda rt: None)

    assert auth_routes.get_valid_access_token("user-expired") is None


def test_ir_status_config_payload_uses_manifest_columns_without_reading_index(tmp_path: Path):
    svc = IRStatusService(base_dir=tmp_path)
    (tmp_path / "current_balance").mkdir(parents=True, exist_ok=True)
    manifest = {
        "current_balance": {
            "original_filename": "cb.csv",
            "stored_filename": "current_balance.csv",
            "columns": ["MSISDN", "CURRENT_BALANCE", "DEPOSIT_AMOUNT", "TOTAL_CREDIT_LIMIT"],
            "msisdn_column": "MSISDN",
        }
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with patch.object(svc, "_load_cb_index", side_effect=AssertionError("Must not load index JSON for config")):
        payload = svc.get_config_payload()

    assert payload["success"] is True
    assert "CURRENT_BALANCE" in payload["current_balance_columns"]
    assert "DEPOSIT_AMOUNT" in payload["current_balance_columns"]
