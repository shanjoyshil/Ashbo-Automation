"""Security & Production Readiness Phase 1 verification tests."""

from pathlib import Path
from unittest.mock import patch

import pytest
from werkzeug.security import generate_password_hash

from core.security import _symmetric_decrypt, _symmetric_encrypt
from web.app import create_app


def test_vercel_requires_explicit_session_secret(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("FLASK_SECRET_KEY", raising=False)

    with pytest.raises(RuntimeError, match="FLASK_SECRET_KEY"):
        create_app()


def test_health_endpoint():
    app = create_app()
    client = app.test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["storage_ready"] is True


def test_download_blocks_sensitive_files_and_allows_outputs(tmp_path: Path, monkeypatch):
    import web.routes.files as files_mod

    monkeypatch.setattr(files_mod, "OUTPUT_DIR", tmp_path)
    valid_file = tmp_path / "sample_report.xlsx"
    valid_file.write_bytes(b"dummy-xlsx")

    secret_file = tmp_path / ".env"
    secret_file.write_text("SECRET=123", encoding="utf-8")

    app = create_app()
    client = app.test_client()

    # Blocked dotfile / non-allowlisted extension
    assert client.get("/download/.env").status_code == 404
    assert client.get("/download/run_server.py").status_code == 404
    assert client.get("/download/..%2F.env").status_code == 404

    # Allowed output file
    r_ok = client.get("/download/sample_report.xlsx")
    assert r_ok.status_code == 200
    assert r_ok.data == b"dummy-xlsx"


def test_rules_studio_has_no_password_gate():
    """Rules Studio must work without any password and legacy password routes are gone."""
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    page = client.get("/reports-engine/rules")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Rules Studio Password" not in html
    assert "/api/rules-studio/verify-password" not in html

    for path in (
        "/api/rules-studio/verify-password",
        "/api/rules-studio/lock",
        "/api/rules-studio/status",
        "/api/rules-studio/change-password",
    ):
        assert client.post(path, json={"password": "anything"}).status_code == 404


def test_rules_studio_mutations_work_without_password(tmp_path, monkeypatch):
    """Rule save/toggle/delete/preview work locally without any password session."""
    import web.routes.reports_engine as reports_engine_routes
    from core.rule_engine import RuleEngineManager

    temp_rules = RuleEngineManager(rules_path=tmp_path / "rules.json")
    monkeypatch.setattr(reports_engine_routes, "rule_manager", temp_rules)

    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    save = client.post(
        "/reports-engine/rules/save",
        json={
            "id": "security_test_rule",
            "title": "Security Test Rule",
            "source_slot": "prebar",
            "filters": [{"column": "CUSTOMER_TYPE", "operator": "is_null", "value": ""}],
        },
    )
    assert save.status_code == 200
    assert save.get_json()["success"] is True

    toggle = client.post(
        "/reports-engine/rules/toggle/security_test_rule",
        json={"is_active": False},
    )
    assert toggle.status_code == 200
    assert toggle.get_json()["is_active"] is False

    preview = client.post(
        "/reports-engine/rules/preview",
        json={"source_slot": "prebar"},
    )
    assert preview.status_code in (200, 400)
    assert preview.status_code not in (401, 403)

    deleted = client.post(
        "/reports-engine/rules/delete/security_test_rule",
        headers={"Accept": "application/json"},
    )
    assert deleted.status_code in (200, 302)
    assert temp_rules.get_rule("security_test_rule") is None


def test_ir_unbill_rule_controls_no_password_required(monkeypatch):
    """IR Unbill rule endpoints share the portal access model, not a password gate."""
    import web.routes.ir_unbill as unbill_mod

    class RulesService:
        def __init__(self):
            self.rules = {"phase2_rules": {"approved_status_terms": ["APPROV"]}}

        def get_rules(self):
            return self.rules

        def set_rules(self, data):
            self.rules = data
            return data

    monkeypatch.setattr(unbill_mod, "IRUnbillService", RulesService)
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    got = client.get("/ir-unbill/api/rules")
    assert got.status_code == 200
    assert got.get_json()["phase2_rules"]["approved_status_terms"] == ["APPROV"]

    saved = client.post("/ir-unbill/api/rules", json={"phase2_rules": {"approved_status_terms": ["APPROV", "OK"]}})
    assert saved.status_code == 200
    assert saved.get_json()["status"] == "success"

    # Remote clients are still blocked by the local-only guard
    remote = client.get("/ir-unbill/api/rules", environ_base={"REMOTE_ADDR": "203.0.113.10"})
    assert remote.status_code == 403


def test_local_only_guard_blocks_remote_clients_and_untrusted_hosts(monkeypatch):
    monkeypatch.delenv("PORTAL_ALLOW_REMOTE", raising=False)
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    local = client.get("/health")
    assert local.status_code == 200

    remote = client.get("/health", environ_base={"REMOTE_ADDR": "203.0.113.50"})
    assert remote.status_code == 403

    bad_host = client.get("/health", base_url="http://evil.example.com")
    assert bad_host.status_code == 403

    # Explicit opt-in is required for non-local deployments
    monkeypatch.setenv("PORTAL_ALLOW_REMOTE", "1")
    monkeypatch.setenv("PORTAL_ALLOWED_HOSTS", "portal.example.com")
    remote_ok = client.get("/health", base_url="http://portal.example.com", environ_base={"REMOTE_ADDR": "203.0.113.50"})
    assert remote_ok.status_code == 200
    unlisted_host = client.get("/health", base_url="http://other.example.com", environ_base={"REMOTE_ADDR": "203.0.113.50"})
    assert unlisted_host.status_code == 403


def test_csrf_blocks_cross_origin_and_missing_origin_requests():
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    r_cross = client.post(
        "/reports-engine/rules/preview",
        json={"source_slot": "prebar"},
        headers={"Origin": "https://evil.example.com"},
    )
    assert r_cross.status_code == 403

    # X-Forwarded-Host must not let a spoofed origin pass (ProxyFix is opt-in only)
    r_forwarded_origin = client.post(
        "/reports-engine/rules/preview",
        json={"source_slot": "prebar"},
        headers={
            "Origin": "https://preview.example.com",
            "X-Forwarded-Host": "preview.example.com",
        },
    )
    assert r_forwarded_origin.status_code == 403

    r_sec_fetch = client.post(
        "/reports-engine/rules/preview",
        json={"source_slot": "prebar"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r_sec_fetch.status_code == 403

    r_null_origin = client.post(
        "/reports-engine/rules/preview",
        json={"source_slot": "prebar"},
        headers={"Origin": "null"},
    )
    assert r_null_origin.status_code == 403

    # Non-JSON (form) POST with no Origin/Referer/CSRF token is rejected
    r_missing = client.post(
        "/reports-engine/rules/preview",
        data={"source_slot": "prebar"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert r_missing.status_code == 403
    assert "same-origin" in r_missing.get_json()["error"].lower()

    # Cross-origin form POST is rejected
    r_cross_form = client.post(
        "/reports-engine/rules/preview",
        data={"source_slot": "prebar"},
        headers={"Origin": "https://evil.example.com"},
    )
    assert r_cross_form.status_code == 403

    # Same-origin form POST passes CSRF (route itself may return 400/415)
    r_form_ok = client.post(
        "/reports-engine/rules/preview",
        data={"source_slot": "prebar"},
        headers={"Origin": "http://localhost"},
    )
    assert r_form_ok.status_code not in (401, 403)

    # Per-session CSRF token works without Origin header
    client.get("/reports-engine/rules")
    with client.session_transaction() as sess:
        token = sess.get("csrf_token")
    assert token
    r_token_ok = client.post(
        "/reports-engine/rules/preview",
        data={"source_slot": "prebar"},
        headers={"X-CSRF-Token": token, "Sec-Fetch-Site": "same-origin"},
    )
    assert r_token_ok.status_code not in (401, 403)

    bad_token = client.post(
        "/reports-engine/rules/preview",
        data={"source_slot": "prebar"},
        headers={"X-CSRF-Token": "wrong-token", "Sec-Fetch-Site": "same-origin"},
    )
    assert bad_token.status_code == 403


def test_security_headers_and_health_reported():
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert "Content-Security-Policy" in resp.headers
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"


def test_symmetric_fallback_encryption_roundtrip_and_tamper():
    token = _symmetric_encrypt("!SecretTelecomPass123")
    assert token.startswith("ENC1:")
    assert _symmetric_decrypt(token) == "!SecretTelecomPass123"

    # Tampering must fail closed
    tampered = token[:-2] + ("00" if not token.endswith("00") else "ff")
    assert _symmetric_decrypt(tampered) == ""


def test_portable_mode_encrypts_with_portable_key(monkeypatch):
    import core.security as security_mod

    fake_key = b"\x07" * 32
    monkeypatch.setenv("PORTAL_PORTABLE", "1")
    monkeypatch.setattr(security_mod, "_get_or_create_local_master_key", lambda: fake_key)

    token = security_mod.dpapi_encrypt("PortableSecret#123")
    assert token.startswith("ENC1:")
    assert security_mod.dpapi_decrypt(token) == "PortableSecret#123"


def test_portable_marker_file_enables_portable_encryption(tmp_path, monkeypatch):
    import core.security as security_mod

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / ".portable_mode").write_text("portable\n", encoding="utf-8")
    monkeypatch.delenv("PORTAL_PORTABLE", raising=False)
    monkeypatch.setattr(security_mod, "_PROJECT_DATA_DIR", data_dir)
    monkeypatch.setattr(security_mod, "_is_windows", lambda: True)

    token = security_mod.dpapi_encrypt("MarkerSecret#123")
    assert token.startswith("ENC1:")
    assert (data_dir / ".local_master_key").is_file()
    assert security_mod.dpapi_decrypt(token) == "MarkerSecret#123"
