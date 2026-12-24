"""
Unit and Integration Tests for Payment Operations.

Tests:
- PaymentTransaction data model & fee deductions
- CollectionProcessor for MFS and Bank statement ingestion
- GatewaySettlementEngine two-way reconciliation and variance detection
- PaymentService storage and daily collections consolidation
- Web routes for Payment Operations Hub, Collections, and Gateway Settlement
"""

import io
import json
from pathlib import Path
import pytest
import pandas as pd
import openpyxl
from web.app import create_app
from processes.payment.models import PaymentTransaction, ChannelCollectionSummary
from processes.payment.collection_processor import CollectionProcessor, normalize_amount, normalize_msisdn
from processes.payment.gateway_settlement import GatewaySettlementEngine
from processes.payment.service import PaymentService, PAYMENT_SOURCE_SLOTS


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Provide isolated test client with mocked payment storage directory."""
    monkeypatch.setattr("processes.payment.service.PAYMENT_DIR", tmp_path / "payment")
    monkeypatch.setattr("processes.payment.service.PAYMENT_SOURCES_DIR", tmp_path / "payment" / "sources")
    monkeypatch.setattr("processes.payment.service.PAYMENT_REPORTS_DIR", tmp_path / "payment" / "reports")
    monkeypatch.setattr("processes.payment.service.PAYMENT_MANIFEST_FILE", tmp_path / "payment" / "manifest.json")

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_payment_transaction_model():
    """Verify PaymentTransaction computes net amount and field defaults."""
    txn = PaymentTransaction(
        transaction_id="TXN-001",
        channel="bKash",
        channel_type="MFS",
        amount=1500.0,
        fee=22.5,
        msisdn="8801844221919",
    )
    assert txn.net_amount == 1477.5
    assert txn.currency == "BDT"
    assert txn.status == "Success"


def test_collection_processor_normalization():
    """Test amount and phone number normalization utilities."""
    assert normalize_amount("1,500.50 BDT") == 1500.5
    assert normalize_amount("Tk 500") == 500.0
    assert normalize_amount(None) == 0.0

    assert normalize_msisdn("01844221919") == "8801844221919"
    assert normalize_msisdn("8801844221919") == "8801844221919"
    assert normalize_msisdn("1844221919") == "8801844221919"


def test_collection_processor_dataframe():
    """Test parsing a raw channel statement DataFrame."""
    processor = CollectionProcessor()
    df = pd.DataFrame([
        {"TrxID": "BK-101", "Amount": "1,200", "Mobile": "01811223344", "Fee": "18.0", "Status": "Success"},
        {"TrxID": "BK-102", "Amount": "3,500", "Mobile": "01855667788", "Fee": "52.5", "Status": "Success"},
    ])
    txns = processor.process_dataframe(df, "bKash", "MFS")
    assert len(txns) == 2
    assert txns[0].transaction_id == "BK-101"
    assert txns[0].amount == 1200.0
    assert txns[0].fee == 18.0
    assert txns[0].msisdn == "8801811223344"

    summary = processor.aggregate_channel_summary(txns, "bKash", "MFS")
    assert summary.transaction_count == 2
    assert summary.gross_amount == 4700.0
    assert summary.total_fee == 70.5
    assert summary.net_amount == 4629.5
    assert summary.success_count == 2


def test_gateway_settlement_reconciliation():
    """Test two-way reconciliation logic."""
    engine = GatewaySettlementEngine()
    internal = [
        PaymentTransaction("TXN-1", "SSLCommerz", "Gateway", 1000.0),
        PaymentTransaction("TXN-2", "SSLCommerz", "Gateway", 2500.0),
        PaymentTransaction("TXN-3", "SSLCommerz", "Gateway", 500.0),  # Missing in gateway
    ]
    gateway = [
        PaymentTransaction("TXN-1", "SSLCommerz", "Gateway", 1000.0, fee=25.0),
        PaymentTransaction("TXN-2", "SSLCommerz", "Gateway", 2400.0, fee=60.0),  # Amount mismatch
        PaymentTransaction("TXN-4", "SSLCommerz", "Gateway", 800.0),   # Missing in internal
    ]

    matched, discrepancies, stats = engine.reconcile(internal, gateway)
    assert len(matched) == 1
    assert matched[0]["transaction_id"] == "TXN-1"
    assert len(discrepancies) == 3

    types = {d.discrepancy_type for d in discrepancies}
    assert "Amount Mismatch" in types
    assert "Missing in Gateway" in types
    assert "Missing in Internal" in types
    assert stats["matched_count"] == 1


def test_payment_service_lifecycle(tmp_path):
    """Test uploading, deleting and calculating summaries in PaymentService."""
    service = PaymentService(root_dir=tmp_path / "payment")
    slots = service.get_source_slots()
    assert len(slots) == len(PAYMENT_SOURCE_SLOTS)

    # Upload dummy CSV
    csv_content = b"TrxID,Amount,Mobile,Fee\nBK-001,1500,01844221919,22.5\n"
    file_obj = io.BytesIO(csv_content)
    file_obj.filename = "bkash_daily.csv"

    meta = service.upload_source_file("mfs_bkash", file_obj)
    assert meta["row_count"] == 1

    summary = service.get_daily_collections_summary()
    assert summary["total_transactions"] == 1
    assert summary["total_gross_collections"] == 1500.0
    assert summary["mfs_collections"] == 1500.0

    # Delete source file
    deleted = service.delete_source_file("mfs_bkash")
    assert deleted is True


def test_payment_web_routes_and_isolation(client):
    """Test web routes for Payment Hub and verify strict isolation from IR."""
    # 1. Payment Update (Dashboard)
    resp = client.get("/payment/dashboard")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Payment Update" in html
    assert "Master Payment Database File" not in html
    assert "Operation Remarks Formula Builder" not in html

    # Strict isolation checks
    assert "IR Team Workspace" not in html
    assert "CDR Workspace" not in html
    assert "Payment Rules Studio" in html

    # 2. Dedicated Database & Formats section
    resp_db = client.get("/payment/database")
    assert resp_db.status_code == 200
    assert "Master Payment Database File" in resp_db.get_data(as_text=True)

    # 3. Dedicated Payment Rules Studio section
    resp_rules = client.get("/payment/rules")
    assert resp_rules.status_code == 200
    assert "Column Sources" in resp_rules.get_data(as_text=True)
    assert 'id="opRuleTabs"' in resp_rules.get_data(as_text=True)

    # Legacy tab query params redirect to dedicated sections
    assert client.get("/payment/dashboard?tab=db-formats").status_code == 302
    assert client.get("/payment/dashboard?tab=rules").status_code == 302

    # 4. Collections
    resp_col = client.get("/payment/collections")
    assert resp_col.status_code == 200
    assert "Daily Collections" in resp_col.get_data(as_text=True)

    # 5. Gateway Settlement
    resp_gw = client.get("/payment/gateway-settlement")
    assert resp_gw.status_code == 200
    assert "Payment Gateway Settlement" in resp_gw.get_data(as_text=True)

    # 6. JSON API Summary
    resp_api = client.get("/payment/api/summary")
    assert resp_api.status_code == 200
    assert resp_api.get_json()["team"] == "payment"


def test_payment_database_search_and_breakdown_variance(tmp_path, monkeypatch):
    """Test searching master payment database by CHQ Amount and calculating breakdown variance."""
    monkeypatch.setattr("processes.payment.payment_database.PAYMENT_DB_DIR", tmp_path / "payment" / "database")
    monkeypatch.setattr("processes.payment.payment_database.PAYMENT_TEMPLATES_DIR", tmp_path / "payment" / "templates")
    monkeypatch.setattr("processes.payment.payment_database.PAYMENT_PROCESSED_DIR", tmp_path / "payment" / "processed")
    monkeypatch.setattr("processes.payment.payment_database.PaymentDatabaseManager.DB_FILE_PATH", tmp_path / "payment" / "database" / "Payment_Database.xlsx")
    monkeypatch.setattr("processes.payment.payment_database.PaymentDatabaseManager.DB_META_FILE", tmp_path / "payment" / "database" / "db_metadata.json")

    service = PaymentService(root_dir=tmp_path / "payment")

    # 1. Create and upload dummy Master Database
    db_df = pd.DataFrame([
        {"Company Name": "ABC Group", "Payment Type": "CHQ", "CHQ Amount": 50000.0, "Bank": "Eastern Bank", "CHQ No": "CHQ-99881"},
        {"Company Name": "XYZ Corp", "Payment Type": "Cash", "CHQ Amount": 12000.0, "Bank": "City Bank", "CHQ No": "N/A"},
        {"Company Name": "Delta Ltd", "Payment Type": "FTR", "CHQ Amount": 75000.0, "Bank": "BRAC Bank", "CHQ No": "FTR-44332"},
    ])
    buf = io.BytesIO()
    db_df.to_excel(buf, index=False)
    buf.seek(0)
    buf.filename = "Master_Database.xlsx"

    meta = service.save_payment_database(buf)
    assert meta["total_records"] == 3
    assert meta["total_chq_amount"] == 137000.0
    assert meta["chq_amount_col"] == "CHQ Amount"

    # 2. Search by numeric CHQ Amount
    res_amt = service.search_payment_database("50000")
    assert len(res_amt) == 1
    assert res_amt[0]["company_name"] == "ABC Group"
    assert res_amt[0]["payment_type"] == "CHQ"
    assert res_amt[0]["chq_no"] == "CHQ-99881"

    # Search by Company Name
    res_comp = service.search_payment_database("XYZ")
    assert len(res_comp) == 1
    assert res_comp[0]["company_name"] == "XYZ Corp"

    # 3. Test Breakdown file parsing & variance calculation
    breakdown_df = pd.DataFrame([
        {"Mobile": "01844221919", "Amount": "25,000", "Account No": "ACC-101"},
        {"Mobile": "01844221920", "Amount": "25,000", "Account No": "ACC-102"},
    ])
    b_buf = io.BytesIO()
    breakdown_df.to_excel(b_buf, index=False)
    b_buf.seek(0)
    b_buf.filename = "ABC_breakdown.xlsx"

    rows = service.parse_breakdown_file(b_buf)
    assert len(rows) == 2
    assert rows[0]["msisdn"] == "8801844221919"
    assert rows[0]["amount"] == 25000.0

    # Variance against target 50000.0
    v_info = service.calculate_variance(rows, target_amount=50000.0)
    assert v_info["is_balanced"] is True
    assert v_info["breakdown_total"] == 50000.0
    assert v_info["variance"] == 0.0

    # Variance when target is mismatched (e.g. 60000)
    v_unbalanced = service.calculate_variance(rows, target_amount=60000.0)
    assert v_unbalanced["is_balanced"] is False
    assert v_unbalanced["variance"] == -10000.0


def test_payment_breakdown_generation_and_history(tmp_path, monkeypatch):
    """Test generating template-mapped output workbook and logging history."""
    monkeypatch.setattr("processes.payment.payment_database.PAYMENT_DIR", tmp_path / "payment")
    monkeypatch.setattr("processes.payment.payment_database.PAYMENT_TEMPLATES_DIR", tmp_path / "payment" / "templates")
    monkeypatch.setattr("processes.payment.payment_database.PAYMENT_PROCESSED_DIR", tmp_path / "payment" / "processed")
    monkeypatch.setattr("processes.payment.breakdown_processor.PAYMENT_PROCESSED_DIR", tmp_path / "payment" / "processed")
    monkeypatch.setattr("processes.payment.breakdown_processor.PAYMENT_TEMPLATES_DIR", tmp_path / "payment" / "templates")
    monkeypatch.setattr("processes.payment.breakdown_processor.PAYMENT_HISTORY_FILE", tmp_path / "payment" / "history.json")

    service = PaymentService(root_dir=tmp_path / "payment")

    # Target payment
    payment_info = {
        "company_name": "ABC Pharmaceuticals",
        "payment_type": "CHQ",
        "amount": 30000.0,
        "chq_no": "CHQ-12345",
        "bank": "Standard Chartered",
    }
    breakdown_rows = [
        {"sl": 1, "msisdn": "01811000001", "account_no": "A-1", "amount": 10000.0, "remarks": "Div 1"},
        {"sl": 2, "msisdn": "01811000002", "account_no": "A-2", "amount": 20000.0, "remarks": "Div 2"},
    ]

    out = service.generate_payment_output(payment_info, breakdown_rows, posting_date="2026-11-21")
    assert out["record_count"] == 2
    assert out["total_amount"] == 30000.0
    processed_file = tmp_path / "payment" / "processed" / out["filename"]
    assert processed_file.exists()

    # Verify no Total summary row in generated workbook
    import openpyxl
    wb = openpyxl.load_workbook(str(processed_file))
    ws = wb.active
    wb_rows = list(ws.iter_rows(values_only=True))
    assert len(wb_rows) == 3  # 1 header + 2 data rows, strictly NO Total row
    assert wb_rows[-1][0] != "Total"

    # Check history persistence
    hist = service.get_recent_history()
    assert len(hist) >= 1
    assert hist[0]["company_name"] == "ABC Pharmaceuticals"
    assert hist[0]["batch_id"] == out["batch_id"]


def test_payment_web_database_and_breakdown_routes(client, tmp_path, monkeypatch):
    """Integration test for Payment web endpoints."""
    # 1. Search database
    resp = client.get("/payment/database/search?q=")
    assert resp.status_code == 200
    assert resp.get_json()["success"] is True

    # 2. Parse pasted breakdown text
    pasted_text = "01844221919\t15000\n01844221920\t25000"
    resp_parse = client.post(
        "/payment/breakdown/parse",
        json={"text": pasted_text, "target_amount": 40000.0},
    )
    assert resp_parse.status_code == 200
    p_data = resp_parse.get_json()
    assert p_data["success"] is True
    assert p_data["count"] == 2
    assert p_data["variance"]["is_balanced"] is True

    # 3. Seed a real Master Database voucher and generate from its selected row.
    database_csv = b"Company Name,Payment Type,Amount,CHQ No\nWeb Test Corp,Card,40000,N/A\n"
    db_upload = client.post(
        "/payment/database/upload",
        data={"file": (io.BytesIO(database_csv), "payment-database.csv")},
        content_type="multipart/form-data",
        headers={"Accept": "application/json"},
    )
    assert db_upload.status_code == 200
    resp_gen = client.post(
        "/payment/breakdown/generate",
        json={
            "payment_info": {"record_id": 0, "company_name": "Web Test Corp", "payment_type": "Card", "amount": 40000.0, "chq_no": "N/A"},
            "breakdown_rows": p_data["rows"],
            "posting_date": "2026-11-21",
        },
    )
    assert resp_gen.status_code == 200, resp_gen.get_json()
    g_data = resp_gen.get_json()
    assert g_data["success"] is True
    assert g_data["voucher_verified"] is True
    assert "filename" in g_data

    tampered_payload = {
        "payment_info": {"record_id": 0, "company_name": "Forged Company", "payment_type": "Card", "amount": 40000.0, "chq_no": "N/A"},
        "breakdown_rows": p_data["rows"],
    }
    rejected = client.post("/payment/breakdown/generate", json=tampered_payload)
    assert rejected.status_code == 409
    assert rejected.get_json()["voucher_verified"] is False

    # 4. Download processed file
    resp_dl = client.get(f"/payment/download/{g_data['filename']}")
    assert resp_dl.status_code == 200


def test_payment_generation_blocks_unbalanced_breakdown_on_server(client, payment_storage):
    response = client.post(
        "/payment/breakdown/generate",
        json={
            "payment_info": {"company_name": "Variance Test", "payment_type": "CHQ", "amount": 100.00},
            "breakdown_rows": [
                {"msisdn": "8801811223344", "amount": 60.00},
                {"msisdn": "8801811223355", "amount": 39.99},
            ],
        },
    )

    assert response.status_code == 409
    payload = response.get_json()
    assert payload["success"] is False
    assert payload["variance"]["breakdown_total"] == 99.99
    assert payload["variance"]["target_amount"] == 100.0
    assert "Export blocked" in payload["error"]


def test_payment_generation_rejects_non_finite_amounts(client, payment_storage):
    response = client.post(
        "/payment/breakdown/generate",
        json={
            "payment_info": {"company_name": "Invalid Amount", "payment_type": "CHQ", "amount": 100.00},
            "breakdown_rows": [{"msisdn": "8801811223344", "amount": "NaN"}],
        },
    )

    assert response.status_code == 400
    assert "valid finite numbers" in response.get_json()["error"]


def test_excel_remarks_formula_and_multi_sheet_database(client, tmp_path, monkeypatch):
    """Test Excel-style formula evaluation and multi-sheet database handling."""
    from processes.payment.breakdown_processor import evaluate_excel_formula, BreakdownProcessor
    from processes.payment.payment_database import PaymentDatabaseManager
    from processes.payment.service import PaymentService

    monkeypatch.setattr("processes.payment.breakdown_processor.PAYMENT_RULES_FILE", tmp_path / "payment_rules.json")

    # 1. Test formula evaluation
    ctx = {
        "WIC": "KCP",
        "AMOUNT": "16561",
        "CHQ_NO": "9240401",
        "AUTH_CODE": "002092",
        "COMPANY": "Little Feat Pvt Ltd",
    }
    assert evaluate_excel_formula('={WIC} & "_BDT" & {AMOUNT}', ctx) == "KCP_BDT16561"
    assert evaluate_excel_formula('="CHQ" & {CHQ_NO} & "_BDT" & {AMOUNT}', ctx) == "CHQ9240401_BDT16561"
    assert evaluate_excel_formula('={WIC} & "_AUTH" & {AUTH_CODE} & "_BDT" & {AMOUNT}', ctx) == "KCP_AUTH002092_BDT16561"
    assert evaluate_excel_formula('{WIC}_BDT{AMOUNT}', ctx) == "KCP_BDT16561"

    # 2. Test Payment Rules API with operation_rules
    resp_rules = client.get("/payment/api/rules")
    assert resp_rules.status_code == 200
    rules_data = resp_rules.get_json()["rules"]
    assert "operation_rules" in rules_data
    assert "FTR" in rules_data["operation_rules"]
    assert "CHQ" in rules_data["operation_rules"]

    # 3. Test saving customized operation formula
    rules_data["operation_rules"]["FTR"]["remarks_formula"] = '="CUSTOM_" & {WIC} & "_" & {AMOUNT}'
    resp_save = client.post("/payment/api/rules/save", json={"rules": rules_data})
    assert resp_save.status_code == 200
    assert resp_save.get_json()["success"] is True

    # 4. Generate batch with FTR and verify custom formula was evaluated
    service = PaymentService()
    payment_info = {
        "company_name": "Test FTR Corp",
        "payment_type": "FTR",
        "chq_no": "FTR",
        "amount": 5000.0,
        "source_wic": "DHAKA",
    }
    breakdown_rows = [{"msisdn": "8801811223344", "amount": 5000.0, "remarks": ""}]
    out = service.generate_payment_output(payment_info, breakdown_rows)

    processed_file = service.get_processed_file_path(out["filename"])
    assert processed_file.exists()

    import openpyxl
    wb = openpyxl.load_workbook(str(processed_file))
    ws = wb.active
    headers = list(next(ws.iter_rows(max_row=1, values_only=True)))
    rem_idx = headers.index("Remarks")
    data_row = list(next(ws.iter_rows(min_row=2, max_row=2, values_only=True)))
    assert data_row[rem_idx] == "CUSTOM_DHAKA_5000"

    # Reset rules back
    client.post("/payment/api/rules/reset")


def test_excel_formula_engine_vlookup_concat_math():
    """Verify Excel-like formula evaluation: Col A+B, string+Col A, VLOOKUP A:B, IF, CONCAT."""
    from processes.payment.breakdown_processor import evaluate_excel_formula

    ctx = {
        "WIC": "KCP",
        "COMPANY": "Apex Ltd",
        "AMOUNT": "16561",
        "CHQ_NO": "9240401",
        "BANK": "EBL",
    }
    vlookup = {"EBL": "Eastern Bank PLC", "DBBL": "Dutch-Bangla Bank"}

    assert evaluate_excel_formula('=A & "_" & B', ctx, vlookup) == "KCP_Apex Ltd"
    assert evaluate_excel_formula('="CHQ-" + A', ctx, vlookup) == "CHQ-KCP"
    assert evaluate_excel_formula("=C + 50", ctx, vlookup) == "16611"
    assert evaluate_excel_formula("=VLOOKUP(E, A:B, 2, FALSE)", ctx, vlookup) == "Eastern Bank PLC"
    assert evaluate_excel_formula('=IFERROR(VLOOKUP("XYZ", A:B, 2, FALSE), "DEFAULT")', ctx, vlookup) == "DEFAULT"
    assert evaluate_excel_formula('=IF(C > 10000, "VIP", "STD")', ctx, vlookup) == "VIP"
    assert evaluate_excel_formula('=CONCAT(A, "_", UPPER(E))', ctx, vlookup) == "KCP_EBL"


def test_payment_rules_studio_custom_operations_and_evaluate_api(client, tmp_path, monkeypatch):
    """Verify adding/deleting custom operation types and live formula evaluate API."""
    from processes.payment import breakdown_processor
    monkeypatch.setattr(breakdown_processor, "PAYMENT_RULES_FILE", tmp_path / "payment_rules.json")

    # Add custom operation BEFTN
    res_add = client.post("/payment/api/operations/add", json={"operation_type": "BEFTN", "copy_from": "FTR"})
    assert res_add.status_code == 200
    data_add = res_add.get_json()
    assert data_add["success"] is True
    assert "BEFTN" in data_add["operation_types"]

    # Render Rules Studio and verify BEFTN appears
    res_page = client.get("/payment/rules")
    assert res_page.status_code == 200
    assert "BEFTN" in res_page.get_data(as_text=True)

    # Live formula evaluation API
    res_eval = client.post(
        "/payment/api/rules/evaluate",
        json={
            "formula": '=VLOOKUP(E, A:B, 2, FALSE) & "_" & C',
            "context": {"BANK": "EBL", "AMOUNT": "5000"},
            "vlookup_table": {"EBL": "Eastern Bank"},
        },
    )
    assert res_eval.status_code == 200
    assert res_eval.get_json()["result"] == "Eastern Bank_5000"

    # Built-in operation cannot be deleted
    res_del_builtin = client.post("/payment/api/operations/delete", json={"operation_type": "FTR"})
    assert res_del_builtin.status_code == 400

    # Custom operation can be deleted
    res_del = client.post("/payment/api/operations/delete", json={"operation_type": "BEFTN"})
    assert res_del.status_code == 200
    assert "BEFTN" not in res_del.get_json()["operation_types"]


def test_payment_ir_style_conditional_rules_lifecycle(client, tmp_path, monkeypatch):
    """Verify IR-style conditional payment rules: create, test, toggle, resolve, delete."""
    from processes.payment import breakdown_processor
    monkeypatch.setattr(breakdown_processor, "PAYMENT_RULES_FILE", tmp_path / "payment_rules.json")

    rule_payload = {
        "title": "High Value EBL FTR",
        "description": "VIP remarks when EBL and Amount > 10000",
        "operation_type": "FTR",
        "is_active": True,
        "filters_logic": "AND",
        "filters": [
            {"column": "BANK", "operator": "equals", "value": "EBL"},
            {"column": "AMOUNT", "operator": "greater_than", "value": "10000"},
        ],
        "actions": {
            "remarks_formula": '="VIP_" + A + "_" + C',
            "reason_code_formula": "VIP{AMOUNT}",
        },
    }
    res_save = client.post("/payment/api/conditional-rules/save", json=rule_payload)
    assert res_save.status_code == 200
    saved_rule = res_save.get_json()["rule"]
    rule_id = saved_rule["id"]

    # Test match against sample row
    res_test = client.post(
        "/payment/api/conditional-rules/test",
        json={"rule": saved_rule, "context": {"WIC": "KCP", "BANK": "EBL", "AMOUNT": "15000"}, "operation_type": "FTR"},
    )
    assert res_test.status_code == 200
    assert res_test.get_json()["matched"] is True
    assert res_test.get_json()["outputs"]["remarks"] == "VIP_KCP_15000"

    # Toggle off -> should no longer match
    res_toggle = client.post(f"/payment/api/conditional-rules/{rule_id}/toggle", json={"is_active": False})
    assert res_toggle.status_code == 200
    assert res_toggle.get_json()["rule"]["is_active"] is False

    # Delete rule
    res_del = client.post(f"/payment/api/conditional-rules/{rule_id}/delete")
    assert res_del.status_code == 200
    assert all(r["id"] != rule_id for r in res_del.get_json()["conditional_rules"])


def test_template_column_field_map_in_excel_output(client, tmp_path, monkeypatch):
    """Verify configurable column_field_map populates template columns from DB/Fixed/Custom Excel formulas."""
    from processes.payment import breakdown_processor, payment_database
    from processes.payment.service import PaymentService

    monkeypatch.setattr(breakdown_processor, "PAYMENT_RULES_FILE", tmp_path / "payment_rules.json")
    monkeypatch.setattr(payment_database, "PAYMENT_TEMPLATES_DIR", tmp_path / "templates")
    monkeypatch.setattr(payment_database, "PAYMENT_PROCESSED_DIR", tmp_path / "processed")
    monkeypatch.setattr(breakdown_processor, "PAYMENT_PROCESSED_DIR", tmp_path / "processed")
    (tmp_path / "templates").mkdir(parents=True, exist_ok=True)
    (tmp_path / "processed").mkdir(parents=True, exist_ok=True)

    service = PaymentService()
    rules = service.get_payment_rules()
    rules["operation_rules"]["CASH"]["column_field_map"] = {
        "Bank Name": "DB:DEPOSITED_BANK",
        "Bank Branch Name": "FIXED:CASH",
        "Account Holder Name": "DB:WIC",
        "Card Holder Name": 'CUSTOM:="HOLDER_" + A',
        "Credit Card Number": "BLANK",
    }
    service.save_payment_rules(rules)

    payment_info = {
        "operation_type": "Cash",
        "company_name": "Apex Telecom Ltd",
        "issue_bank": "EBL",
        "deposit_bank": "DBBL",
        "chq_no": "CASH",
        "amount": 2500.0,
        "source_wic": "KCP",
    }
    out = service.generate_payment_output(payment_info, [{"msisdn": "8801811223344", "amount": 2500.0}])
    processed_file = service.get_processed_file_path(out["filename"])

    import openpyxl
    wb = openpyxl.load_workbook(str(processed_file))
    ws = wb.active
    headers = list(next(ws.iter_rows(max_row=1, values_only=True)))
    row = list(next(ws.iter_rows(min_row=2, max_row=2, values_only=True)))

    assert row[headers.index("Bank Name")] == "DBBL"
    assert row[headers.index("Bank Branch Name")] == "CASH"
    assert row[headers.index("Account Holder Name")] == "KCP"
    assert row[headers.index("Card Holder Name")] == "HOLDER_KCP"


def test_template_mapping_endpoint_returns_dynamic_columns_and_database_fields(client):
    response = client.get("/payment/api/template-mapping/FTR")
    assert response.status_code == 200
    data = response.get_json()
    assert data["success"] is True
    assert "MSISDN" in data["template_columns"]
    assert "Payment Amount" in data["template_columns"]
    assert any(field["value"] == "DB:ISSUE_BANK" for field in data["database_fields"])
    assert any(field["value"] == "BREAKDOWN:AMOUNT" for field in data["breakdown_fields"])


def test_breakdown_parse_accepts_explicit_column_mapping(client):
    response = client.post(
        "/payment/breakdown/parse",
        json={
            "text": "Subscriber No\tAllocated Amount\tA.C No\n8801811223344\t2500\t91636521494913",
            "target_amount": 2500,
            "column_mapping": {
                "msisdn": "Subscriber No",
                "amount": "Allocated Amount",
                "account": "A.C No",
                "remarks": "",
            },
        },
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["success"] is True
    assert data["count"] == 1
    assert data["rows"][0]["msisdn"] == "8801811223344"
    assert data["rows"][0]["amount"] == 2500.0


@pytest.fixture
def payment_storage(tmp_path, monkeypatch):
    """Isolate payment rules, templates, processed workbooks, and history in tmp_path."""
    from processes.payment import breakdown_processor, payment_database
    from processes.payment.payment_database import PaymentDatabaseManager

    payment_dir = tmp_path / "payment"
    templates_dir = payment_dir / "templates"
    processed_dir = payment_dir / "processed"
    db_dir = payment_dir / "database"
    for directory in (templates_dir, processed_dir, db_dir):
        directory.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(payment_database, "PAYMENT_DIR", payment_dir)
    monkeypatch.setattr(payment_database, "PAYMENT_DB_DIR", db_dir)
    monkeypatch.setattr(payment_database, "PAYMENT_TEMPLATES_DIR", templates_dir)
    monkeypatch.setattr(payment_database, "PAYMENT_PROCESSED_DIR", processed_dir)
    monkeypatch.setattr(PaymentDatabaseManager, "DB_FILE_PATH", db_dir / "Payment_Database.xlsx")
    monkeypatch.setattr(PaymentDatabaseManager, "DB_META_FILE", db_dir / "db_metadata.json")
    monkeypatch.setattr(PaymentDatabaseManager, "TEMPLATES_META_FILE", templates_dir / "templates_meta.json")

    monkeypatch.setattr(breakdown_processor, "PAYMENT_TEMPLATES_DIR", templates_dir)
    monkeypatch.setattr(breakdown_processor, "PAYMENT_PROCESSED_DIR", processed_dir)
    monkeypatch.setattr(breakdown_processor, "PAYMENT_RULES_FILE", payment_dir / "payment_rules.json")
    monkeypatch.setattr(breakdown_processor, "PAYMENT_HISTORY_FILE", payment_dir / "history.json")
    return payment_dir


def _generate_and_read_workbook(client, payment_info, breakdown_rows, **extra_payload):
    """POST /payment/breakdown/generate, download the output, and return headers/rows/summary/ws."""
    import openpyxl

    voucher_row = {
        "Company Name": payment_info.get("company_name", "Test Company"),
        "Payment Type": payment_info.get("payment_type", "CHQ"),
        "Amount": payment_info.get("amount", 0),
        "CHQ No": payment_info.get("chq_no", ""),
    }
    database_csv = pd.DataFrame([voucher_row]).to_csv(index=False).encode("utf-8")
    upload = client.post(
        "/payment/database/upload",
        data={"file": (io.BytesIO(database_csv), "payment-database.csv")},
        content_type="multipart/form-data",
        headers={"Accept": "application/json"},
    )
    assert upload.status_code == 200, upload.get_json()
    verified_payment_info = {**payment_info, "record_id": 0}

    payload = {
        "payment_info": verified_payment_info,
        "breakdown_rows": breakdown_rows,
        "posting_date": "2026-12-17",
        **extra_payload,
    }
    resp = client.post("/payment/breakdown/generate", json=payload)
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["success"] is True, data

    download = client.get(data["download_url"])
    assert download.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(download.data))
    ws = wb.active
    headers = list(next(ws.iter_rows(max_row=1, values_only=True)))
    first_row = list(next(ws.iter_rows(min_row=2, max_row=2, values_only=True)))
    return headers, first_row, data["summary"], ws


def test_payment_rules_studio_persisted_column_field_map_applied_across_operations(client, payment_storage):
    """Persist DB/Fixed/Custom/Blank column mappings via the Rules API and verify generated workbooks."""
    import json
    from datetime import datetime

    rules_resp = client.get("/payment/api/rules")
    assert rules_resp.status_code == 200
    rules = rules_resp.get_json()["rules"]

    rules["operation_rules"]["FTR"]["column_field_map"] = {
        "Remarks": 'CUSTOM:=CONCAT({COMPANY}, "_", {CHQ_NO})',
        "Reason Code": "FIXED:FTR-REASON",
        "Bank Name": "db:bank",
        "Bank Branch Name": "DB:DEPOSITED_BANK",
        "Card Holder Name": "BLANK",
        "Credit Card Number": "FIXED:=1+1",
        "Account Holder Name": "DB:WIC",
        "Check Number": "DB:CHQ_NO",
        "Check Date": "DB:DATE",
    }
    rules["operation_rules"]["CHQ"]["column_field_map"] = {
        "Remarks": "DB:COMPANY",
        "reason code": "fixed:CHQ-REASON",
        "Account Holder Name": "DB:WIC",
        "Bank Name": "DB:DEPOSITED_BANK",
    }
    rules["operation_rules"]["CASH"]["column_field_map"] = {
        "Remarks": "FIXED:CASH FIXED REMARK",
        "Reason Code": 'CUSTOM:=CONCAT({WIC}, "-", {AMOUNT})',
        "Bank Name": "DB:DEPOSITED_BANK",
    }
    rules["operation_rules"]["CARD"]["column_field_map"] = {
        "Card Type": "FIXED:VISA",
        "Check Number": "DB:AUTH_CODE",
        "Remarks": 'CUSTOM:=CONCAT("CARD_", {COMPANY})',
    }

    save_resp = client.post("/payment/api/rules/save", json={"rules": rules})
    assert save_resp.status_code == 200
    assert save_resp.get_json()["success"] is True

    # Verify normalized persisted JSON and reload through the API.
    persisted = json.loads((payment_storage / "payment_rules.json").read_text(encoding="utf-8"))
    ftr_map = persisted["operation_rules"]["FTR"]["column_field_map"]
    assert ftr_map["Bank Name"] == "DB:BANK"
    assert ftr_map["Reason Code"] == "FIXED:FTR-REASON"
    assert ftr_map["Credit Card Number"] == "FIXED:=1+1"
    assert ftr_map["Remarks"].startswith("CUSTOM:")
    assert persisted["operation_rules"]["CHQ"]["column_field_map"]["reason code"] == "FIXED:CHQ-REASON"

    reloaded = client.get("/payment/api/rules").get_json()["rules"]
    assert reloaded["operation_rules"]["FTR"]["column_field_map"] == ftr_map
    assert reloaded["operation_rules"]["CARD"]["column_field_map"]["Card Type"] == "FIXED:VISA"

    # Rules Studio mapping endpoint exposes persisted mapping and DB fields.
    mapping_data = client.get("/payment/api/template-mapping/FTR").get_json()
    assert mapping_data["success"] is True
    assert mapping_data["column_field_map"]["Bank Branch Name"] == "DB:DEPOSITED_BANK"
    db_field_values = {field["value"] for field in mapping_data["database_fields"]}
    assert {"DB:BANK", "DB:ISSUE_BANK", "DB:DEPOSITED_BANK", "DB:MSISDN", "DB:DATE"}.issubset(db_field_values)

    breakdown_row = [{"msisdn": "8801811223344", "amount": 5000.0, "account_no": "ACC-9", "remarks": "row"}]
    today_ymd = datetime.now().strftime("%Y%m%d")

    # FTR: DB fields, fixed literal, blank, custom formula, and formula-injection sanitization.
    headers, row, summary, ws = _generate_and_read_workbook(
        client,
        {
            "company_name": "Apex Ltd",
            "payment_type": "FTR",
            "chq_no": "FTR",
            "amount": 5000.0,
            "source_wic": "KCP",
            "bank": "Eastern Bank",
            "deposit_bank": "DBBL",
        },
        breakdown_row,
    )
    values = dict(zip(headers, row))
    assert values["Remarks"] == "Apex Ltd_FTR"
    assert values["Reason Code"] == "FTR-REASON"
    assert values["Bank Name"] == "Eastern Bank"
    assert values["Bank Branch Name"] == "DBBL"
    assert values["Card Holder Name"] in ("", None)
    assert values["Account Holder Name"] == "KCP"
    assert values["Check Number"] == "FTR"
    assert values["Check Date"] == today_ymd
    credit_cell = ws.cell(row=2, column=headers.index("Credit Card Number") + 1)
    assert credit_cell.value == "'=1+1"
    assert credit_cell.data_type == "s"
    assert summary["operation_type"] == "FTR"

    # CHQ: persisted lowercase map key resolves case-insensitively; fixed spec prefix normalized.
    headers, row, summary, _ = _generate_and_read_workbook(
        client,
        {
            "company_name": "Beta Corp",
            "payment_type": "CHQ",
            "chq_no": "CHQ-7788",
            "amount": 2500.0,
            "source_wic": "DHK",
            "bank": "City Bank",
            "deposit_bank": "BRAC Bank",
        },
        [{**breakdown_row[0], "amount": 2500.0}],
    )
    values = dict(zip(headers, row))
    assert values["Remarks"] == "Beta Corp"
    assert values["Reason Code"] == "CHQ-REASON"
    assert values["Account Holder Name"] == "DHK"
    assert values["Bank Name"] == "BRAC Bank"
    assert summary["operation_type"] == "CHQ"

    # Cash: fixed remark, custom formula using WIC/AMOUNT placeholders, deposited bank mapping.
    headers, row, summary, _ = _generate_and_read_workbook(
        client,
        {
            "company_name": "Gamma Ltd",
            "payment_type": "Cash",
            "chq_no": "CASH",
            "amount": 1000.0,
            "source_wic": "CTG",
            "bank": "EBL",
            "deposit_bank": "City Bank",
        },
        [{**breakdown_row[0], "amount": 1000.0}],
    )
    values = dict(zip(headers, row))
    assert values["Remarks"] == "CASH FIXED REMARK"
    assert values["Reason Code"] == "CTG-1000"
    assert values["Bank Name"] == "City Bank"
    assert summary["operation_type"] == "Cash"

    # Card: fixed card type, AUTH_CODE check number, custom formula.
    headers, row, summary, _ = _generate_and_read_workbook(
        client,
        {
            "company_name": "Delta Ltd",
            "payment_type": "Card",
            "chq_no": "AUTH12345",
            "amount": 4000.0,
            "source_wic": "SYL",
            "bank": "EBL",
        },
        [{**breakdown_row[0], "amount": 4000.0}],
    )
    values = dict(zip(headers, row))
    assert values["Card Type"] == "VISA"
    assert values["Check Number"] == "12345"
    assert values["Remarks"] == "CARD_Delta Ltd"
    assert summary["operation_type"] == "Card"


def test_breakdown_available_columns_exposed_and_selected_export_payment_column(client, payment_storage):
    """Upload breakdown, inspect exposed columns, and export a selected column as Payment value."""
    breakdown_df = pd.DataFrame([
        {
            "Mobile Number": "01811223344",
            "Allocated Amount": 1500.25,
            "Account Number": "ACC-1",
            "Remarks": "Row one",
            "Voucher Code": "VCH-1001",
            "Adjustment Amount": 120.5,
        },
        {
            "Mobile Number": "01811223355",
            "Allocated Amount": 999.75,
            "Account Number": "ACC-2",
            "Remarks": "Row two",
            "Voucher Code": "=1+1",
            "Adjustment Amount": 200.25,
        },
    ])
    expected_columns = [
        "Mobile Number", "Allocated Amount", "Account Number",
        "Remarks", "Voucher Code", "Adjustment Amount",
    ]
    csv_payload = breakdown_df.to_csv(index=False).encode("utf-8")
    buf = io.BytesIO(csv_payload)

    parse_resp = client.post(
        "/payment/breakdown/parse",
        data={"file": (buf, "breakdown.csv"), "target_amount": "2500"},
        content_type="multipart/form-data",
    )
    assert parse_resp.status_code == 200
    parsed = parse_resp.get_json()
    assert parsed["success"] is True
    assert parsed["available_columns"] == expected_columns
    assert parsed["breakdown_columns"] == expected_columns
    assert parsed["detected_amount_column"] == "Allocated Amount"
    assert parsed["amount_column"] == "Allocated Amount"
    assert parsed["column_mapping"]["msisdn"] == "Mobile Number"
    assert parsed["column_mapping"]["amount"] == "Allocated Amount"
    assert parsed["column_mapping"]["account"] == "Account Number"
    assert parsed["column_mapping"]["remarks"] == "Remarks"
    assert parsed["variance"]["is_balanced"] is True
    assert parsed["variance"]["breakdown_total"] == 2500.0

    rows = parsed["rows"]
    assert len(rows) == 2
    assert rows[0]["column_values"]["Voucher Code"] == "VCH-1001"
    assert rows[0]["column_values"]["Adjustment Amount"] == "120.5"
    assert rows[1]["column_values"]["Voucher Code"] == "=1+1"
    assert rows[0]["msisdn"] == "8801811223344"

    # Explicitly remapping the matched amount column re-detects it and recomputes variance
    # without hiding any breakdown columns from the export selector.
    buf2 = io.BytesIO(csv_payload)
    remap_resp = client.post(
        "/payment/breakdown/parse",
        data={
            "file": (buf2, "breakdown.csv"),
            "target_amount": "2500",
            "column_mapping": json.dumps({"amount": "Adjustment Amount"}),
        },
        content_type="multipart/form-data",
    )
    assert remap_resp.status_code == 200
    remapped = remap_resp.get_json()
    assert remapped["available_columns"] == expected_columns
    assert remapped["detected_amount_column"] == "Adjustment Amount"
    assert remapped["variance"]["breakdown_total"] == 320.75
    assert remapped["variance"]["is_balanced"] is False

    payment_info = {
        "company_name": "Export Test Ltd",
        "payment_type": "CHQ",
        "chq_no": "CHQ-555",
        "amount": 2500.0,
        "source_wic": "KCP",
        "bank": "EBL",
    }

    # 1. Default export uses the matched amount column value as Payment Amount.
    headers, row, summary, _ = _generate_and_read_workbook(
        client,
        payment_info,
        rows,
        payment_column="Allocated Amount",
        matched_amount_column="Allocated Amount",
    )
    assert row[headers.index("Payment Amount")] == 1500.25
    assert summary["payment_column"] == "Allocated Amount"
    assert summary["matched_amount_column"] == "Allocated Amount"
    assert summary["total_amount"] == 2500.0

    # 2. Any non-amount text column can be selected; formula-leading values are sanitized.
    headers, row, summary, ws = _generate_and_read_workbook(
        client,
        payment_info,
        rows,
        payment_column="Voucher Code",
        matched_amount_column="Allocated Amount",
    )
    assert row[headers.index("Payment Amount")] == "VCH-1001"
    voucher_cell = ws.cell(row=2, column=headers.index("Payment Amount") + 1)
    assert voucher_cell.value == "VCH-1001"
    assert voucher_cell.data_type == "s"
    assert summary["payment_column"] == "Voucher Code"
    assert summary["matched_amount_column"] == "Allocated Amount"
    assert summary["total_amount"] == 0.0

    # Second row's formula-like voucher code is exported as a safe literal string.
    second_out = client.post(
        "/payment/breakdown/generate",
        json={
            "payment_info": {**payment_info, "record_id": 0},
            "breakdown_rows": rows,
            "payment_column": "Voucher Code",
            "matched_amount_column": "Allocated Amount",
        },
    ).get_json()
    assert second_out["success"] is True
    second_wb = openpyxl.load_workbook(io.BytesIO(client.get(second_out["download_url"]).data))
    second_ws = second_wb.active
    second_headers = list(next(second_ws.iter_rows(max_row=1, values_only=True)))
    second_row = list(next(second_ws.iter_rows(min_row=3, max_row=3, values_only=True)))
    safe_cell = second_ws.cell(row=3, column=second_headers.index("Payment Amount") + 1)
    assert second_row[second_headers.index("Payment Amount")] == "'=1+1"
    assert safe_cell.data_type == "s"

    # 3. A different numeric breakdown column can be selected for payment export.
    headers, row, summary, _ = _generate_and_read_workbook(
        client,
        payment_info,
        rows,
        payment_column="Adjustment Amount",
        matched_amount_column="Allocated Amount",
    )
    assert row[headers.index("Payment Amount")] == 120.5
    assert summary["payment_column"] == "Adjustment Amount"
    assert summary["matched_amount_column"] == "Allocated Amount"
    assert summary["total_amount"] == 320.75

    # Dashboard modal contains the export payment column selector and JS defaults it to matched amount.
    dashboard_html = client.get("/payment/dashboard").get_data(as_text=True)
    assert 'id="breakdownPaymentColumn"' in dashboard_html
    assert 'id="breakdownPaymentColumnWrap"' in dashboard_html
    js_source = (Path(__file__).resolve().parent.parent / "web" / "static" / "js" / "payment_dashboard.js").read_text(encoding="utf-8")
    assert "function escapeHtml" in js_source
    assert "selectedExportPaymentColumn" in js_source
    assert "payment_column: selectedExportPaymentColumn" in js_source
    # Every new breakdown upload starts clean and the dashboard card has no duplicated control/strip.
    assert "function resetBreakdownModalState" in js_source
    assert "resetBreakdownModalState();" in js_source
    assert 'id="selectOpFormat"' not in dashboard_html
    assert 'id="cardCheckDate"' not in dashboard_html
    assert 'id="cardFormatBadge"' in dashboard_html
    # Recent Processed Batches section was removed from Payment Update.
    assert 'Recent Processed Batches' not in dashboard_html
    assert 'id="recentHistoryBody"' not in dashboard_html
    assert "function appendRecentHistory" not in js_source


def test_ftr_per_column_source_rules_persist_preview_and_apply_in_export(client, payment_storage):
    """Persist FTR format/source field rules and verify they drive generated Excel values."""
    rules_resp = client.get("/payment/api/rules")
    assert rules_resp.status_code == 200
    rules = rules_resp.get_json()["rules"]

    ftr_map = {
        "WIC": "fixed:WICX",
        "COMPANY": "breakdown:Customer Name",
        "AMOUNT": "FIXED:777",
        "CHQ_NO": "BREAKDOWN:Voucher Code",
        "BANK": "db:deposited_bank",
        "DEPOSITED_BANK": "FIXED:Deposit Bank X",
        "ACCOUNT_NO": "DB:ACCOUNT_NO",
        "MSISDN": "DB:MSISDN",
        "DATE": "FIXED:20261231",
        "AUTH_CODE": "FIXED:AUTH999",
        "Remarks": 'CUSTOM:=CONCAT({WIC}, "_", {COMPANY}, "_", {AMOUNT}, "_", {BANK}, "_", {AUTH_CODE})',
        "Reason Code": "DB:CHQ_NO",
        "Check Number": "DB:CHQ_NO",
        "Account Holder Name": "DB:COMPANY",
        "Bank Name": "DB:BANK",
        "Bank Branch Name": "DB:DEPOSITED_BANK",
        "Card Holder Name": "BREAKDOWN:Voucher Code",
        "Card Type": "DB:ACCOUNT_NO",
        "Credit Card Number": 'CUSTOM:=CONCAT({MSISDN}, "-", {DATE})',
        "Check Date": "DB:DATE",
    }
    rules["operation_rules"]["FTR"]["column_field_map"] = ftr_map
    save_resp = client.post("/payment/api/rules/save", json={"rules": rules})
    assert save_resp.status_code == 200
    assert save_resp.get_json()["success"] is True

    # Persisted map is normalized (DB keys uppercase, breakdown column casing preserved, specs validated).
    persisted = json.loads((payment_storage / "payment_rules.json").read_text(encoding="utf-8"))
    saved_ftr = persisted["operation_rules"]["FTR"]["column_field_map"]
    assert saved_ftr["WIC"] == "FIXED:WICX"
    assert saved_ftr["COMPANY"] == "BREAKDOWN:Customer Name"
    assert saved_ftr["BANK"] == "DB:DEPOSITED_BANK"
    assert saved_ftr["Remarks"].startswith("CUSTOM:")
    assert saved_ftr["Card Holder Name"] == "BREAKDOWN:Voucher Code"

    reloaded = client.get("/payment/api/rules").get_json()["rules"]
    assert reloaded["operation_rules"]["FTR"]["column_field_map"] == saved_ftr

    mapping_api = client.get("/payment/api/template-mapping/FTR").get_json()
    assert mapping_api["success"] is True
    assert mapping_api["column_field_map"]["COMPANY"] == "BREAKDOWN:Customer Name"
    format_fields = {item["key"]: item for item in mapping_api["format_source_fields"]}
    expected_keys = {
        "WIC", "COMPANY", "AMOUNT", "CHQ_NO", "BANK", "DEPOSITED_BANK",
        "ACCOUNT_NO", "MSISDN", "DATE", "AUTH_CODE", "Remarks", "Reason Code", "Check Number",
    }
    assert expected_keys.issubset(format_fields.keys())
    assert format_fields["WIC"]["default_spec"] == "DB:WIC"
    assert format_fields["MSISDN"]["default_spec"] == "BREAKDOWN:MSISDN"
    assert format_fields["Remarks"]["default_spec"] == "OPERATION_FORMULA"
    assert "MSISDN" in mapping_api["template_columns"]
    assert "Payment Amount" in mapping_api["template_columns"]

    # Rules Studio renders the expanded FTR mapping grid with sample-breakdown live preview support.
    studio_html = client.get("/payment/rules").get_data(as_text=True)
    assert 'id="colMapSampleBreakdown"' in studio_html
    assert "Live Preview" in studio_html
    assert 'id="colMapValidationSummary"' in studio_html
    assert 'id="colMapBreakdownDatalist"' in studio_html
    assert 'id="operationFormulaTokens"' in studio_html
    assert 'id="paymentRulesSaveState"' in studio_html
    assert 'id="paymentRulesDirtyBadge"' in studio_html
    assert 'id="excelSheet4" class="p-4 bg-white"' in studio_html
    assert 'id="excelSheet1" class="d-none"' in studio_html
    assert 'id="paymentCondRulesBody" class="collapse mb-4"' in studio_html
    assert 'id="btnResetCurrentOp"' in studio_html
    assert 'id="resetOpLabel"' in studio_html
    assert 'onclick="resetCurrentOperation()"' in studio_html
    assert 'onclick="resetPaymentRules()"' in studio_html
    assert 'Reset All…' in studio_html
    assert 'Where the value comes from' in studio_html
    assert 'Exports always use the last saved rules.' in studio_html
    # Simplified sections: one editor per concept (no duplicated formula bar, token bars, sample JSON box or operation badges).
    assert studio_html.count('id="colMapSampleBreakdown"') == 1
    assert 'type="hidden" id="colMapSampleBreakdown"' in studio_html
    assert 'id="operationFormulaSection"' in studio_html
    assert studio_html.count('id="operationFormulaTokens"') == 1
    assert studio_html.count('id="opRemarksFormula"') == 1
    assert studio_html.count('id="opReasonFormula"') == 1
    assert studio_html.count('id="opCheckNumberFormula"') == 1
    assert studio_html.count('id="opCardTypeFormula"') == 1
    assert 'Advanced formula tools' not in studio_html
    assert 'id="excelFormulaBar"' not in studio_html
    assert 'id="excelFormulaToolbar"' not in studio_html
    assert 'id="activeFormulaTarget"' not in studio_html
    assert 'id="previewOpBadge"' not in studio_html
    assert 'id="colMapOpBadge"' not in studio_html
    assert 'id="activeOpLabel"' not in studio_html
    assert 'id="sheetTab3"' not in studio_html
    assert 'id="sheetTab4"' in studio_html and 'id="sheetTab1"' in studio_html and 'id="sheetTab2"' in studio_html
    assert 'id="excelSheet3" class="p-4 bg-light border-top"' in studio_html
    assert 'Operation formulas' in studio_html
    js_source = (Path(__file__).resolve().parent.parent / "web" / "static" / "js" / "payment_dashboard.js").read_text(encoding="utf-8")
    assert "PAYMENT_FORMAT_SOURCE_FIELDS" in js_source
    assert "updateColumnMapPreviews" in js_source
    assert "onColMapBreakdownColumnInput" in js_source
    assert "BREAKDOWN_COLUMN" in js_source
    assert "EXPORT_SELECTED" in js_source
    # Option A operator UX hooks: tabs, two-step source pickers, dynamic columns, tokens, validation, save state.
    assert "function renderOperationTabs" in js_source
    assert "function getSourceTypeOptions" in js_source
    assert "function parseColMapSpec" in js_source
    assert "function getAvailableBreakdownColumns" in js_source
    assert "function getFormulaTokens" in js_source
    assert "function insertColMapFormulaToken" in js_source
    assert "function validateColumnMappings" in js_source
    assert "function markPaymentRulesDirty" in js_source
    assert "function updatePaymentRulesSaveState" in js_source
    assert "function handleRulesBreakdownUpload" in js_source
    assert "breakdown_columns" in js_source
    # Simplified formula editing: one focused-token palette, no duplicate formula bar or per-row token bars.
    assert "function setActiveFormulaInput" in js_source
    assert "function getActiveFormulaInput" in js_source
    assert "data-col-map-formula" in js_source
    assert "function toggleFormulaTools" not in js_source
    assert "excelMainFormulaInput" not in js_source
    assert "excelFormulaBar" not in js_source
    assert "excelFormulaToolbar" not in js_source
    assert "activeFormulaTarget" not in js_source
    assert "col-map-token-bar" not in js_source
    assert "function insertFormulaToken" not in js_source
    assert "if (requested === 4)" in js_source and "const requested = sheetNum === 3 ? 2 : sheetNum" in js_source
    # Deep operator polish: per-operation resets/dirty state, plain-language badges, all-op validation, export guard.
    assert "function resetCurrentOperation" in js_source
    assert "function validateAllOperationMaps" in js_source
    assert "function validateOperationColumnMap" in js_source
    assert "function getBreakdownFieldLabel" in js_source
    assert "function hasBalancedFormulaDelimiters" in js_source
    assert "function getFormulaDelimiterIssue" in js_source
    assert "Formula has an unclosed quote" in js_source
    assert "dirtyOperations" in js_source
    assert "payment_rules_dirty" in js_source
    assert "addEventListener('beforeunload'" in js_source
    assert "'DB: '" in js_source
    assert "'Breakdown: '" in js_source
    assert "'Fixed: '" in js_source
    assert "Other operations will stay unchanged" in js_source
    assert "Continue export" in js_source
    assert "Reset ALL operations" in js_source
    # Phase 1 professional polish: sticky action bar, step indicator, operation context, grouped table, bulk actions, formula test.
    assert 'id="rulesStickyBar"' in studio_html
    assert 'id="stepOperationBtn"' in studio_html
    assert 'id="stepMapBtn"' in studio_html
    assert 'id="stepPreviewBtn"' in studio_html
    assert 'id="btnSavePaymentRules"' in studio_html
    assert 'onclick="savePaymentRules()"' in studio_html
    assert 'id="btnDiscardRuleChanges"' in studio_html
    assert 'onclick="discardPaymentRuleChanges()"' in studio_html
    assert 'Save changes (Ctrl+S)' in studio_html
    assert 'id="operationContextHeader"' in studio_html
    assert 'id="operationContextName"' in studio_html
    assert 'id="operationContextStatus"' in studio_html
    assert 'id="operationContextMeta"' in studio_html
    assert 'id="colMapBulkBar"' in studio_html
    assert 'id="copyMappingFromOp"' in studio_html
    assert 'onclick="applyRecommendedColumnSources()"' in studio_html
    assert 'onclick="copyMappingFromOperation()"' in studio_html
    assert 'onclick="clearOptionalColumnSources()"' in studio_html
    assert 'id="btnTestActiveFormula"' in studio_html
    assert 'onclick="testActiveFormula()"' in studio_html
    assert 'id="formulaTestResult"' in studio_html
    assert "function updateRulesStepIndicator" in js_source
    assert "function focusOperationSelector" in js_source
    assert "function updateOperationContextHeader" in js_source
    assert "function renderCopyMappingOptions" in js_source
    assert "function discardPaymentRuleChanges" in js_source
    assert "function buildPaymentRulesSaveSummary" in js_source
    assert "function getColumnMappingGroup" in js_source
    assert "function applyRecommendedColumnSources" in js_source
    assert "function copyMappingFromOperation" in js_source
    assert "function clearOptionalColumnSources" in js_source
    assert "function resetColumnMapRow" in js_source
    assert "function testActiveFormula" in js_source
    assert "function setFormulaTestResult" in js_source
    assert "col-map-group-row" in js_source
    assert "col-map-required-badge" in js_source
    assert "data-col-map-group" in js_source
    assert "aria-label=\"required\"" in js_source
    assert "btnSavePaymentRules" in js_source
    assert "btnDiscardRuleChanges" in js_source
    assert "event.ctrlKey || event.metaKey" in js_source
    assert "formulaTestResult" in js_source
    assert "getColumnMapPreviewContext()" in js_source
    assert "getVlookupDict()" in js_source
    assert "Could not be evaluated" not in js_source
    assert "could not be evaluated" in js_source

    # Phase 2 UX polish: full output preview, conditional rules list/builder, unified design tokens.
    css_source = (Path(__file__).resolve().parent.parent / "web" / "static" / "css" / "rules_studio.css").read_text(encoding="utf-8")
    assert 'class="container-fluid px-0 payment-rules-scope"' in studio_html
    assert 'id="fullOutputPreviewPanel"' in studio_html
    assert 'id="fullOutputPreviewTable"' in studio_html
    assert 'id="fullOutputPreviewBody"' in studio_html
    assert 'id="fullPreviewConditionalBanner"' in studio_html
    assert 'id="fullPreviewRuleBadge"' in studio_html
    assert 'id="fullPreviewOpLabel"' in studio_html
    assert "Full Output Preview" in studio_html
    assert 'onclick="updateFullOutputPreview()"' in studio_html
    assert "function updateFullOutputPreview" in js_source
    assert "function getGovernedOutputFieldKey" in js_source
    assert "function findMatchingConditionalRule" in js_source
    assert "function renderFullOutputPreview" in js_source
    assert "function getLiveOperationFormulas" in js_source
    assert "Conditional override active" in js_source
    assert "Rule override" in js_source
    assert 'class="pay-rules-list-host" id="paymentRulesGrid"' in studio_html
    assert 'class="rules-grid" id="paymentRulesGrid"' not in studio_html
    assert 'id="payRuleHeaderCount"' in studio_html
    assert 'id="payRuleStatusChips"' in studio_html
    assert 'id="payRuleOpChips"' in studio_html
    assert 'class="modal fade payment-rules-scope rs-builder-modal" id="paymentRuleEditorModal"' in studio_html
    assert 'id="payRuleBuilderSummary"' in studio_html
    assert 'id="payRuleTokenPalette"' in studio_html
    assert 'id="payRuleFiltersList"' in studio_html
    assert 'id="payRuleTestResult"' in studio_html
    assert "function renderPaymentCondRules" in js_source
    assert "pay-rule-row" in js_source
    assert "pay-rules-table" in js_source
    assert "pay-rule-condition-list" in js_source
    assert "pay-rule-action-chip" in js_source
    assert "function getPayRuleConditionHtml" in js_source
    assert "function getPayRuleActionChips" in js_source
    assert "function updatePayRuleBuilderSummary" in js_source
    assert "function renderPayRuleTestResult" in js_source
    assert "function renderPayRuleTokenPalette" in js_source
    assert "function insertPayRuleFormulaToken" in js_source
    assert "function getPayRuleSampleForColumn" in js_source
    assert "function evaluatePayRuleCondition" in js_source
    assert "function updatePayRuleFilterSample" in js_source
    assert "data-pay-filter-sample" in js_source
    assert "rs-test-output-grid" in js_source
    assert "openEditPaymentRuleModal('${escapeHtml(rule.id)}', true)" in js_source
    assert "updateFullOutputPreview();" in js_source
    assert "--rs-font:" in css_source
    assert "--rs-bg:" in css_source
    assert "--rs-surface:" in css_source
    assert "--rs-border:" in css_source
    assert "--rs-text:" in css_source
    assert "--rs-text-subtle:" in css_source
    assert "--rs-accent:" in css_source
    assert "--rs-radius-lg:" in css_source
    assert "--rs-shadow-sm:" in css_source
    assert ".payment-rules-scope .rules-sticky-bar" in css_source
    assert ".payment-rules-scope .pay-rules-table" in css_source
    assert ".payment-rules-scope .rs-preview-table" in css_source
    assert ".payment-rules-scope .pay-filter-row" in css_source
    assert ".payment-rules-scope .rs-builder-step" in css_source
    assert ".payment-rules-scope .rs-test-result.is-match" in css_source

    payment_info = {
        "company_name": "Apex Ltd",
        "payment_type": "FTR",
        "chq_no": "FTR-HEADER",
        "amount": 3500.0,
        "source_wic": "KCP",
        "issue_bank": "Issue Header Bank",
        "deposit_bank": "Deposit Header Bank",
        "account_no": "ACC-HEADER",
    }
    breakdown_rows = [
        {
            "msisdn": "01811223344",
            "amount": 2500.0,
            "account_no": "ACC-ROW-1",
            "remarks": "row one",
            "column_values": {
                "Mobile Number": "01811223344",
                "Customer Name": "Row Customer Ltd",
                "Allocated Amount": "2500",
                "Voucher Code": "VCH-9001",
                "Adjustment Amount": "300.5",
            },
        },
        {
            "msisdn": "8801811223355",
            "amount": 1000.0,
            "account_no": "ACC-ROW-2",
            "remarks": "row two",
            "column_values": {
                "Mobile Number": "8801811223355",
                "Customer Name": "Second Co",
                "Allocated Amount": "1000",
                "Voucher Code": "=1+1",
                "Adjustment Amount": "100",
            },
        },
    ]

    headers, first_row, summary, ws = _generate_and_read_workbook(
        client,
        payment_info,
        breakdown_rows,
        payment_column="Adjustment Amount",
        matched_amount_column="Allocated Amount",
    )
    values = dict(zip(headers, first_row))

    # Canonical source rules feed formulas and output defaults per row.
    assert values["MSISDN"] == "8801811223344"
    assert values["Remarks"] == "WICX_Row Customer Ltd_777_Deposit Header Bank_AUTH999"
    assert values["Reason Code"] == "VCH-9001"
    assert values["Check Number"] == "VCH-9001"
    assert values["Account Holder Name"] == "Row Customer Ltd"
    assert values["Bank Name"] == "Deposit Header Bank"
    assert values["Bank Branch Name"] == "Deposit Bank X"
    assert values["Card Holder Name"] == "VCH-9001"
    assert values["Card Type"] == "ACC-HEADER"
    assert values["Credit Card Number"] == "8801811223344-20261231"
    assert values["Check Date"] == "20261231"
    # Download-selected Payment Amount column still controls the exported Payment value.
    assert values["Payment Amount"] == 300.5
    assert summary["operation_type"] == "FTR"
    assert summary["payment_column"] == "Adjustment Amount"
    assert summary["matched_amount_column"] == "Allocated Amount"
    assert summary["total_amount"] == 400.5

    # Second row: breakdown values are evaluated per row and formula-like strings stay sanitized.
    rows_out = list(ws.iter_rows(min_row=2, values_only=True))
    second_values = dict(zip(headers, rows_out[1]))
    assert second_values["Remarks"] == "WICX_Second Co_777_Deposit Header Bank_AUTH999"
    assert second_values["Card Holder Name"] == "'=1+1"
    card_holder_cell = ws.cell(row=3, column=headers.index("Card Holder Name") + 1)
    assert card_holder_cell.data_type == "s"
    assert second_values["Payment Amount"] == 100.0


def test_breakdown_formula_tokens_preview_and_generate(client, payment_storage):
    """Clickable {BD_<COLUMN>} formula tokens evaluate in preview and workbook generation."""
    from processes.payment.breakdown_processor import _formula_token_key

    assert _formula_token_key("Voucher Code") == "VOUCHER_CODE"
    assert _formula_token_key("  Allocated Amount! ") == "ALLOCATED_AMOUNT"
    assert _formula_token_key("") == ""

    preview_formula = '=CONCAT({BD_Voucher_Code}, "-", {BD_Customer_Name})'
    preview_resp = client.post("/payment/api/rules/evaluate", json={
        "formula": preview_formula,
        "context": {
            "BD_VOUCHER_CODE": "VCH-9001",
            "BD_CUSTOMER_NAME": "Row Customer Ltd",
        },
        "vlookup_table": {},
    })
    assert preview_resp.status_code == 200
    assert preview_resp.get_json()["result"] == "VCH-9001-Row Customer Ltd"

    rules = client.get("/payment/api/rules").get_json()["rules"]
    rules["operation_rules"]["FTR"]["column_field_map"] = {
        "WIC": 'CUSTOM:=CONCAT({BD_Voucher_Code}, "-", {BD_Customer_Name})',
        "AMOUNT": "EXPORT_SELECTED",
        "MSISDN": "BREAKDOWN:MSISDN",
        "Card Holder Name": 'CUSTOM:=CONCAT({BD_Voucher_Code}, "_", {BD_Allocated_Amount})',
    }
    save_resp = client.post("/payment/api/rules/save", json={"rules": rules})
    assert save_resp.status_code == 200
    assert save_resp.get_json()["success"] is True

    payment_info = {
        "company_name": "Apex Ltd",
        "payment_type": "FTR",
        "chq_no": "FTR-HEADER",
        "amount": 2500.0,
        "source_wic": "KCP",
    }
    breakdown_rows = [
        {
            "msisdn": "01811223344",
            "amount": 2500.0,
            "account_no": "ACC-ROW-1",
            "remarks": "row one",
            "column_values": {
                "Mobile Number": "01811223344",
                "Customer Name": "Row Customer Ltd",
                "Allocated Amount": "2500",
                "Voucher Code": "VCH-9001",
            },
        },
    ]
    headers, first_row, summary, ws = _generate_and_read_workbook(
        client,
        payment_info,
        breakdown_rows,
        payment_column="Allocated Amount",
        matched_amount_column="Allocated Amount",
    )
    values = dict(zip(headers, first_row))
    assert values["Card Holder Name"] == "VCH-9001_2500"
    assert values["Remarks"] == "VCH-9001-Row Customer Ltd_BDT2500"
    assert values["MSISDN"] == "8801811223344"
    assert values["Payment Amount"] == 2500.0
    assert summary["operation_type"] == "FTR"

    # Formula-like breakdown values interpolated through BD_ tokens are still sanitized.
    breakdown_rows[0]["column_values"]["Voucher Code"] = "=1+1"
    headers2, first_row2, _, _ = _generate_and_read_workbook(
        client,
        payment_info,
        breakdown_rows,
        payment_column="Allocated Amount",
        matched_amount_column="Allocated Amount",
    )
    values2 = dict(zip(headers2, first_row2))
    assert values2["Card Holder Name"] == "'=1+1_2500"
    assert values2["Remarks"] == "'=1+1-Row Customer Ltd_BDT2500"





