"""Security & Production Readiness Phase 1 verification tests."""

from pathlib import Path
from unittest.mock import patch

import pytest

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


def test_rules_studio_mutations_require_auth():
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    r_save = client.post("/reports-engine/rules/save", json={"id": "x", "title": "t"})
    assert r_save.status_code == 401

    r_toggle = client.post("/reports-engine/rules/toggle/some_rule", json={"is_active": False})
    assert r_toggle.status_code == 401

    r_del = client.post("/reports-engine/rules/delete/some_rule", headers={"Accept": "application/json"})
    assert r_del.status_code == 401

    r_reset = client.post("/reports-engine/rules/reset-defaults", headers={"Accept": "application/json"})
    assert r_reset.status_code == 401

    r_prev = client.post("/reports-engine/rules/preview", json={"source_slot": "prebar"})
    assert r_prev.status_code == 401


def test_rules_studio_bootstrap_fails_closed_without_password(monkeypatch):
    import web.routes.reports_engine as rep_mod

    monkeypatch.setattr(rep_mod, "DEFAULT_ADMIN_PWD", "")
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    with patch.object(rep_mod, "get_admin_password_hash", return_value=""):
        response = client.post(
            "/api/rules-studio/verify-password",
            json={"password": "any-value"},
        )

    assert response.status_code == 503
    assert "RULES_STUDIO_DEFAULT_PASSWORD" in response.get_json()["error"]


def test_rules_studio_configured_password_bootstraps(monkeypatch):
    import web.routes.reports_engine as rep_mod

    configured_password = "test-only-configured-password"
    monkeypatch.setattr(rep_mod, "DEFAULT_ADMIN_PWD", configured_password)
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    with patch.object(rep_mod, "get_admin_password_hash", return_value=""), patch.object(
        rep_mod, "set_admin_password"
    ) as set_password:
        response = client.post(
            "/api/rules-studio/verify-password",
            json={"password": configured_password},
        )

    assert response.status_code == 200
    assert response.get_json()["success"] is True
    set_password.assert_called_once_with(configured_password)


def test_rules_studio_login_rate_limiting(monkeypatch):
    import web.routes.reports_engine as rep_mod
    monkeypatch.setattr(rep_mod, "DEFAULT_ADMIN_PWD", "test-only-password")

    with rep_mod._LOGIN_RATE_LOCK:
        rep_mod._FAILED_LOGINS.clear()

    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    with patch.object(rep_mod, "get_admin_password_hash", return_value=""):
        for _ in range(5):
            r = client.post(
                "/api/rules-studio/verify-password",
                json={"password": "wrong-password"},
            )
            assert r.status_code == 401

        r_blocked = client.post(
            "/api/rules-studio/verify-password",
            json={"password": "wrong-password"},
        )
        assert r_blocked.status_code == 429

    with rep_mod._LOGIN_RATE_LOCK:
        rep_mod._FAILED_LOGINS.clear()


def test_cross_origin_csrf_blocked():
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    r_cross = client.post(
        "/api/rules-studio/lock",
        headers={"Origin": "https://evil.example.com"},
    )
    assert r_cross.status_code == 403

    r_sec_fetch = client.post(
        "/api/rules-studio/lock",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r_sec_fetch.status_code == 403


def test_symmetric_fallback_encryption_roundtrip_and_tamper():
    token = _symmetric_encrypt("!SecretTelecomPass123")
    assert token.startswith("ENC1:")
    assert _symmetric_decrypt(token) == "!SecretTelecomPass123"

    # Tampering must fail closed
    tampered = token[:-2] + ("00" if not token.endswith("00") else "ff")
    assert _symmetric_decrypt(tampered) == ""
