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


def test_ir_unbill_rule_controls_share_rules_studio_auth(monkeypatch):
    import web.routes.ir_unbill as unbill_mod
    import web.routes.reports_engine as rep_mod


    configured_password = "test-only-unbill-recovery-password"
    monkeypatch.setattr(rep_mod, "DEFAULT_ADMIN_PWD", configured_password)

    class RulesService:
        def get_rules(self):
            return {"phase2_rules": {"approved_status_terms": ["APPROV"]}}

        def set_rules(self, data):
            return data

    monkeypatch.setattr(unbill_mod, "IRUnbillService", RulesService)
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    assert client.get("/ir-unbill/api/rules").status_code == 401
    blocked = client.post("/ir-unbill/api/rules", json={"phase2_rules": {}})
    assert blocked.status_code == 401
    assert blocked.get_json()["error"] == "Authentication required for Rules Studio."
    protected_mutations = [
        ("/ir-unbill/api/rules/add", {"name": "blocked"}),
        ("/ir-unbill/api/rules/delete/example", {}),
        ("/ir-unbill/api/rules/toggle/example", {}),
        ("/ir-unbill/api/rules/quick-override", {"msisdn": "8801712345678"}),
        ("/ir-unbill/api/settings/fixed-decline-numbers", {"numbers": "8801712345678"}),
        ("/ir-unbill/api/kam-mapping", {}),
        ("/ir-unbill/set-brand-password", {"brand": "robi", "password": "secret"}),
        ("/ir-unbill/set-excel-password", {"password": "secret"}),
        ("/ir-unbill/set-dollar-rate", {"dollar_rate": 123}),
    ]
    for path, payload in protected_mutations:
        assert client.post(path, json=payload).status_code == 401

    lock_page = client.get("/reports-engine/rules?return_to=ir_unbill")
    assert lock_page.status_code == 200
    assert b'window.location.href = "/ir-unbill"' in lock_page.data

    with patch.object(rep_mod, "get_admin_password_hash", return_value=""), patch.object(
        rep_mod, "set_admin_password"
    ):
        unlocked = client.post(
            "/api/rules-studio/verify-password",
            json={"password": configured_password},
        )

    assert unlocked.status_code == 200
    assert client.get("/ir-unbill/api/rules").status_code == 200
    saved = client.post("/ir-unbill/api/rules", json={"phase2_rules": {"approved_status_terms": ["APPROV"]}})
    assert saved.status_code == 200
    assert saved.get_json()["status"] == "success"


def test_rules_studio_configured_password_recovers_stale_hash(monkeypatch):
    import web.routes.reports_engine as rep_mod

    configured_password = "test-only-recovery-password"
    old_hash = generate_password_hash("test-only-old-password")
    monkeypatch.setattr(rep_mod, "DEFAULT_ADMIN_PWD", configured_password)
    app = create_app()
    app.config["TESTING"] = False
    client = app.test_client()

    with patch.object(rep_mod, "get_admin_password_hash", return_value=old_hash), patch.object(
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

    r_forwarded_origin = client.post(
        "/api/rules-studio/lock",
        headers={
            "Origin": "https://preview.example.com",
            "X-Forwarded-Host": "preview.example.com",
        },
    )
    assert r_forwarded_origin.status_code == 200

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
