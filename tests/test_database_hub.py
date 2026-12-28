"""
Tests for Central Operations Database Hub & IR Status Generator.
"""

import io
import pytest
import openpyxl
import pandas as pd
from web.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")
    monkeypatch.setattr("processes.ir_status.service.IR_STATUS_DIR", tmp_path / "ir_status")

    # Create dummy Database.xlsx
    db_dir = tmp_path / "database"
    db_dir.mkdir(parents=True, exist_ok=True)
    df_db = pd.DataFrame([
        {
            "MSISDN": "8801844221919",
            "Master Account": "1001",
            "Company Name": "SQUARE PHARMACUETICALS LTD",
            "Account Number": "2001",
            "C. Holder Name": "SQUARE",
            "Card No": "********43794",
            "Expiry": "04--30",
            "BANK": "CITY",
            "Card/Deduction Status": "N/A",
            "Brand": "Robi",
        }
    ])
    df_db.to_excel(db_dir / "Database.xlsx", index=False)

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_database_hub_view_and_ir_status_moved(client):
    """Database Hub no longer embeds IR Status; legacy links redirect to standalone page."""
    resp = client.get("/database")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    assert "Operations Database Hub" in html
    assert "Database File Passwords &amp; Decryption" in html or "Database File Passwords & Decryption" in html
    assert "IR Status Generator" not in html
    assert "fieldIrService" not in html
    assert "panelIrStatus" not in html

    # Legacy IR Status URLs remain redirect-compatible.
    legacy_tab = client.get("/database?tab=ir-status", follow_redirects=False)
    assert legacy_tab.status_code == 302
    assert legacy_tab.headers["Location"].endswith("/ir-status")

    legacy_shortcut = client.get("/database/ir-status", follow_redirects=False)
    assert legacy_shortcut.status_code == 302
    assert legacy_shortcut.headers["Location"].endswith("/ir-status")

    # Standalone IR Status page contains the compact source strip, Rules button and bulk workspace.
    ir_resp = client.get("/ir-status")
    assert ir_resp.status_code == 200
    ir_html = ir_resp.get_data(as_text=True)
    assert "IR Status Generator" in ir_html
    assert "Current Balance" in ir_html
    assert "btnIrStatusRules" in ir_html
    assert 'href="/ir-status/rules"' in ir_html
    assert "irSourceStrip" in ir_html
    assert "irBulkModeContainer" in ir_html
    assert "Multiple MSISDN Status Generator" in ir_html
    assert "irFieldMappingCard" not in ir_html
    assert "fieldMappingCard" not in ir_html
    assert "templateUploadForm" not in ir_html
    assert "Single MSISDN" not in ir_html

    # Rules page contains the field mapping / on-off toggles and template manager.
    rules_resp = client.get("/ir-status/rules")
    assert rules_resp.status_code == 200
    rules_html = rules_resp.get_data(as_text=True)
    assert "IR Status Rules" in rules_html
    assert "IR Status Field Mapping" in rules_html or "IR Status Fields, Sources" in rules_html
    assert "IR Service Status" in rules_html
    assert "Current Balance BDT" in rules_html
    assert "IR Unbilled BDT" in rules_html
    assert "Credit Exposure BDT" in rules_html
    assert "Initial Credit Limit" in rules_html
    assert "Deposit Amount" in rules_html
    assert "Card/Deduction Status" in rules_html
    assert "Total Credit Limit (SD+ Initial Limit)" in rules_html
    assert "field-enabled-toggle" in rules_html
    assert "templateUploadForm" in rules_html


def test_database_password_endpoints(client):
    """Test saving Robi, Airtel and Master Excel passwords."""
    # Save Robi password
    res_robi = client.post(
        "/database/set-brand-password",
        json={"brand": "robi", "password": "RobiPass2026"},
        headers={"X-Requested-With": "XMLHttpRequest"}
    )
    assert res_robi.status_code == 200
    assert res_robi.get_json()["passwords"]["robi"] == "RobiPass2026"

    # Save Airtel password
    res_airtel = client.post(
        "/database/set-brand-password",
        json={"brand": "airtel", "password": "AirtelPass2026"},
        headers={"X-Requested-With": "XMLHttpRequest"}
    )
    assert res_airtel.status_code == 200
    assert res_airtel.get_json()["passwords"]["airtel"] == "AirtelPass2026"

    # Save Master password
    res_master = client.post(
        "/database/set-excel-password",
        json={"password": "MasterSecure2026"},
        headers={"X-Requested-With": "XMLHttpRequest"}
    )
    assert res_master.status_code == 200
    assert res_master.get_json()["password_saved"] is True


def test_lookup_msisdn_endpoint(client):
    """Test looking up MSISDN for IR Status auto-fill."""
    # Test valid MSISDN present in database
    resp = client.get("/database/api/lookup-msisdn?msisdn=01844221919")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["found"] is True
    assert data["msisdn"] == "8801844221919"
    assert data["company_name"] == "SQUARE PHARMACUETICALS LTD"
    assert data["card_no"] == "********43794"
    assert data["expiry"] == "04--30"
    assert data["bank"] == "CITY"

    # Test non-existent MSISDN
    resp_missing = client.get("/database/api/lookup-msisdn?msisdn=8801999999999")
    assert resp_missing.status_code == 200
    assert resp_missing.get_json()["found"] is False


def test_download_ir_status_excel(client):
    """Legacy single-record download fills the active M_IR Status template."""
    payload = {
        "msisdn": "8801844221919",
        "company_name": "SQUARE PHARMACUETICALS LTD",
        "ir_service_status": "Active",
        "hlr_status": "Active",
        "cbs_status": "Active",
        "ir_data_plan": "RoamData_weekly_4GB+30min_tk1399_CP",
        "current_balance": "0",
        "ir_unbilled": "0",
        "credit_exposure": "0",
        "write_off_amount": "N/A",
        "initial_credit_limit": "5000",
        "deposit_amount": "0",
        "total_credit_limit": "5000",
        "card_no": "********43794",
        "expiry": "04--30",
        "bank": "CITY",
        "open_invoices": "0",
        "barring_reason": "N/A",
        "card_status": "N/A",
    }
    resp = client.post("/database/api/ir-status/download-excel", json=payload)
    assert resp.status_code == 200
    assert "application/vnd.openxmlformats" in resp.content_type

    # Verify Excel content follows the built-in M_IR Status template.
    wb = openpyxl.load_workbook(io.BytesIO(resp.data))
    ws = wb.active
    assert ws.title == "Sheet1"
    assert ws.max_row == 2
    headers = [c.value for c in ws[1]]
    assert headers[:16] == [
        "MSISDN",
        "Name",
        "HLR Status",
        "CBS Status",
        "IR Pack",
        "IR CB",
        "IR UB",
        "Credit Exp.",
        "DEPOSIT",
        "IR LIMIT",
        "Total Credit Limit",
        "Write Off",
        "No. of Open Invoices",
        "Card No",
        "Expiry",
        "Bank",
    ]
    row = [c.value for c in ws[2]]
    assert row[headers.index("MSISDN")] == "8801844221919"
    assert row[headers.index("Name")] == "SQUARE PHARMACUETICALS LTD"
    assert row[headers.index("IR Pack")] == "RoamData_weekly_4GB+30min_tk1399_CP"
    assert row[headers.index("IR CB")] == 0
    assert row[headers.index("Total Credit Limit")] == 5000
    assert row[headers.index("Card No")] == "********43794"
    assert row[headers.index("Bank")] == "CITY"
