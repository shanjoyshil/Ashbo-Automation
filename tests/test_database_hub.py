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


def test_database_hub_view_and_tabs(client):
    """Test database view renders both Hub and IR Status tabs."""
    resp = client.get("/database")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    assert "Operations Database Hub" in html
    assert "Database File Passwords &amp; Decryption" in html or "Database File Passwords & Decryption" in html
    assert "IR Status Generator" in html
    assert "IR Service Status" in html
    assert "HLR Status (Roaming)" in html
    assert "Roaming CBS Bill Summery Status" in html
    assert "Total Credit Limit (SD+ Initial Limit)" in html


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
    """Test downloading 2-column formatted Excel file for IR Status."""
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

    # Verify Excel content and structure
    wb = openpyxl.load_workbook(io.BytesIO(resp.data))
    ws = wb.active
    assert ws.title == "IR Status"
    assert ws.max_row == 19
    assert ws.max_column == 2

    # Check first row (MSISDN)
    assert ws.cell(row=1, column=1).value == "MSISDN"
    assert ws.cell(row=1, column=2).value == "8801844221919"

    # Check Company row
    assert ws.cell(row=2, column=1).value == "Company/Owner Name"
    assert ws.cell(row=2, column=2).value == "SQUARE PHARMACUETICALS LTD"

    # Check Total Limit row
    assert ws.cell(row=13, column=1).value == "Total Credit Limit (SD+ Initial Limit)"
    assert str(ws.cell(row=13, column=2).value) == "5000"
