"""
Tests for Dynamic Rule Engine and Report Configurator.
"""

import json
import pytest
import pandas as pd
from pathlib import Path

from core.rule_engine import RuleEngineManager, DEFAULT_RULES
from web.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    from core.source_files import SourceFileManager
    import web.routes.reports_engine as reports_engine_routes

    test_rules = tmp_path / "test_rules.json"
    test_source_dir = tmp_path / "source_files"
    monkeypatch.setattr(reports_engine_routes, "rule_manager", RuleEngineManager(rules_path=test_rules))
    monkeypatch.setattr(reports_engine_routes, "source_manager", SourceFileManager(storage_dir=test_source_dir))

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def rule_mgr(tmp_path):
    test_json = tmp_path / "test_rules.json"
    return RuleEngineManager(rules_path=test_json)


def test_rule_manager_init_and_defaults(rule_mgr):
    """Test initialization and default rules seeding."""
    rules = rule_mgr.load_rules()
    assert len(rules) >= 16
    assert any(r["id"] == "prebar_null_to_ind" for r in rules)
    assert any(r["id"] == "enhancement_daily_activation_ind" for r in rules)


def test_upsert_and_delete_rule(rule_mgr):
    """Test creating, editing, and deleting a rule."""
    new_rule = {
        "id": "test_high_balance",
        "title": "Test High Balance Corp",
        "category": "Current Balance",
        "source_slot": "current_balance_corporate",
        "filters": [
            {"column": "balance", "operator": "greater_than", "value": "5000"}
        ],
        "filters_logic": "AND",
    }
    saved = rule_mgr.upsert_rule(new_rule)
    assert saved["id"] == "test_high_balance"

    fetched = rule_mgr.get_rule("test_high_balance")
    assert fetched is not None
    assert fetched["title"] == "Test High Balance Corp"

    # Edit the rule
    fetched["title"] = "Updated Title"
    rule_mgr.upsert_rule(fetched)
    updated = rule_mgr.get_rule("test_high_balance")
    assert updated["title"] == "Updated Title"

    # Delete rule
    assert rule_mgr.delete_rule("test_high_balance") is True
    assert rule_mgr.get_rule("test_high_balance") is None


def test_apply_filters_and_operators(rule_mgr, tmp_path):
    """Test operators: equals, greater_than, is_null, not_ends_with, contains."""
    df = pd.DataFrame({
        "MSISDN": ["1810000001", "1810000002", "1810000003", "1810000004", "1810000005"],
        "CUSTOMER_TYPE": ["Individual", "Corporate Individual", "null", "Individual", "Corporate"],
        "NEW_LIMIT": [300, 6000, 100, 150, 8000],
        "ACCT_CODE": ["201153891", "201153892", "201153893.IR", "201153894", "201153895.IR"],
        "BILL_MEDIUM": ["e-bill", "paper", "e-bill", "paper", "e-bill"],
    })

    # Rule: CUSTOMER_TYPE == 'Individual' AND NEW_LIMIT > 200 AND ACCT_CODE not_ends_with '.IR'
    rule = {
        "filters_logic": "AND",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Individual"},
            {"column": "NEW_LIMIT", "operator": "greater_than", "value": "200"},
            {"column": "ACCT_CODE", "operator": "not_ends_with", "value": ".IR"},
        ],
    }

    filtered = rule_mgr.apply_filters(df, rule)
    assert len(filtered) == 1
    assert filtered.iloc[0]["MSISDN"] == "1810000001"

    # Rule with is_null
    null_rule = {
        "filters_logic": "AND",
        "filters": [{"column": "CUSTOMER_TYPE", "operator": "is_null", "value": ""}],
    }
    null_filtered = rule_mgr.apply_filters(df, null_rule)
    assert len(null_filtered) == 1
    assert null_filtered.iloc[0]["MSISDN"] == "1810000003"

    # Rule with OR logic
    or_rule = {
        "filters_logic": "OR",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Individual"},
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Corporate"},
        ],
    }
    or_filtered = rule_mgr.apply_filters(df, or_rule)
    assert len(or_filtered) == 3


def test_apply_filters_compound_and_or_precedence(rule_mgr):
    """
    Test compound boolean logic such as (A and B or C or D)
    with standard boolean precedence (AND > OR).
    """
    df = pd.DataFrame({
        "ID": [1, 2, 3, 4, 5],
        "TYPE": ["Ind", "Ind", "Corp", "VIP", "Ind"],
        "STATUS": ["Active", "Inactive", "Active", "Pending", "Active"],
        "BALANCE": [100, 200, 300, 400, 50],
        "TIER": ["Bronze", "Silver", "Gold", "Platinum", "Bronze"],
    })

    # Case 1: (TYPE == 'Ind' AND STATUS == 'Active') OR (TYPE == 'VIP') OR (BALANCE > 250)
    # Row 1: Ind, Active, 100, Bronze -> matches clause 1 (Ind & Active) -> TRUE
    # Row 2: Ind, Inactive, 200, Silver -> FALSE for all
    # Row 3: Corp, Active, 300, Gold -> matches clause 3 (BALANCE > 250) -> TRUE
    # Row 4: VIP, Pending, 400, Platinum -> matches clause 2 (VIP) & clause 3 (BALANCE > 250) -> TRUE
    # Row 5: Ind, Active, 50, Bronze -> matches clause 1 (Ind & Active) -> TRUE
    rule_compound = {
        "filters_logic": "AND",
        "filters": [
            {"column": "TYPE", "operator": "equals", "value": "Ind"},             # A
            {"column": "STATUS", "operator": "equals", "value": "Active", "conjunction": "AND"}, # B
            {"column": "TYPE", "operator": "equals", "value": "VIP", "conjunction": "OR"},       # C
            {"column": "BALANCE", "operator": "greater_than", "value": "250", "conjunction": "OR"} # D
        ],
    }
    result = rule_mgr.apply_filters(df, rule_compound)
    assert list(result["ID"]) == [1, 3, 4, 5]

    # Case 2: Multi-group logic: (TYPE == 'Ind' OR TYPE == 'Corp') AND (BALANCE >= 200)
    rule_groups = {
        "filters_logic": "AND",
        "filters": [
            {"column": "TYPE", "operator": "equals", "value": "Ind", "group": 1},
            {"column": "TYPE", "operator": "equals", "value": "Corp", "conjunction": "OR", "group": 1},
            {"column": "BALANCE", "operator": "greater_than_or_equal", "value": "200", "conjunction": "AND", "group": 2},
        ],
    }
    result_groups = rule_mgr.apply_filters(df, rule_groups)
    # Row 1: Ind, 100 -> group 1 matches, group 2 fails
    # Row 2: Ind, 200 -> matches both -> TRUE
    # Row 3: Corp, 300 -> matches both -> TRUE
    # Row 4: VIP, 400 -> group 1 fails
    # Row 5: Ind, 50 -> group 2 fails
    assert list(result_groups["ID"]) == [2, 3]


def test_custom_columns_and_select_mode(rule_mgr):
    """Test injecting constant columns and selecting output columns."""
    df = pd.DataFrame({
        "MSISDN": ["1810000001"],
        "CUSTOMER_TYPE": ["null"],
    })

    rule = {
        "filters": [{"column": "CUSTOMER_TYPE", "operator": "is_null", "value": ""}],
        "output_columns_mode": "select",
        "selected_columns": ["MSISDN", "CPS", "Customer Type"],
        "custom_columns": [
            {"name": "CPS", "value": "Robi Standard CPS"},
            {"name": "Customer Type", "value": "Individual"},
        ],
    }

    transformed = rule_mgr.apply_transformations(df, rule)
    assert "CPS" in transformed.columns
    assert transformed.iloc[0]["CPS"] == "Robi Standard CPS"
    assert list(transformed.columns) == ["MSISDN", "CPS", "Customer Type"]


def test_execute_and_preview_rule(rule_mgr, tmp_path):
    """Test executing a rule to file and previewing sample rows."""
    csv_file = tmp_path / "sample_source.csv"
    df = pd.DataFrame({
        "customer_type": ["Corporate Individual", "Individual", "Corporate Individual"],
        "credit_limit": [500, 200, 100],
        "STATUS": ["Active", "Active", "Inactive"],
    })
    df.to_csv(csv_file, index=False)

    rule = {
        "id": "welcome_call_corp_test",
        "title": "Welcome Call Test",
        "source_slot": "welcome_call",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "equals", "value": "Corporate Individual"},
            {"column": "credit_limit", "operator": "greater_than", "value": "300"},
            {"column": "STATUS", "operator": "equals", "value": "Active"},
        ],
    }

    # Rule must be saved before previewing (preview requires an active saved rule)
    rule_mgr.upsert_rule(rule)

    # Preview
    preview = rule_mgr.preview_rule(rule, csv_file, max_rows=5)
    assert preview["total_input_rows"] == 3
    assert preview["matched_rows"] == 1
    assert len(preview["sample_rows"]) == 1

    # Execute to Excel
    out_file = tmp_path / "test_out.xlsx"
    count, path = rule_mgr.execute_rule(rule, csv_file, out_file)
    assert count == 1
    assert path.exists()


def test_web_rules_endpoints(client):
    """Test Rules Studio web routes."""
    # GET Rules Studio page
    resp = client.get("/reports-engine/rules")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Report Rules &amp; Logic Studio" in html
    assert "Taxing_Type_Class_Change" in html

    # Save rule via JSON
    new_rule_data = {
        "id": "web_test_rule",
        "title": "Web Test Rule",
        "category": "Custom Reports",
        "source_slot": "prebar",
        "filters_logic": "AND",
        "filters": [{"column": "msisdn", "operator": "is_not_null", "value": ""}],
    }
    post_resp = client.post(
        "/reports-engine/rules/save",
        data=json.dumps(new_rule_data),
        content_type="application/json",
    )
    assert post_resp.status_code == 200
    res_json = post_resp.get_json()
    assert res_json["success"] is True

    # Delete rule
    del_resp = client.post("/reports-engine/rules/delete/web_test_rule", follow_redirects=True)
    assert del_resp.status_code == 200


def test_inspect_source_file_details(rule_mgr, tmp_path):
    """Test extracting column profiles, null counts, and distinct sample values from real file."""
    csv_file = tmp_path / "prebar_sample.csv"
    df = pd.DataFrame({
        "customer_type": ["Individual", "Corporate Individual", "Individual", "null", "Corporate"],
        "credit_class": ["billcycle", "credit_care", "billcycle", "billcycle", "other"],
        "new_limit": [200, 5000, 300, 100, 6000],
    })
    df.to_csv(csv_file, index=False)

    details = rule_mgr.inspect_source_file_details(csv_file, sample_rows=100)
    assert details["columns_count"] == 3
    assert details["sample_rows_analyzed"] == 5

    cust_type_meta = next(c for c in details["columns"] if c["name"] == "customer_type")
    assert cust_type_meta["null_count"] == 1
    # 3 distinct non-null + 1 null = 4 distinct types
    assert cust_type_meta["distinct_count"] == 4
    assert cust_type_meta["value_counts"][0]["is_null"] is True
    assert cust_type_meta["value_counts"][0]["val"] == "Null / Empty"
    assert "Individual" in cust_type_meta["sample_values"]
    assert "Corporate Individual" in cust_type_meta["sample_values"]

    assert len(details["preview_rows"]) == 5

    # Test filtering is_null on this dataframe matches the 1 null row
    rule = {
        "id": "null_filter_test",
        "title": "Null Filter Test",
        "filters_logic": "AND",
        "filters": [{"column": "customer_type", "operator": "is_null", "value": ""}],
    }
    filtered_df = rule_mgr.apply_filters(df, rule)
    assert len(filtered_df) == 1


def test_inspect_slot_data_endpoint(client):
    """Test inspecting uploaded slot data via web endpoint."""
    # Test on welcome_call slot (sample uploaded earlier)
    resp = client.get("/reports-engine/rules/inspect-slot/welcome_call")
    if resp.status_code == 200:
        data = resp.get_json()
        assert data["success"] is True
        assert "columns" in data
        assert "preview_rows" in data


def test_format_msisdn_880_and_taxing_columns(rule_mgr):
    """Test 880 MSISDN prefix formatting and fixed CPS Taxing output columns."""
    df = pd.DataFrame({
        "MSISDN": [1810127491, "01894829367", "8801711223344", None],
        "CUSTOMER_TYPE": [None, None, "null", None],
        "ACCT_CODE": ["A1", "A2", "A3", "A4"],
    })
    rule = {
        "id": "prebar_null_to_ind",
        "filters_logic": "AND",
        "filters": [{"column": "CUSTOMER_TYPE", "operator": "is_null", "value": ""}],
        "output_columns_mode": "select",
        "selected_columns": ["MSISDN", "TAXING Model", "Account SUB Type", "Customer Class"],
        "custom_columns": [
            {"name": "TAXING Model", "value": "Robi Standard CPS"},
            {"name": "Account SUB Type", "value": "Individual"},
            {"name": "Customer Class", "value": "Individual"},
        ],
        "format_msisdn_880": True,
    }
    filtered = rule_mgr.apply_filters(df, rule)
    transformed = rule_mgr.apply_transformations(filtered, rule)

    assert list(transformed.columns) == [
        "MSISDN",
        "TAXING Model",
        "Account SUB Type",
        "Customer Class",
    ]
    assert len(transformed) == 3
    assert list(transformed["MSISDN"]) == [
        "8801810127491",
        "8801894829367",
        "8801711223344",
    ]
    assert (transformed["TAXING Model"] == "Robi Standard CPS").all()
    assert (transformed["Account SUB Type"] == "Individual").all()
    assert (transformed["Customer Class"] == "Individual").all()


def test_excel_number_mode_and_cell_borders(rule_mgr, tmp_path):
    """Ensure numbers & numeric strings export in Excel Number mode ('0') with full cell borders."""
    import openpyxl
    from core.report_generators import coerce_excel_number

    assert coerce_excel_number("200674065") == 200674065
    assert coerce_excel_number("21793421643217") == 21793421643217
    assert coerce_excel_number(200.0) == 200
    assert coerce_excel_number("01812345678") == "01812345678"  # preserve leading zero
    assert coerce_excel_number("1234567890123456") == "1234567890123456"  # >15 digits safety

    csv_file = tmp_path / "Enhancement.csv"
    df = pd.DataFrame({
        "MSISDN": ["8801810111665", "1841736651"],
        "ACCT_CODE": ["21793421643217", "200369071.IR"],
        "CUSTOMER_TYPE": ["Individual", "Individual"],
        "PREVIOUS_LIMIT": [None, 100.0],
        "NEW_LIMIT": [300, 500],
    })
    df.to_csv(csv_file, index=False)

    rule = {
        "id": "enh_ind_test",
        "title": "Daily Activation Report of Individual A/C",
        "source_slot": "credit_limit_enhancement",
        "filters_logic": "AND",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Individual"},
            {"column": "NEW_LIMIT", "operator": "greater_than", "value": "200"},
            {"column": "ACCT_CODE", "operator": "not_ends_with", "value": ".IR"},
        ],
    }

    out_xlsx = tmp_path / "styled_out.xlsx"
    count, actual_path = rule_mgr.execute_rule(rule, csv_file, out_xlsx, export_format="xlsx")
    assert count == 1
    assert actual_path.exists()

    wb = openpyxl.load_workbook(actual_path)
    ws = wb.active
    # Header + Data cells must have thin borders
    assert ws.cell(row=1, column=1).border.left.style == "thin"
    assert ws.cell(row=2, column=1).border.top.style == "thin"
    assert ws.cell(row=2, column=2).border.right.style == "thin"

    # MSISDN and ACCT_CODE (14 digits) must be numeric Number mode ('n', '0')
    msisdn_cell = ws.cell(row=2, column=1)
    acct_cell = ws.cell(row=2, column=2)
    assert msisdn_cell.value == 8801810111665
    assert msisdn_cell.data_type == "n"
    assert msisdn_cell.number_format == "0"
    assert acct_cell.value == 21793421643217
    assert acct_cell.data_type == "n"
    assert acct_cell.number_format == "0"


def test_api_report_table_endpoint(client, tmp_path):
    """Test /reports-engine/api/table/<rule_id> returns boxed table data with Number mode formatting."""
    import web.routes.reports_engine as reports_engine_routes

    csv_file = tmp_path / "Enhancement.csv"
    pd.DataFrame({
        "MSISDN": [1810111665, 1841736651],
        "ACCT_CODE": ["21793421643217", "200369072.IR"],
        "CUSTOMER_TYPE": ["Individual", "Individual"],
        "PREVIOUS_LIMIT": [None, 100.0],
        "NEW_LIMIT": [300, 400],
    }).to_csv(csv_file, index=False)

    custom_id = "enhancement_custom_test"
    reports_engine_routes.rule_manager.upsert_rule({
        "id": custom_id,
        "title": "Daily Activation Report of Individual A/C (Test)",
        "source_slot": "credit_limit_enhancement",
        "filters_logic": "AND",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Individual"},
            {"column": "NEW_LIMIT", "operator": "greater_than", "value": "200"},
            {"column": "ACCT_CODE", "operator": "not_ends_with", "value": ".IR"},
        ],
    })
    reports_engine_routes.source_manager.save_file_from_path(
        "credit_limit_enhancement", csv_file
    )

    try:
        resp = client.get(f"/reports-engine/api/table/{custom_id}")
        assert resp.status_code == 200
        payload = resp.get_json()
        assert payload["success"] is True
        assert payload["total_rows"] == 1
        assert payload["rows"][0]["ACCT_CODE"] == "21793421643217"
        assert payload["rows"][0]["NEW_LIMIT"] == "300"
        assert "MSISDN" in payload["numeric_columns"]
        assert "ACCT_CODE" in payload["numeric_columns"]
    finally:
        reports_engine_routes.rule_manager.delete_rule(custom_id)


def test_get_rule_source_slots_and_upsert(rule_mgr):
    """Test multi-slot normalization and backwards compatibility in RuleEngineManager."""
    from core.rule_engine import get_rule_source_slots

    assert get_rule_source_slots({"source_slot": "prebar"}) == ["prebar"]
    assert get_rule_source_slots({"source_slots": ["current_balance_individual", "ageing_corporate", "current_balance_individual"]}) == [
        "current_balance_individual",
        "ageing_corporate",
    ]
    assert get_rule_source_slots({"source_slots": "current_balance_individual, ageing_corporate"}) == [
        "current_balance_individual",
        "ageing_corporate",
    ]

    saved = rule_mgr.upsert_rule({
        "id": "no_barring_combined_test",
        "title": "No Barring Combined Report",
        "source_slots": ["current_balance_individual", "ageing_corporate"],
        "filters": [{"column": "STATUS", "operator": "equals", "value": "NO_BARRING"}],
    })
    assert saved["source_slots"] == ["current_balance_individual", "ageing_corporate"]
    assert saved["source_slot"] == "current_balance_individual"

    reloaded = rule_mgr.get_rule("no_barring_combined_test")
    assert reloaded is not None
    assert reloaded["source_slots"] == ["current_balance_individual", "ageing_corporate"]


def test_multi_slot_no_barring_rule_workflow(client, tmp_path):
    """End-to-end test combining Current Balance + Ageing slots for a No Barring rule."""
    import web.routes.reports_engine as reports_engine_routes

    cb_csv = tmp_path / "CurrentBalance.csv"
    ageing_csv = tmp_path / "Ageing.csv"

    pd.DataFrame({
        "MSISDN": ["8801811111111", "8801822222222"],
        "STATUS": ["NO_BARRING", "BARRED"],
        "DUE": [120, 900],
    }).to_csv(cb_csv, index=False)

    pd.DataFrame({
        "MSISDN": ["8801833333333", "8801844444444"],
        "STATUS": ["NO_BARRING", "SUSPENDED"],
        "BUCKET": ["30+", "90+"],
    }).to_csv(ageing_csv, index=False)

    reports_engine_routes.source_manager.save_file_from_path("current_balance_individual", cb_csv)
    reports_engine_routes.source_manager.save_file_from_path("ageing_corporate", ageing_csv)

    # Save rule via web API with multiple Target Source File Slots
    rule_payload = {
        "id": "no_barring_multi_slot",
        "title": "No Barring Multi-Slot Report",
        "category": "Ageing",
        "source_slot": "current_balance_individual",
        "source_slots": ["current_balance_individual", "ageing_corporate"],
        "filters_logic": "AND",
        "filters": [{"column": "STATUS", "operator": "equals", "value": "NO_BARRING"}],
    }
    save_resp = client.post(
        "/reports-engine/rules/save",
        data=json.dumps(rule_payload),
        content_type="application/json",
    )
    assert save_resp.status_code == 200
    assert save_resp.get_json()["rule"]["source_slots"] == [
        "current_balance_individual",
        "ageing_corporate",
    ]

    # Inspect combined schema across both slots via ?slots=
    inspect_resp = client.get(
        "/reports-engine/rules/inspect-slot/current_balance_individual?slots=current_balance_individual,ageing_corporate"
    )
    assert inspect_resp.status_code == 200
    inspect_data = inspect_resp.get_json()
    assert inspect_data["success"] is True
    assert inspect_data["slots"] == ["current_balance_individual", "ageing_corporate"]
    col_names = {c["name"] for c in inspect_data["columns"]}
    assert {"MSISDN", "STATUS", "DUE", "BUCKET"}.issubset(col_names)

    # Columns endpoint supports ?slots=
    cols_resp = client.get(
        "/reports-engine/rules/columns/current_balance_individual?slots=current_balance_individual,ageing_corporate"
    )
    assert cols_resp.status_code == 200
    assert set(cols_resp.get_json()["columns"]) >= {"MSISDN", "STATUS", "DUE", "BUCKET"}

    # Preview returns merged matches from both slots
    prev_resp = client.post(
        "/reports-engine/rules/preview",
        data=json.dumps(rule_payload),
        content_type="application/json",
    )
    assert prev_resp.status_code == 200
    prev_json = prev_resp.get_json()
    assert prev_json["matched_rows"] == 2
    assert prev_json["total_input_rows"] == 4

    # Table & Generate endpoints merge rows from both slots
    table_resp = client.get("/reports-engine/api/table/no_barring_multi_slot")
    assert table_resp.status_code == 200
    table_json = table_resp.get_json()
    assert table_json["total_rows"] == 2
    msisdns = {r["MSISDN"] for r in table_json["rows"]}
    assert msisdns == {"8801811111111", "8801833333333"}

    gen_resp = client.post("/reports-engine/api/generate/no_barring_multi_slot")
    assert gen_resp.status_code == 200
    gen_json = gen_resp.get_json()
    assert gen_json["success"] is True
    assert gen_json["row_count"] == 2

    # Clean up generated output artifact from OUTPUT_DIR
    gen_file = reports_engine_routes.OUTPUT_DIR / gen_json["filename"]
    if gen_file.exists():
        gen_file.unlink()

    # Rules Studio HTML renders multi-slot badges & Add Slot checklist UI controls
    page_resp = client.get("/reports-engine/rules")
    assert page_resp.status_code == 200
    html = page_resp.get_data(as_text=True)
    assert "addSelectedSlot(event)" in html
    assert "addSlotPopover" in html
    assert "onSlotCheckboxToggle" in html
    assert "selectedSlotsPills" in html
    assert "quickFilterSlot" in html
    assert "inspectorSlotTabs" in html
    assert "/static/js/rules_studio.js" in html
    js_resp = client.get("/static/js/rules_studio.js")
    assert js_resp.status_code == 200
    assert "uploadSlotFileInline" in js_resp.get_data(as_text=True)
    assert "current_balance_individual,ageing_corporate" in html


def test_per_slot_scoped_filters_different_schemas(client, tmp_path):
    """Test applying distinct filter rules per target source slot when files have different columns."""
    import web.routes.reports_engine as reports_engine_routes

    cb_csv = tmp_path / "CB_Ind.csv"
    ageing_csv = tmp_path / "Ageing_NonCorp.csv"

    pd.DataFrame({
        "MSISDN": ["8801810000001", "8801810000002"],
        "CUSTOMER_TYPE": ["individual", "corporate"],
        "CREDIT_POLICY": ["No Barring", "No Barring"],
    }).to_csv(cb_csv, index=False)

    pd.DataFrame({
        "MSISDN": ["8801820000001", "8801820000002"],
        "AGEING_STATUS": ["Active-NoBar", "Barred"],
        "BUCKET_DAYS": [45, 90],
    }).to_csv(ageing_csv, index=False)

    reports_engine_routes.source_manager.save_file_from_path("current_balance_individual", cb_csv)
    reports_engine_routes.source_manager.save_file_from_path("ageing_non_corporate", ageing_csv)

    rule_payload = {
        "id": "no_barring_per_slot_rules",
        "title": "No Barring Dual Schema",
        "category": "No barring",
        "source_slot": "current_balance_individual",
        "source_slots": ["current_balance_individual", "ageing_non_corporate"],
        "filters_logic": "AND",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "individual", "conjunction": "AND", "group": 1, "slot": "current_balance_individual"},
            {"column": "CREDIT_POLICY", "operator": "equals", "value": "No Barring", "conjunction": "AND", "group": 1, "slot": "current_balance_individual"},
            {"column": "AGEING_STATUS", "operator": "equals", "value": "Active-NoBar", "conjunction": "AND", "group": 1, "slot": "ageing_non_corporate"},
        ],
    }
    save_resp = client.post(
        "/reports-engine/rules/save",
        data=json.dumps(rule_payload),
        content_type="application/json",
    )
    assert save_resp.status_code == 200
    saved_filters = save_resp.get_json()["rule"]["filters"]
    assert saved_filters[0]["slot"] == "current_balance_individual"
    assert saved_filters[2]["slot"] == "ageing_non_corporate"

    prev_resp = client.post(
        "/reports-engine/rules/preview",
        data=json.dumps(rule_payload),
        content_type="application/json",
    )
    assert prev_resp.status_code == 200
    prev_json = prev_resp.get_json()
    assert prev_json["matched_rows"] == 2
    assert {r["MSISDN"] for r in prev_json["sample_rows"]} == {"8801810000001", "8801820000001"}

    table_resp = client.get("/reports-engine/api/table/no_barring_per_slot_rules")
    assert table_resp.status_code == 200
    assert table_resp.get_json()["total_rows"] == 2


def test_inspect_balanced_sampling_and_missing_slot_status(client, tmp_path):
    """Inspecting 2 slots never lets a big 1st file hide the 2nd file, and reports missing_slots cleanly."""
    import web.routes.reports_engine as reports_engine_routes

    big_cb = tmp_path / "CB_Big.csv"
    small_ageing = tmp_path / "Ageing_Small.csv"

    # 30 rows in file 1 (exceeds default 20-row head preview if naive)
    pd.DataFrame({
        "MSISDN": [f"88018100000{i:02d}" for i in range(30)],
        "CB_COL": ["cb_val"] * 30,
    }).to_csv(big_cb, index=False)

    pd.DataFrame({
        "MSISDN": ["8801899999991", "8801899999992"],
        "AGEING_ONLY_COL": ["age_val_1", "age_val_2"],
    }).to_csv(small_ageing, index=False)

    reports_engine_routes.source_manager.save_file_from_path("current_balance_individual", big_cb)

    # First check when 2nd slot is still missing
    r1 = client.get("/reports-engine/rules/inspect-slot/current_balance_individual?slots=current_balance_individual,ageing_non_corporate")
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["missing_slots"] == ["ageing_non_corporate"]

    # Upload 2nd slot file, then re-inspect combined
    reports_engine_routes.source_manager.save_file_from_path("ageing_non_corporate", small_ageing)
    r2 = client.get("/reports-engine/rules/inspect-slot/current_balance_individual?slots=current_balance_individual,ageing_non_corporate")
    assert r2.status_code == 200
    d2 = r2.get_json()
    assert d2["missing_slots"] == []
    col_names = {c["name"] for c in d2["columns"]}
    assert {"CB_COL", "AGEING_ONLY_COL"}.issubset(col_names)
    # Verify balanced preview rows include rows from the 2nd file as well
    assert any(row.get("AGEING_ONLY_COL") == "age_val_1" for row in d2["preview_rows"])


def test_chunked_download_msisdn_filter_and_batch_generate(client, tmp_path):
    """Test chunked download (parts splitting + zip), custom MSISDN filtering, column selection, and batch generation."""
    import zipfile
    import io
    import web.routes.reports_engine as reports_engine_routes
    from core.rule_engine import extract_filter_msisdns, normalize_msisdn_variants

    # 1. Test MSISDN extraction & normalization
    variants = normalize_msisdn_variants("01812345678")
    assert "8801812345678" in variants
    assert "01812345678" in variants
    assert "1812345678" in variants

    extracted_txt = extract_filter_msisdns(text_content="8801812345678\n01899998888, 01877776666")
    assert "01812345678" in extracted_txt
    assert "8801899998888" in extracted_txt

    # 2. Setup source dataset with 25 rows in prebar slot
    prebar_csv = tmp_path / "Prebar_Chunk_Test.csv"
    data_rows = []
    for i in range(25):
        data_rows.append({
            "MSISDN": f"88018100000{i:02d}",
            "CUSTOMER_TYPE": None,  # matches prebar_null_to_ind filter (customer_type is_null)
            "ACCOUNT_NO": f"ACC_{i}",
            "LIMIT": (i + 1) * 100,
            "Customer Class": "Individual",
        })
    pd.DataFrame(data_rows).to_csv(prebar_csv, index=False)
    reports_engine_routes.source_manager.save_file_from_path("prebar", prebar_csv)

    # 3. Test Rule Columns endpoint
    r_cols = client.get("/reports-engine/api/rule-columns/prebar_null_to_ind")
    assert r_cols.status_code == 200
    d_cols = r_cols.get_json()
    assert d_cols["success"] is True
    assert "MSISDN" in d_cols["columns"]
    assert "CUSTOMER_TYPE" in d_cols["columns"]

    # 4. Test Single Rule Generate with Chunking (chunk_size=10 on 25 rows -> 3 parts)
    gen_resp = client.post(
        "/reports-engine/api/generate/prebar_null_to_ind",
        data={
            "format": "csv",
            "chunk_size": "10",
        }
    )
    assert gen_resp.status_code == 200
    g_json = gen_resp.get_json()
    assert g_json["success"] is True
    assert g_json["is_chunked"] is True
    assert g_json["parts_count"] == 3
    assert len(g_json["parts"]) == 3
    assert g_json["parts"][0]["rows"] == 10
    assert g_json["parts"][1]["rows"] == 10
    assert g_json["parts"][2]["rows"] == 5

    # Verify all_parts.zip was created and contains the 3 part files
    zip_path = reports_engine_routes.OUTPUT_DIR / g_json["filename"]
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path, "r") as z:
        names = z.namelist()
        assert len(names) == 3

    # 5. Test Generate with Custom MSISDN filter (execution option)
    filter_msisdn = "01810000002"  # Matches 8801810000002
    gen_filtered = client.post(
        "/reports-engine/api/generate/prebar_null_to_ind",
        data={
            "format": "csv",
            "pasted_msisdns": filter_msisdn,
        }
    )
    assert gen_filtered.status_code == 200
    f_json = gen_filtered.get_json()
    assert f_json["success"] is True
    assert f_json["row_count"] == 1
    # Output columns come from the saved rule, never from the runtime request
    out_file = reports_engine_routes.OUTPUT_DIR / f_json["filename"]
    out_df = pd.read_csv(out_file)
    assert list(out_df.columns) == ["MSISDN", "TAXING Model", "Account SUB Type", "Customer Class"]
    assert str(out_df["MSISDN"].iloc[0]).strip().endswith("10000002")
    assert out_df["TAXING Model"].iloc[0] == "Robi Standard CPS"
    assert out_df["Account SUB Type"].iloc[0] == "Individual"

    # 5b. Runtime semantic overrides (selected_columns etc.) are rejected with HTTP 400
    override_resp = client.post(
        "/reports-engine/api/generate/prebar_null_to_ind",
        data={
            "format": "csv",
            "pasted_msisdns": filter_msisdn,
            "selected_columns": json.dumps(["MSISDN", "LIMIT"]),
        }
    )
    assert override_resp.status_code == 400
    assert "not allowed" in override_resp.get_json()["error"].lower()

    # 6. Test Batch Generate endpoint
    batch_resp = client.post(
        "/reports-engine/api/batch-generate",
        data={
            "rule_ids": json.dumps(["prebar_null_to_ind", "prebar_null_account"]),
            "format": "csv",
        }
    )
    assert batch_resp.status_code == 200
    b_json = batch_resp.get_json()
    assert b_json["success"] is True
    assert b_json["generated_count"] >= 1
    batch_file = reports_engine_routes.OUTPUT_DIR / b_json["filename"]
    assert batch_file.exists()


def test_template_matching_vlookup_and_duplicate_rule(client, tmp_path):
    """Test custom Excel template matching (VLOOKUP & filter), column mappings, and rule duplication."""
    import io
    import web.routes.reports_engine as reports_engine_routes
    from core.rule_engine import match_template_and_report

    # 1. Test duplicate_rule
    dup_resp = client.post("/reports-engine/rules/duplicate/prebar_null_to_ind")
    assert dup_resp.status_code == 302
    rules = reports_engine_routes.rule_manager.load_rules()
    duplicated = [r for r in rules if "prebar_null_to_ind_copy_" in r["id"]]
    assert len(duplicated) == 1
    dup_rule = duplicated[0]
    assert "Copy of" in dup_rule["title"]
    assert dup_rule["filters"][0]["column"] == "customer_type"
    assert dup_rule["filters"][0]["operator"] == "is_null"

    # 2. Test match_template_and_report (VLOOKUP & filter)
    tpl_df = pd.DataFrame({
        "MSISDN": ["01810000001", "01810000002", "01899999999"],
        "COMPANY_NAME": ["Alpha Corp", "Beta LLC", "Gamma Inc"],
    })
    rep_df = pd.DataFrame({
        "MSISDN": ["8801810000001", "8801810000002", "8801810000003"],
        "LIMIT": [15000, 25000, 35000],
        "STATUS": ["Active", "Barred", "Active"],
    })

    # Mode: filter_only (filters report to matching template numbers)
    f_res = match_template_and_report(tpl_df, rep_df, mode="filter_only")
    assert len(f_res) == 2
    assert set(f_res["LIMIT"]) == {15000, 25000}

    # Mode: vlookup_merge (keeps all 3 template rows, pulls LIMIT and STATUS from report)
    v_res = match_template_and_report(tpl_df, rep_df, mode="vlookup_merge", merge_columns=["LIMIT"])
    assert len(v_res) == 3
    assert list(v_res["COMPANY_NAME"]) == ["Alpha Corp", "Beta LLC", "Gamma Inc"]
    assert v_res["LIMIT"].iloc[0] == 15000
    assert v_res["LIMIT"].iloc[1] == 25000
    assert pd.isna(v_res["LIMIT"].iloc[2])  # Gamma Inc had no match in report

    # 3. Test template inspection API
    csv_bytes = io.BytesIO(b"MSISDN,COMPANY_NAME,KAM_NAME\n01812345678,Acme,John Doe\n")
    insp_resp = client.post(
        "/reports-engine/api/template-inspect",
        data={"template_file": (csv_bytes, "Template_Test.csv")},
        content_type="multipart/form-data"
    )
    assert insp_resp.status_code == 200
    insp_json = insp_resp.get_json()
    assert insp_json["success"] is True
    assert insp_json["detected_key"] == "MSISDN"
    assert "COMPANY_NAME" in insp_json["columns"]

    # Clean up duplicated rule
    reports_engine_routes.rule_manager.delete_rule(dup_rule["id"])


def test_bulk_format_upload_and_batch_generate(client, tmp_path):
    """Test bulk format Excel upload and batch report generation with template filtering."""
    import io
    import json
    import pandas as pd
    import web.routes.reports_engine as reports_engine_routes

    # Setup source file for prebar slot
    src_csv = tmp_path / "Prebar_Bulk_Source.csv"
    pd.DataFrame({
        "MSISDN": ["8801811111111", "8801822222222", "8801833333333", "8801844444444"],
        "CUSTOMER_TYPE": ["individual", "individual", "corporate", "individual"],
        "STATUS": ["Active", "Active", "Active", "Barred"],
    }).to_csv(src_csv, index=False)
    reports_engine_routes.source_manager.save_file_from_path("prebar", src_csv)

    # Prepare bulk Excel format with 2 target numbers
    bulk_df = pd.DataFrame({
        "MSISDN": ["8801811111111", "8801833333333"],
        "REMARKS": ["Priority 1", "Priority 2"]
    })
    buf = io.BytesIO()
    bulk_df.to_excel(buf, index=False)
    buf.seek(0)

    # Call batch generate with bulk format file
    res = client.post(
        "/reports-engine/api/batch-generate",
        data={
            "rule_ids": json.dumps(["prebar_null_account"]),
            "format": "csv",
            "bulk_format_file": (buf, "Bulk_Targets.xlsx"),
            "template_mode": "filter_only",
            "chunk_size": "500",
        },
        content_type="multipart/form-data"
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["generated_count"] >= 1
    assert "zip" in data["filename"].lower()

    # Clean up created file
    out_file = reports_engine_routes.OUTPUT_DIR / data["filename"]
    if out_file.exists():
        out_file.unlink()





