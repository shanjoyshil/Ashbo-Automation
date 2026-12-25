"""
Tests for Web Application and Dashboard Layer.
"""

import pytest
from web.app import create_app
from web.catalog import get_modules_by_team, get_categories, IR_MODULES, PAYMENT_MODULES, RECONCILIATION_MODULES


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_catalog_functions():
    """Verify catalog retrieves correct modules and categories."""
    ir_modules = get_modules_by_team("ir")
    assert len(ir_modules) == len(IR_MODULES)
    assert len(ir_modules) > 0
    assert ir_modules[0].generate_action is not None

    payment_modules = get_modules_by_team("payment")
    assert len(payment_modules) == len(PAYMENT_MODULES)

    reconciliation_modules = get_modules_by_team("reconciliation")
    assert len(reconciliation_modules) == len(RECONCILIATION_MODULES)

    categories = get_categories(ir_modules)
    assert "All" in categories
    assert "Prebar Reports" in categories
    assert "Enhancement Reports" in categories


def test_dashboard_default_ir(client):
    """Test dashboard default view loads IR team."""
    response = client.get("/dashboard?team=ir")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # 3 teams menu exists
    assert "IR" in html
    assert "Payment" in html
    assert "Reconciliation" in html

    # Credit limit module is active
    assert "Credit Limit" in html
    assert "/credit-limit" in html

    # Source files input hub exists
    assert "Source Files Input" in html
    assert "Prebar Skytech" in html
    assert "Welcome Call Report" in html
    assert "Current Balance" in html
    assert "Dunning Class" in html
    assert "Ageing" in html


def test_dashboard_team_payment(client):
    """Test dashboard payment team redirects directly to Payment Update and stays isolated from IR tools."""
    response = client.get("/dashboard?team=payment")
    assert response.status_code == 302
    assert "/payment/dashboard" in response.headers["Location"]
    assert "tab=update" in response.headers["Location"]

    followed = client.get("/dashboard?team=payment", follow_redirects=True)
    assert followed.status_code == 200
    html = followed.get_data(as_text=True)
    assert "Payment Update" in html
    assert "Payment Workspace" in html
    assert "Payment Rules Studio" in html
    assert "IR Team Workspace" not in html
    assert "CDR Workspace" not in html


def test_dashboard_team_reconciliation(client):
    """Test dashboard reconciliation team view is strictly isolated from IR tools."""
    response = client.get("/dashboard?team=reconciliation")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Reconciliation" in html
    assert "Phase 2 Roadmap" in html
    assert "Billing vs General Ledger" in html
    assert "Reconciliation Workspace" in html
    assert "IR Team Workspace" not in html
    assert "Rules Studio" not in html
    assert "CDR Workspace" not in html


def test_credit_limit_get(client):
    """Test credit limit page GET request."""
    response = client.get("/credit-limit")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "<h1>Credit Limit</h1>" in html
    assert "date_from" in html
    assert "date_to" in html
    assert "output_filename" in html
    assert "max_emails" in html


def test_credit_limit_progress_not_found(client):
    """Test progress endpoint returns 404 for nonexistent job."""
    response = client.get("/credit-limit/progress/nonexistent-id")
    assert response.status_code == 404


def test_dashboard_mail_table_reports(client):
    """Verify the 3 mail-copy daily reports render View & Copy boxed table controls."""
    response = client.get("/dashboard?team=ir&view=modules")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "mailTableModal" in html
    assert "Copy Table for Mail / Excel" in html
    assert "openMailTableModal" in html
    assert "View &amp; Copy" in html


def test_disabled_rule_hidden_from_upload_and_download(tmp_path, monkeypatch):
    """Disabling all rules of a slot in Rules Studio hides it from both Upload and Download."""
    import core.rule_engine as rule_engine_mod
    import web.routes.reports_engine as reports_engine_routes
    import web.routes.dashboard as dashboard_routes
    import web.catalog as catalog_mod
    from core.source_files import SourceFileManager

    test_rules = tmp_path / "rules.json"
    mgr = rule_engine_mod.RuleEngineManager(rules_path=test_rules)
    monkeypatch.setattr(reports_engine_routes, "rule_manager", mgr)
    monkeypatch.setattr(dashboard_routes, "RuleEngineManager", lambda *a, **kw: mgr)
    monkeypatch.setattr(catalog_mod, "RuleEngineManager", lambda *a, **kw: mgr)
    monkeypatch.setattr(dashboard_routes, "source_manager", SourceFileManager(storage_dir=tmp_path / "src"))

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        # Initially welcome_call_corporate is active -> Welcome Call slot & report appear
        html_before = test_client.get("/dashboard?team=ir").get_data(as_text=True)
        assert "Welcome Call Report" in html_before
        assert "Daily activation report of corporate A/C" in html_before

        # Toggle welcome_call_corporate OFF via Rules Studio toggle endpoint
        resp = test_client.post(
            "/reports-engine/rules/toggle/welcome_call_corporate",
            json={"is_active": False},
        )
        assert resp.status_code == 200
        assert resp.get_json()["is_active"] is False

        # After disabling -> hidden from both Upload table/dropdown AND Report Modules & Downloads
        html_after = test_client.get("/dashboard?team=ir").get_data(as_text=True)
        assert "Welcome Call Report" not in html_after
        assert "Daily activation report of corporate A/C" not in html_after
        assert "hidden (disabled in Rules Studio)" in html_after

        # Toggle back ON -> reappears in both
        resp_on = test_client.post(
            "/reports-engine/rules/toggle/welcome_call_corporate",
            json={"is_active": True},
        )
        assert resp_on.status_code == 200
        assert resp_on.get_json()["is_active"] is True

        html_restored = test_client.get("/dashboard?team=ir").get_data(as_text=True)
        assert "Welcome Call Report" in html_restored
        assert "Daily activation report of corporate A/C" in html_restored
