"""
Unit & Integration Tests for IR Unbill Module.

Tests:
1. MSISDN normalization to 880 prefix.
2. Remarks cleaning and MSISDN extraction (e.g. 8801722919490IRUB -> 8801722919490).
3. Expiry date calculation and validation (MMYY, YYMM).
4. Database consolidation with 8 canonical columns:
   MSISDN, Master Account, Company Name, Account Number, C. Holder Name, Card No, Expiry, BANK.
5. Daily Unbill File ingestion, KPI calculations (total MSISDN, current balance, unbilled amount, credit exposure).
6. Cross-matching and classification:
   - Working File (Eligible)
   - Don't Deduct File (Excluded: No Card, Expired Card, Already Deducted in Previous Easypay)
7. Exp2 (=Right(X2,2)&Left(X2,2)) and $$$ (=Round(R2/rate,2)) formula generation.
8. Web routes and APIs.
"""

import io
from pathlib import Path
import openpyxl
import pandas as pd
import pytest
from werkzeug.datastructures import FileStorage

from processes.ir_unbill.service import (
    IRUnbillService,
    _format_msisdn,
    _extract_msisdn_from_remarks,
    _find_msisdn_col,
    is_card_expired,
    DATABASE_COLUMNS,
    TEMPLATE_COLUMNS,
)
from web.app import create_app


def test_format_msisdn():
    assert _format_msisdn("1841998610") == "8801841998610"
    assert _format_msisdn("01841998610") == "8801841998610"
    assert _format_msisdn("8801841998610") == "8801841998610"
    assert _format_msisdn("1620295997") == "8801620295997"
    assert _format_msisdn("+8801712345678") == "8801712345678"
    assert _format_msisdn("881841998610") == "8801841998610"


def test_extract_msisdn_from_remarks():
    # User's exact example: 8801722919490IRUB
    assert _extract_msisdn_from_remarks("8801722919490IRUB") == "8801722919490"
    assert _extract_msisdn_from_remarks("IRUB-8801819234567") == "8801819234567"
    assert _extract_msisdn_from_remarks("Deducted for 01841998610 IRUB bill") == "8801841998610"
    assert _extract_msisdn_from_remarks("Random note without phone") is None


def test_is_card_expired():
    # Past year
    is_exp, reason = is_card_expired("0924")
    assert is_exp is True
    assert "Expired" in reason

    # Far future year
    is_exp2, reason2 = is_card_expired("1229")
    assert is_exp2 is False
    assert "Valid" in reason2

    # Missing / Invalid
    is_exp3, _ = is_card_expired("")
    assert is_exp3 is True
    is_exp4, _ = is_card_expired("12")
    assert is_exp4 is True


def test_ir_unbill_full_pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.IR_UNBILL_DIR", tmp_path)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.TEMPLATES_DIR", tmp_path / "templates")
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    service = IRUnbillService()

    # 1. Upload Robi Roaming Subscribers Excel
    robi_df = pd.DataFrame({
        "MSISDN": ["1841998610", "01811223344"],
        "Master Account": ["MA-ROBI-01", "MA-ROBI-02"],
        "Company Name": ["Robi Corp A", "Robi Corp B"],
        "Account Number": ["ACC101", "ACC102"],
        "C. Holder Name": ["Kamal Hossain", "Jamal Ahmed"],
        "Card No": ["4111111111111111", "5500000000000004"],
        "Expiry": ["1228", "0924"],  # 1228 is valid, 0924 is expired
        "BANK": ["EBL", "Standard Chartered"],
    })
    robi_bytes = io.BytesIO()
    robi_df.to_excel(robi_bytes, index=False, engine="openpyxl")
    robi_bytes.seek(0)

    fs_robi = FileStorage(stream=robi_bytes, filename="Roaming Subscribers_13_11_2026.xlsx")
    meta_robi = service.upload_source("roaming_subscribers", fs_robi)
    assert meta_robi["row_count"] == 2

    # 2. Upload Airtel IR Local Info Excel
    airtel_df = pd.DataFrame({
        "Service_No": ["1620295997", "8801633445566"],
        "MasterAccount": ["MA-AIR-01", "MA-AIR-02"],
        "Company Name": ["Airtel Corp 1", "Airtel Corp 2"],
        "Account No": ["ACC201", "ACC202"],
        "Card Holder Name": ["Rahim Khan", "Karim Ullah"],
        "Card": ["4222222222222222", ""],  # First has card, second has NO card
        "Exp": ["1129", ""],
        "Bank": ["City Bank", "BRAC"],
    })
    airtel_bytes = io.BytesIO()
    airtel_df.to_excel(airtel_bytes, index=False, engine="openpyxl")
    airtel_bytes.seek(0)

    fs_airtel = FileStorage(stream=airtel_bytes, filename="Airtel IR  Local Info_13_11_2026.xlsx")
    meta_airtel = service.upload_source("airtel_roaming", fs_airtel)
    assert meta_airtel["row_count"] == 2

    # Database consolidation check
    db_df = service.get_database_df()
    assert len(db_df) == 4
    for col in DATABASE_COLUMNS:
        assert col in db_df.columns

    # 3. Paste / Load Previous Easypay Deductions
    # User's crucial rule:
    # 8801620295997 was Approved yesterday -> exclude it!
    # 8801841998610 was Declined yesterday -> DO NOT exclude it! Retry today!
    pasted_text = (
        "TXN_ID\tRemarks\tAmount\tTXN STAT\n"
        "TXN1001\t8801620295997IRUB\t5000\tApproved\n"
        "TXN1002\t8801841998610IRUB\t3000\tDeclined\n"
    )
    res_deduct = service.save_pasted_deductions(pasted_text)
    assert res_deduct["count"] == 2
    assert res_deduct["approved"] == 1
    assert res_deduct["declined"] == 1
    # Only Approved (8801620295997) is returned in active exclusion set
    assert service.get_loaded_previous_deductions() == {"8801620295997"}

    # 4. Upload Daily Unbill File
    unbill_df = pd.DataFrame({
        "SL": [1, 2, 3, 4],
        "MSISDN": ["01841998610", "01811223344", "01620295997", "01633445566"],
        "ACCT_CODE": ["A1", "A2", "A3", "A4"],
        "ACCT_NAME": ["N1", "N2", "N3", "N4"],
        "MASTER_ACCT_CODE": ["M1", "M2", "M3", "M4"],
        "MASTER_NAME": ["MN1", "MN2", "MN3", "MN4"],
        "BILLCYCLE": ["1", "1", "1", "1"],
        "CUSTOMER_TYPE": ["Corporate", "Corporate", "Individual", "Individual"],
        "CREDIT_CLASS": ["VIP", "Regular", "VIP", "Regular"],
        "CREDIT_LIMIT": [10000, 10000, 10000, 10000],
        "DEPOSIT": [0, 0, 0, 0],
        "ACCT_CUR_BALANCE": [5000.0, 3000.0, 7000.0, 2000.0],
        "UNBILLED_AMOUNT": [2500.0, 1500.0, 3500.0, 1000.0],
        "AVAILABLE_CREDIT": [2500.0, 5500.0, -500.0, 7000.0],
        "SUB_STATUS": ["Active", "Active", "Active", "Active"],
        "CREDIT_POLICY": ["Standard", "Standard", "Standard", "Standard"],
        "TOTAL_CREDIT_LIMIT": [10000, 10000, 10000, 10000],
        "CREDIT_EXPOSURE": [7500.0, 4500.0, 10500.0, 3000.0],
        "PERCENTAGE": ["75%", "45%", "105%", "30%"],
    })
    unbill_bytes = io.BytesIO()
    unbill_df.to_excel(unbill_bytes, index=False, engine="openpyxl")
    unbill_bytes.seek(0)

    fs_unbill = FileStorage(stream=unbill_bytes, filename="Unbill_14_11_2026.xlsx")
    meta_unbill = service.upload_source("unbill_file", fs_unbill)

    # Verify IMMEDIATE KPI calculation upon upload
    kpis_on_upload = service.get_manifest()["kpi_metrics"]
    assert kpis_on_upload["total_msisdn"] == 4
    assert kpis_on_upload["total_current_balance"] == 17000.0
    assert kpis_on_upload["total_unbilled_amount"] == 8500.0
    assert kpis_on_upload["total_credit_exposure"] == 25500.0

    # 5. Process Unbill Report
    reports = service.process_unbill_report(dollar_rate=122.50)

    # Verify KPI sums
    kpis = reports["kpi_metrics"]
    assert kpis["total_msisdn"] == 4
    assert kpis["total_current_balance"] == 17000.0
    assert kpis["total_unbilled_amount"] == 8500.0
    assert kpis["total_credit_exposure"] == 25500.0

    # Verify Separation:
    # Row 1 (01841998610): Valid card 4111..., Expiry 1228, not deducted -> Working File!
    # Row 2 (01811223344): Card 5500..., but Expiry 0924 (expired) -> Don't Deduct AND Card Expiry!
    # Row 3 (01620295997): Card 4222..., Expiry 1129, but in Previous Easypay -> Don't Deduct!
    # Row 4 (01633445566): No card -> Don't Deduct!
    assert reports["working_file"]["count"] == 1
    assert reports["dont_deduct_file"]["count"] == 3
    assert reports["card_expiry_file"]["count"] == 1
    assert reports["daily_unbill_file"]["count"] == 4
    assert reports["dont_deduct_file"]["reasons"]["no_card"] == 1
    assert reports["dont_deduct_file"]["reasons"]["expired"] == 1
    assert reports["dont_deduct_file"]["reasons"]["already_deducted"] == 1

    # Check downloads for all 4 output workbooks + database + Easy Pay files
    assert service.get_download_path("working") is not None
    assert service.get_download_path("dont_deduct") is not None
    assert service.get_download_path("card_expiry") is not None
    assert service.get_download_path("unbill") is not None
    assert service.get_download_path("database") is not None
    assert service.get_download_path("easypay_txt") is not None
    assert service.get_download_path("easypay_csv") is not None

    # Verify Easy Pay Deduction Files (Main Goal)
    txt_path = service.get_download_path("easypay_txt")
    csv_path = service.get_download_path("easypay_csv")
    assert txt_path and txt_path.is_file()
    assert csv_path and csv_path.is_file()

    with open(txt_path, "r", encoding="utf-8") as f:
        txt_content = f.read().splitlines()
    assert len(txt_content) == 1
    # Verify: NO header, zero spaces, comma-delimited: <CardNo>,<Exp2>,<DedUSD>,<MSISDN>IRUB
    # Row: 4111111111111111,2812,61.22,8801841998610IRUB
    assert txt_content[0] == "4111111111111111,2812,61.22,8801841998610IRUB"
    assert " " not in txt_content[0]

    with open(csv_path, "r", encoding="utf-8") as f:
        csv_content = f.read().splitlines()
    assert csv_content[0] == "Credit CardNo,Card Expiry,DedUSD,MSISDN"
    assert csv_content[1] == "4111111111111111,2812,61.22,8801841998610IRUB"

    # Check that Working_File has formulas & 27 columns
    working_p = service.get_download_path("working")
    assert working_p is not None and working_p.is_file()
    wb_work = openpyxl.load_workbook(str(working_p))
    ws_work = wb_work.active
    assert ws_work.max_column == 27
    assert ws_work.cell(row=2, column=1).value == "8801841998610"
    assert ws_work.cell(row=2, column=2).value in ("01841998610", "1841998610")
    assert ws_work.cell(row=2, column=25).value == "=RIGHT(X2,2)&LEFT(X2,2)"
    assert "=ROUND(R2/122.5" in str(ws_work.cell(row=2, column=27).value)

    # 6. Test Multi-Field Search on Database
    # Search by MSISDN
    res_m = service.search_records(target="database", query="1841998610")
    assert res_m["total"] == 1
    assert res_m["rows"][0]["MSISDN"] == "8801841998610"

    # Search by Full Card No
    res_card_full = service.search_records(target="database", query="4111111111111111")
    assert res_card_full["total"] == 1
    assert res_card_full["rows"][0]["MSISDN"] == "8801841998610"

    # Search by Last 4 Digits of Card
    res_card_last4 = service.search_records(target="database", query="1111")
    assert res_card_last4["total"] == 1
    assert res_card_last4["rows"][0]["Card No"] == "4111111111111111"

    # Search by Expiry
    res_exp = service.search_records(target="database", query="1228")
    assert res_exp["total"] == 1
    assert res_exp["rows"][0]["Expiry"] == "1228"

    # Search by Bank Name
    res_bank = service.search_records(target="database", query="Standard Chartered")
    assert res_bank["total"] == 1
    assert res_bank["rows"][0]["BANK"] == "Standard Chartered"


def test_ir_unbill_routes(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.IR_UNBILL_DIR", tmp_path)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.TEMPLATES_DIR", tmp_path / "templates")
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    resp = client.get("/ir-unbill")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "IR Unbill Hub" in html
    assert "Roaming Subscribers" in html
    assert "Airtel IR Local Info" in html
    assert "Daily Unbill File" in html
    assert "Previous Easypay" in html
    assert "How uploaded files connect to reports" in html
    assert "Rule editing is protected" not in html
    assert 'data-rules-authenticated=' not in html

    # Test Dollar Rate update
    rate_resp = client.post(
        "/ir-unbill/set-dollar-rate",
        json={"dollar_rate": 125.0},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert rate_resp.status_code == 200
    assert rate_resp.get_json()["dollar_rate"] == 125.0

    # Test Excel Password update
    pwd_resp = client.post(
        "/ir-unbill/set-excel-password",
        json={"password": "MySecretPassword123"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert pwd_resp.status_code == 200
    assert pwd_resp.get_json()["password_set"] is True

    # Test Brand Passwords (Robi vs Airtel)
    robi_pwd = client.post(
        "/ir-unbill/set-brand-password",
        json={"brand": "robi", "password": "RobiPass2026"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert robi_pwd.status_code == 200
    assert robi_pwd.get_json()["passwords"]["robi"] == "RobiPass2026"

    airtel_pwd = client.post(
        "/ir-unbill/set-brand-password",
        json={"brand": "airtel", "password": "AirtelPass2026"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert airtel_pwd.status_code == 200
    assert airtel_pwd.get_json()["passwords"]["airtel"] == "AirtelPass2026"

    # Test Paste Deductions
    paste_resp = client.post(
        "/ir-unbill/paste-deductions",
        json={"text": "8801722919490IRUB\n8801841998610\n"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert paste_resp.status_code == 200
    assert paste_resp.get_json()["count"] == 2

    # Test API Search on empty
    resp_search = client.get("/ir-unbill/api/search?target=working&q=")
    assert resp_search.status_code == 200
    assert resp_search.get_json()["total"] == 0

    # Test Rules API (GET and POST)
    rules_get = client.get("/ir-unbill/api/rules")
    assert rules_get.status_code == 200
    assert rules_get.get_json()["previous_deduction_mode"] == "approved_only"

    rules_post = client.post(
        "/ir-unbill/api/rules",
        json={"previous_deduction_mode": "all", "manual_dont_deduct": ["8801819210421"]},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert rules_post.status_code == 200
    assert rules_post.get_json()["rules"]["previous_deduction_mode"] == "all"
    assert "8801819210421" in rules_post.get_json()["rules"]["manual_dont_deduct"]

    # Test Previous Deductions API
    prev_api = client.get("/ir-unbill/api/previous-deductions")
    assert prev_api.status_code == 200
    assert "items" in prev_api.get_json()


def test_multi_sheet_selection_and_ranking(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.IR_UNBILL_DIR", tmp_path)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.TEMPLATES_DIR", tmp_path / "templates")
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    service = IRUnbillService()

    # Create a multi-sheet Airtel workbook with Inactive sheet first, and Roaming_Active second
    wb = openpyxl.Workbook()
    # Sheet 1: Inactive (old expired card for subscriber 8801678665000)
    ws_inact = wb.active
    ws_inact.title = "Inactive"
    ws_inact.append(["MSISDN", "Card Holder Name", "Credit Card No / ACC Number", "EXPIRY(M/Y)", "BANK"])
    ws_inact.append(["8801678665000", "MAHIDUR SHARIF", "5466 1601 3597 8144", "09--17", "CITI bank Master Card"])

    # Sheet 2: Roaming_Active (new active card for subscriber 8801678665000)
    ws_act = wb.create_sheet(title="Roaming_Active 02.08.2026")
    ws_act.append(["MSISDN", "Master Account", "Company Name", "Account Number", "C. Holder Name", "Card No", "Expiry", "BANK"])
    ws_act.append(["8801678665000", "900010885", "DIGICON TECHNOLOGIES LTD.", "200993449.IR", "WAHIDUR SHARIF / MAHIDUR SHARIF", "5466 1604 9737 9204", "03--28", "CITI"])

    airtel_bytes = io.BytesIO()
    wb.save(airtel_bytes)
    airtel_bytes.seek(0)

    fs_airtel = FileStorage(stream=airtel_bytes, filename="Airtel IR Local Info_13_11_2026.xlsx")
    meta = service.upload_source("airtel_roaming", fs_airtel)
    assert meta["row_count"] == 1

    # Merge database
    db_meta = service.merge_database()
    assert db_meta["total_records"] == 1

    db_df = service.get_database_df()
    assert len(db_df) == 1
    row = db_df.iloc[0]
    # Verify the active renewed card was chosen over the expired one
    assert row["Card No"] == "5466 1604 9737 9204"
    assert row["Expiry"] == "03--28"
    assert row["BANK"] == "CITI"
    assert row["Master Account"] == "900010885"
    assert row["Company Name"] == "DIGICON TECHNOLOGIES LTD."
    assert row["C. Holder Name"] == "WAHIDUR SHARIF / MAHIDUR SHARIF"


def test_custom_rules_and_card_note_exclusion(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.IR_UNBILL_DIR", tmp_path)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.TEMPLATES_DIR", tmp_path / "templates")
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    service = IRUnbillService()

    # 1. Test add, toggle, delete custom rule
    rule_data = {
        "name": "Exclude Specific Company",
        "field": "Company Name",
        "condition": "contains",
        "value": "Acme Corp",
        "action": "dont_deduct",
        "reason": "Acme corporate VIP waiver"
    }
    new_rule = service.add_custom_rule(rule_data)
    assert new_rule["id"].startswith("rule_")
    assert new_rule["enabled"] is True

    rules = service.get_rules()
    assert len(rules["custom_rules"]) == 1
    assert rules["custom_rules"][0]["name"] == "Exclude Specific Company"

    # Toggle rule
    toggled = service.toggle_custom_rule(new_rule["id"])
    assert toggled is False
    rules = service.get_rules()
    assert rules["custom_rules"][0]["enabled"] is False

    # Delete rule
    deleted = service.delete_custom_rule(new_rule["id"])
    assert deleted is True
    rules = service.get_rules()
    assert len(rules["custom_rules"]) == 0

    compound = service.add_custom_rule({
        "name": "Company and amount check",
        "filters_logic": "AND",
        "filters": [
            {"field": "Company Name", "condition": "contains", "value": "Acme"},
            {"field": "USD Amount", "condition": "less_than_equal", "value": "50"},
        ],
        "action": "working",
    })
    assert compound["filters_logic"] == "AND"
    assert len(compound["filters"]) == 2
    updated = service.add_custom_rule({
        "id": compound["id"],
        "name": "Company or amount check",
        "filters_logic": "OR",
        "filters": compound["filters"],
        "action": "dont_deduct",
    })
    assert updated["id"] == compound["id"]
    assert updated["filters_logic"] == "OR"
    assert len(service.get_rules()["custom_rules"]) == 1
    with pytest.raises(ValueError):
        service.add_custom_rule({"name": "Invalid", "filters_logic": "XOR", "filters": compound["filters"]})


def test_quick_override_and_remark_scope(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.IR_UNBILL_DIR", tmp_path)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.TEMPLATES_DIR", tmp_path / "templates")
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    service = IRUnbillService()

    # Test quick override force_working
    res = service.quick_override_subscriber("01819322442", "force_working")
    assert res["status"] == "success"
    assert "8801819322442" in res["rules"]["manual_force_working"]
    assert "8801819322442" not in res["rules"]["manual_dont_deduct"]

    # Test quick override dont_deduct
    res2 = service.quick_override_subscriber("01819322442", "dont_deduct")
    assert res2["status"] == "success"
    assert "8801819322442" in res2["rules"]["manual_dont_deduct"]
    assert "8801819322442" not in res2["rules"]["manual_force_working"]

    # Test quick override clear
    res3 = service.quick_override_subscriber("01819322442", "clear")
    assert res3["status"] == "success"
    assert "8801819322442" not in res3["rules"]["manual_force_working"]
    assert "8801819322442" not in res3["rules"]["manual_dont_deduct"]


def test_step2_deliverables_generation(tmp_path, monkeypatch):
    """Test Step 2: Processing settlement results into RIRSBILL posting and Decline SMS files."""
    db_dir = tmp_path / "database"
    reports_dir = tmp_path / "reports"
    sources_dir = tmp_path / "sources"
    db_dir.mkdir(parents=True)
    reports_dir.mkdir(parents=True)
    sources_dir.mkdir(parents=True)

    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", db_dir)
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", reports_dir)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", sources_dir)
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    service = IRUnbillService()

    # Create mock Database.xlsx
    df_db = pd.DataFrame([
        {
            "MSISDN": "8801833311222",
            "C. Holder Name": "ABHIJIT BARMAN / BILASH DAS",
            "BANK": "CITY",
            "Brand": "Robi",
        },
        {
            "MSISDN": "8801678665000",
            "C. Holder Name": "WAHIDUR SHARIF / MAHIDUR SHARIF",
            "BANK": "CITI",
            "Brand": "Airtel",
        },
    ])
    df_db.to_excel(db_dir / "Database.xlsx", index=False)

    # Mock settlement data (EasyPay table)
    settlement_text = (
        "CARD NO\tOPERATOR\tMID\tTID\tTXN DATE\tA. CODE\tTXN AMOUNT\tTXN STAT\tReason\tREMARK\n"
        "376948********3582\tROBI\t1\t1\t20261114\t560468\t73.55\tApproved\tSuccess\t8801833311222IRUB\n"
        "546616********9204\tAIRTEL\t1\t1\t20261114\t58584S\t20.81\tApproved\tSuccess\t8801678665000IRUB\n"
        "409400********2841\tROBI\t1\t1\t20261114\t\t20.29\tDeclined\tDo Not Honor\t8801919191370IRUB\n"
    )

    res = service.generate_step2_deliverables(
        date_str="20261114",
        batch_seq="01",
        pasted_text=settlement_text,
    )

    assert res["success"] is True
    assert res["approved_count"] == 2
    assert res["declined_count"] == 3  # 1 from settlement + 2 fixed recipients
    assert res["total_settled"] == 3

    # Check posting file
    post_file = reports_dir / "RIRSBILL _20261114_01.xlsx"
    assert post_file.is_file()
    df_post = pd.read_excel(post_file, sheet_name="RIRSBILL")
    assert len(df_post) == 2
    assert list(df_post.columns) == [
        "MSISDN",
        "Account Type",
        "Payment Method",
        "Payment Amount",
        "Remarks",
        "Reason Code",
        "Bank Name",
        "Bank Branch Name",
        "Card Holder Name",
        "Card Type",
        "Credit Card Number",
        "Check Number",
        "Check Date",
        "Account Holder Name",
    ]
    assert df_post.iloc[0]["Reason Code"] == "Auth_560468"
    assert df_post.iloc[0]["Bank Branch Name"] == "CITYCR"
    assert df_post.iloc[0]["Card Holder Name"] == "ABHIJIT BARMAN"
    assert df_post.iloc[0]["Check Number"] == 560468

    # Check decline SMS file
    decline_file = reports_dir / "Decline_SMS_20261114_01.csv"
    assert decline_file.is_file()
    df_dec = pd.read_csv(decline_file, encoding="utf-8-sig")
    assert len(df_dec) == 3  # 1 from settlement + 2 fixed recipients
    assert list(df_dec.columns) == ["MSISDN", "Message"]
    assert "রোমিং বিল কর্তনে অসফল হয়েছে" in df_dec.iloc[0]["Message"]
    assert "০১৮৪৪১৭০৩৫৫" in df_dec.iloc[0]["Message"]

    # Check Corp Mail and Ind Declined deliverables
    assert res["corp_declined_count"] == 0
    assert res["ind_declined_count"] == 1
    corp_file = reports_dir / "Corp Mail_14_11_26.xlsx"
    assert corp_file.is_file()
    ind_file = reports_dir / "Ind declined list_14_11_26.xlsx"
    assert ind_file.is_file()
    df_ind_test = pd.read_excel(ind_file, sheet_name="IND.")
    assert len(df_ind_test) == 1
    assert list(df_ind_test.columns) == [
        "MSISDN", "Card No", "Bank Name", "EQV BDT ", "Attempt to charge US$", "Transaction Status"
    ]


def test_phase2_manual_rules_filter_posting_and_route_declines(tmp_path, monkeypatch):
    db_dir = tmp_path / "database"
    reports_dir = tmp_path / "reports"
    sources_dir = tmp_path / "sources"
    db_dir.mkdir(parents=True)
    reports_dir.mkdir(parents=True)
    sources_dir.mkdir(parents=True)

    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", db_dir)
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", reports_dir)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", sources_dir)
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    pd.DataFrame([
        {"MSISDN": "8801833311222", "Master Account": "CORP-01", "Company Name": "Corporate Example", "BANK": "CITY"},
    ]).to_excel(db_dir / "Database.xlsx", index=False)

    service = IRUnbillService()
    service.set_rules({"phase2_rules": {
        "approved_status_terms": ["APPROV"],
        "declined_status_terms": ["DECLIN"],
        "post_approved": True,
        "posting_filter_enabled": True,
        "posting_filter_field": "remarks",
        "posting_filter_condition": "contains",
        "posting_filter_value": "IRUB",
        "corporate_route_field": "remarks",
        "corporate_route_condition": "contains",
        "corporate_route_value": "IRUB",
    }})

    service.generate_step2_deliverables(
        date_str="20261226",
        source_records=[
            {"TXN STAT": "Approved", "REMARK": "8801833311222IRUB", "CARD NO": "4111111111111111", "A. CODE": "101", "TXN AMOUNT": 25},
            {"TXN STAT": "Approved", "REMARK": "8801833311222", "CARD NO": "4111111111111111", "A. CODE": "102", "TXN AMOUNT": 25},
            {"TXN STAT": "Declined", "REMARK": "8801833311222IRUB", "CARD NO": "4111111111111111", "TXN AMOUNT": 25},
            {"TXN STAT": "Declined", "REMARK": "8801833311222", "CARD NO": "4111111111111111", "TXN AMOUNT": 25},
        ],
    )

    posting = pd.read_excel(reports_dir / "RIRSBILL _20261226_01.xlsx", sheet_name="RIRSBILL")
    corporate = pd.read_excel(reports_dir / "Corp Mail_26_12_26.xlsx", sheet_name="CORP")
    individual = pd.read_excel(reports_dir / "Ind declined list_26_12_26.xlsx", sheet_name="IND.")
    assert len(posting) == 1
    assert str(posting.iloc[0]["MSISDN"]) == "8801833311222"
    assert len(corporate) == 1
    assert len(individual) == 1


def test_step2_routes(tmp_path, monkeypatch):
    """Test Step 2 HTTP API endpoints."""
    reports_dir = tmp_path / "reports"
    db_dir = tmp_path / "database"
    sources_dir = tmp_path / "sources"
    reports_dir.mkdir(parents=True)
    db_dir.mkdir(parents=True)
    sources_dir.mkdir(parents=True)

    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", db_dir)
    monkeypatch.setattr("processes.ir_unbill.service.REPORTS_DIR", reports_dir)
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", sources_dir)
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")

    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    # Post Step 2 generate
    settlement_text = (
        "CARD NO\tOPERATOR\tMID\tTID\tTXN DATE\tA. CODE\tTXN AMOUNT\tTXN STAT\tReason\tREMARK\n"
        "376948********3582\tROBI\t1\t1\t20261114\t560468\t73.55\tApproved\tSuccess\t8801833311222IRUB\n"
        "409400********2841\tROBI\t1\t1\t20261114\t\t20.29\tDeclined\tDo Not Honor\t8801919191370IRUB\n"
    )
    resp = client.post("/ir-unbill/api/step2/generate", data={"pasted_text": settlement_text})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["data"]["approved_count"] == 1
    assert data["data"]["declined_count"] == 3  # 1 from settlement + 2 fixed recipients

    # Check status endpoint
    st_resp = client.get("/ir-unbill/api/step2/status")
    assert st_resp.status_code == 200
    st_data = st_resp.get_json()
    assert st_data["data"]["has_run"] is True

    # Check content endpoint
    cnt_resp = client.get("/ir-unbill/api/step2/content/posting")
    assert cnt_resp.status_code == 200
    cnt_data = cnt_resp.get_json()
    assert cnt_data["data"]["count"] == 1
    assert "8801833311222" in cnt_data["data"]["tsv_text"]

    dec_resp = client.get("/ir-unbill/api/step2/content/decline")
    assert dec_resp.status_code == 200
    dec_data = dec_resp.get_json()
    assert dec_data["data"]["count"] == 3
    assert "8801919191370" in dec_data["data"]["tsv_text"]

    # Test file upload via settlement_file
    import io
    csv_file = io.BytesIO(settlement_text.encode("utf-8"))
    upload_resp = client.post(
        "/ir-unbill/step2/generate",
        data={"settlement_file": (csv_file, "settlement_upload.csv"), "scope": "all"},
        content_type="multipart/form-data",
    )
    assert upload_resp.status_code == 200
    up_data = upload_resp.get_json()
    assert up_data["status"] == "success"
    assert up_data["data"]["approved_count"] == 1




