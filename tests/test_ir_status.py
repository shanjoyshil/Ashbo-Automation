"""Tests for standalone IR Status workspace, Current Balance upload, and field mapping."""

import io
import json

import openpyxl
import pandas as pd
import pytest

from web.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("processes.ir_unbill.service.DATABASE_DIR", tmp_path / "database")
    monkeypatch.setattr("processes.ir_unbill.service.SOURCES_DIR", tmp_path / "sources")
    monkeypatch.setattr("processes.ir_unbill.service.MANIFEST_FILE", tmp_path / "manifest.json")
    monkeypatch.setattr("processes.ir_status.service.IR_STATUS_DIR", tmp_path / "ir_status")
    monkeypatch.setattr("web.routes.ir_status.DATABASE_DIR", tmp_path / "database")

    db_dir = tmp_path / "database"
    db_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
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
        ]
    ).to_excel(db_dir / "Database.xlsx", index=False)

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def _csv_bytes():
    return (
        "MSISDN,IR Service Status,ACCT_CUR_BALANCE,UNBILLED_AMOUNT,CREDIT_EXPOSURE,CREDIT_LIMIT,DEPOSIT\n"
        "01844221919,Bar,1507.0575,200.5,1707.5575,7000,500\n"
        "8801777796811,Active,25,0,25,5000,0\n"
    ).encode("utf-8")


def test_ir_status_nav_immediately_after_ir_unbill(client):
    html = client.get("/ir-status").get_data(as_text=True)
    sidebar = html[html.index('class="app-sidebar"') : html.index("</aside>")]
    unbill_pos = sidebar.index(">IR Unbill<")
    status_pos = sidebar.index(">IR Status<")
    assert unbill_pos < status_pos
    # Ensure no other IR-section nav item sits between IR Unbill and IR Status.
    between = sidebar[unbill_pos + len(">IR Unbill<") : status_pos]
    assert "nav-link-text" in between  # only closing/opening markup of the next item
    assert "IR Status" in sidebar
    assert 'href="/ir-status"' in sidebar


def test_ir_status_default_mapping_config(client):
    res = client.get("/ir-status/api/config")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    fields = {f["key"]: f for f in data["fields"]}
    assert len(fields) == 19
    for key in (
        "ir_service_status",
        "current_balance",
        "ir_unbilled",
        "credit_exposure",
        "initial_credit_limit",
        "deposit_amount",
    ):
        assert fields[key]["source"] == "current_balance"
    for key in ("msisdn", "company_name", "card_no", "expiry", "bank", "card_status"):
        assert fields[key]["source"] == "database"
    assert "MSISDN" in data["database_columns"]
    # Columns that are supplied manually by the team default to the Manual source.
    manual_defaults = {
        "hlr_status": "Active",
        "cbs_status": "Active",
        "ir_data_plan": "RoamData_weekly_4GB+30min_tk1399_CP",
        "write_off_amount": "N/A",
        "open_invoices": "0",
        "barring_reason": "N/A",
    }
    for key, expected in manual_defaults.items():
        assert fields[key]["source"] == "manual"
        assert fields[key]["column"] == ""
        assert fields[key]["manual_value"] == expected
    assert fields["total_credit_limit"]["source"] != "manual"
    assert any(source["key"] == "manual" for source in data["sources"])


def test_upload_current_balance_csv_and_merged_lookup(client):
    res = client.post(
        "/ir-status/upload-current-balance",
        data={"file": (io.BytesIO(_csv_bytes()), "Current_Balance.csv")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["meta"]["unique_count"] == 2
    assert body["meta"]["original_filename"] == "Current_Balance.csv"
    assert "ACCT_CUR_BALANCE" in body["meta"]["columns"]

    # New standalone lookup merges Database identity/card fields and Current Balance fields.
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919")
    assert lookup.status_code == 200
    data = lookup.get_json()
    assert data["found"] is True
    assert data["msisdn"] == "8801844221919"
    assert data["company_name"] == "SQUARE PHARMACUETICALS LTD"
    assert data["bank"] == "CITY"
    assert data["card_no"] == "********43794"
    assert data["ir_service_status"] == "Bar"
    assert data["current_balance"] == "1507.0575"
    assert data["ir_unbilled"] == "200.5"
    assert data["credit_exposure"] == "1707.5575"
    assert data["initial_credit_limit"] == "7000"
    assert data["deposit_amount"] == "500"

    # Legacy Database API remains compatible and uses the same merged result.
    legacy = client.get("/database/api/lookup-msisdn?msisdn=01844221919")
    assert legacy.status_code == 200
    legacy_data = legacy.get_json()
    assert legacy_data["found"] is True
    assert legacy_data["current_balance"] == "1507.0575"
    assert legacy_data["card_no"] == "********43794"

    # Config payload now exposes uploaded Current Balance columns.
    cfg = client.get("/ir-status/api/config").get_json()
    assert "ACCT_CUR_BALANCE" in cfg["current_balance_columns"]
    fields = {f["key"]: f for f in cfg["fields"]}
    assert fields["current_balance"]["column"] == "ACCT_CUR_BALANCE"
    assert fields["ir_service_status"]["column"] == "IR Service Status"


def test_derived_initial_credit_limit_from_total_minus_deposit(client):
    """Real Current Balance extracts expose TOTAL_CREDIT_LIMIT + DEPOSIT_AMOUNT.

    Initial Credit Limit must auto-derive as Total - Deposit and Total Credit Limit
    must stay Initial + Deposit, unless the user explicitly maps another column.
    """
    from processes.ir_status.service import DERIVED_INITIAL_CREDIT_LIMIT

    csv_data = (
        "SL,MSISDN,CUSTOMER_NAME,CURRENT_BALANCE,DEPOSIT_AMOUNT,TOTAL_CREDIT_LIMIT,"
        "UNBILLED_AMOUNT,CREDIT_EXPOSURE,SUB_STATUS,BRAND\n"
        "1,01844221919,SQUARE PHARMA,1507.0575,5000.157,7000,200.5,1707.5575,Bar,Robi\n"
        "2,01777796811,BIN HABIB,0,0,300,0,0,Active,Airtel\n"
    ).encode("utf-8")
    res = client.post(
        "/ir-status/upload-current-balance",
        data={"file": (io.BytesIO(csv_data), "Currnet_Balance_Unbilled_Report.csv")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 200
    assert res.get_json()["success"] is True

    cfg = client.get("/ir-status/api/config").get_json()
    assert DERIVED_INITIAL_CREDIT_LIMIT in cfg["current_balance_columns"]
    fields = {f["key"]: f for f in cfg["fields"]}
    assert fields["ir_service_status"]["column"] == "SUB_STATUS"
    assert fields["current_balance"]["column"] == "CURRENT_BALANCE"
    assert fields["ir_unbilled"]["column"] == "UNBILLED_AMOUNT"
    assert fields["credit_exposure"]["column"] == "CREDIT_EXPOSURE"
    assert fields["initial_credit_limit"]["column"] == DERIVED_INITIAL_CREDIT_LIMIT
    assert fields["deposit_amount"]["column"] == "DEPOSIT_AMOUNT"

    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["found"] is True
    assert lookup["ir_service_status"] == "Bar"
    assert lookup["current_balance"] == "1507.0575"
    assert lookup["ir_unbilled"] == "200.5"
    assert lookup["credit_exposure"] == "1707.5575"
    assert lookup["deposit_amount"] == "5000.157"
    assert lookup["initial_credit_limit"] == "1999.843"
    assert lookup["total_credit_limit"] == "7000"

    lookup2 = client.get("/ir-status/api/lookup-msisdn?msisdn=01777796811").get_json()
    assert lookup2["initial_credit_limit"] == "300"
    assert lookup2["total_credit_limit"] == "300"
    assert lookup2["ir_service_status"] == "Active"

    # Explicitly mapping Initial Credit Limit to the raw TOTAL_CREDIT_LIMIT column works.
    saved = client.post(
        "/ir-status/api/config",
        json={"fields": [{"key": "initial_credit_limit", "source": "current_balance", "column": "TOTAL_CREDIT_LIMIT"}]},
    ).get_json()
    assert saved["success"] is True
    lookup_raw = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup_raw["initial_credit_limit"] == "7000"
    # Total is now Initial + Deposit because Total Credit Limit is not explicitly mapped.
    assert lookup_raw["total_credit_limit"] == "12000.157"

    # Explicitly mapping Total Credit Limit from Current Balance preserves the raw source.
    client.post(
        "/ir-status/api/config",
        json={"fields": [{"key": "total_credit_limit", "source": "current_balance", "column": "TOTAL_CREDIT_LIMIT"}]},
    )
    lookup_total = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup_total["total_credit_limit"] == "7000"


def test_save_and_persist_field_mapping_and_reset(client):
    client.post(
        "/ir-status/upload-current-balance",
        data={"file": (io.BytesIO(_csv_bytes()), "Current_Balance.csv")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )

    # Map Current Balance BDT to a different Current Balance column.
    res = client.post(
        "/ir-status/api/config",
        json={
            "fields": [
                {
                    "key": "current_balance",
                    "source": "current_balance",
                    "column": "UNBILLED_AMOUNT",
                },
                {
                    "key": "ir_service_status",
                    "source": "current_balance",
                    "column": "IR Service Status",
                },
            ]
        },
    )
    assert res.status_code == 200
    saved = res.get_json()
    assert saved["success"] is True
    fields = {f["key"]: f for f in saved["fields"]}
    assert fields["current_balance"]["column"] == "UNBILLED_AMOUNT"

    # Persisted across a fresh read/request.
    cfg = client.get("/ir-status/api/config").get_json()
    cfg_fields = {f["key"]: f for f in cfg["fields"]}
    assert cfg_fields["current_balance"]["column"] == "UNBILLED_AMOUNT"
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["current_balance"] == "200.5"

    # Mapping a field to Database works as configured.
    res = client.post(
        "/ir-status/api/config",
        json={
            "fields": {
                "current_balance": {"source": "database", "column": "Company Name"},
                "ir_service_status": {"source": "current_balance"},
            }
        },
    )
    assert res.get_json()["success"] is True
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["current_balance"] == "SQUARE PHARMACUETICALS LTD"

    # Reset restores defaults.
    reset = client.post("/ir-status/api/config/reset", json={})
    assert reset.get_json()["success"] is True
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["current_balance"] == "1507.0575"
    assert lookup["ir_service_status"] == "Bar"


def test_upload_excel_current_balance_and_delete(client):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(
        [
            "MSISDN",
            "IR Service Status",
            "Current Balance BDT",
            "IR Unbilled BDT",
            "Credit Exposure BDT",
            "Initial Credit Limit",
            "Deposit Amount",
        ]
    )
    ws.append(["1844221919", "Active", 120.75, 10, 130.75, 5000, 100])
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)

    res = client.post(
        "/ir-status/api/upload-current-balance",
        data={"file": (bio, "Current Balance.xlsx")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    assert res.get_json()["success"] is True

    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=8801844221919").get_json()
    assert lookup["current_balance"] == "120.75"
    assert lookup["ir_unbilled"] == "10"
    assert lookup["credit_exposure"] == "130.75"
    assert lookup["initial_credit_limit"] == "5000"
    assert lookup["deposit_amount"] == "100"

    # Existing per-request lookup without Current Balance falls back to defaults.
    deleted = client.post(
        "/ir-status/api/delete-current-balance",
        json={},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert deleted.status_code == 200
    assert deleted.get_json()["removed"] is True
    after = client.get("/ir-status/api/lookup-msisdn?msisdn=8801844221919").get_json()
    assert after["current_balance"] == "0"
    assert after["ir_service_status"] == "Active"


def test_upload_rejects_invalid_format(client):
    res = client.post(
        "/ir-status/upload-current-balance",
        data={"file": (io.BytesIO(b"bad"), "report.exe")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 400
    assert res.get_json()["success"] is False


def test_upload_rejects_report_without_valid_msisdn_column(client):
    csv_data = b"SL,Balance\n1,1500\n2,250\n"
    res = client.post(
        "/ir-status/upload-current-balance",
        data={"file": (io.BytesIO(csv_data), "not_a_current_balance.csv")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 400
    body = res.get_json()
    assert body["success"] is False
    assert "MSISDN" in body["error"]
    # Nothing should be stored from the rejected upload.
    cfg = client.get("/ir-status/api/config").get_json()
    assert cfg["current_balance_columns"] == []


def test_bulk_lookup_and_excel_export_with_mapping(client):
    client.post(
        "/ir-status/upload-current-balance",
        data={"file": (io.BytesIO(_csv_bytes()), "Current_Balance.csv")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    res = client.post(
        "/ir-status/api/lookup-msisdns",
        json={"msisdns": ["01844221919", "01844221919", "01777796811"]},
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["count"] == 2  # deduplicated
    by_msisdn = {r["msisdn"]: r for r in data["results"]}
    assert by_msisdn["8801844221919"]["current_balance"] == "1507.0575"
    assert by_msisdn["8801777796811"]["current_balance"] == "25"

    # Legacy bulk endpoint also returns merged values.
    legacy = client.post(
        "/database/api/lookup-msisdns", json={"msisdns": ["01844221919"]}
    ).get_json()
    assert legacy["results"][0]["current_balance"] == "1507.0575"

    export = client.post(
        "/ir-status/api/ir-status/download-bulk-excel",
        json={"items": data["results"]},
    )
    assert export.status_code == 200
    assert "application/vnd.openxmlformats" in export.content_type
    wb = openpyxl.load_workbook(io.BytesIO(export.data))
    ws = wb.active
    headers = [c.value for c in ws[1]]
    # M_IR Status template columns come first in template order.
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
    # Enabled fields missing from the template are appended automatically.
    assert headers[16:] == ["IR Service Status", "Barring Reason", "Card/Deduction Status"]
    # Template sample rows are cleared (header + 2 result rows only).
    assert ws.max_row == 3
    # Template header styling and borders are preserved.
    assert ws["A1"].fill.fgColor.rgb.endswith("A6A6A6")
    assert ws["A1"].font.bold is True
    assert ws["A1"].border.left.style == "thin"
    assert ws["A2"].border.left.style == "thin"

    row1 = [c.value for c in ws[2]]
    assert row1[headers.index("Name")] == "SQUARE PHARMACUETICALS LTD"
    assert row1[headers.index("IR CB")] == 1507.0575
    assert row1[headers.index("IR UB")] == 200.5
    assert row1[headers.index("Credit Exp.")] == 1707.5575
    assert row1[headers.index("IR LIMIT")] == 7000
    assert row1[headers.index("DEPOSIT")] == 500
    assert row1[headers.index("Bank")] == "CITY"
    assert row1[headers.index("IR Service Status")] == "Bar"
    row2 = [c.value for c in ws[3]]
    assert row2[headers.index("MSISDN")] == "8801777796811"


def test_ir_status_page_has_rules_button_compact_status_and_no_single_mode(client):
    html = client.get("/ir-status").get_data(as_text=True)
    # Rules button directly below header on the right side.
    assert 'id="btnIrStatusRules"' in html
    assert 'href="/ir-status/rules"' in html
    # Compact Database + Current Balance strip and inline upload form.
    assert 'id="irSourceStrip"' in html
    assert 'id="dbConnectionStatus"' in html
    assert 'id="cbUploadStatus"' in html
    assert 'id="currentBalanceUploadForm"' in html
    # Only Multiple MSISDN (bulk) mode remains.
    assert 'id="irBulkModeContainer"' in html
    assert "Multiple MSISDN Status Generator" in html
    assert "irSingleModeContainer" not in html
    assert "btnSubSingle" not in html
    assert "Single MSISDN" not in html
    assert "switchIrSubMode" not in html
    # Field mapping card moved off the main page to the Rules page.
    assert "irFieldMappingBody" not in html
    assert "fieldMappingCard" not in html


def test_ir_status_rules_page_has_toggles_template_upload_and_mapping(client):
    res = client.get("/ir-status/rules")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "IR Status Rules" in html
    assert "Download Template (M_IR Status)" in html
    assert 'id="templateUploadForm"' in html
    assert 'id="btnDownloadTemplate"' in html
    assert "M_IR Status.xlsx" in html
    assert "Built-in Default" in html
    # Every field has a one-click on/off switch (19 fields).
    assert html.count("field-enabled-toggle") == 19
    assert "toggleFieldEnabled('card_status', this.checked)" in html
    assert "toggleFieldEnabled('ir_service_status', this.checked)" in html
    # Source/column mapping table lives here.
    assert 'id="irFieldMappingCard"' in html
    assert 'id="irFieldMappingBody"' in html
    for label in (
        "IR Service Status",
        "Current Balance BDT",
        "IR Unbilled BDT",
        "Credit Exposure BDT",
        "Initial Credit Limit",
        "Deposit Amount",
        "Card/Deduction Status",
        "Total Credit Limit (SD+ Initial Limit)",
    ):
        assert label in html
    assert 'id="btnBackToIrStatus"' in html
    # Manual source option and manual value inputs are available on every field.
    assert html.count("Manual (fixed value)</option>") == 19
    assert html.count('class="form-control form-control-sm manual-value-input"') == 19
    assert 'id="manual_hlr_status"' in html
    assert 'id="manual_card_status"' in html
    assert "Manual Value" in html


def test_manual_source_fields_editable_persisted_and_used_in_lookup_and_export(client):
    cfg = client.get("/ir-status/api/config").get_json()
    fields = {f["key"]: f for f in cfg["fields"]}
    assert fields["hlr_status"]["source"] == "manual"
    assert fields["hlr_status"]["manual_value"] == "Active"
    assert fields["write_off_amount"]["source"] == "manual"

    manual_values = {
        "hlr_status": "Manual HLR",
        "cbs_status": "Manual CBS",
        "ir_data_plan": "Custom IR Pack",
        "write_off_amount": "125.5",
        "open_invoices": "3",
        "barring_reason": "Manual Barring",
    }
    res = client.post(
        "/ir-status/api/config",
        json={
            "fields": [
                {"key": key, "source": "manual", "manual_value": value}
                for key, value in manual_values.items()
            ]
        },
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    saved_fields = {f["key"]: f for f in body["fields"]}
    for key, expected in manual_values.items():
        assert saved_fields[key]["source"] == "manual"
        assert saved_fields[key]["manual_value"] == expected
        assert saved_fields[key]["column"] == ""

    # Persisted across a fresh request.
    cfg = client.get("/ir-status/api/config").get_json()
    cfg_fields = {f["key"]: f for f in cfg["fields"]}
    for key, expected in manual_values.items():
        assert cfg_fields[key]["source"] == "manual"
        assert cfg_fields[key]["manual_value"] == expected

    # Lookup uses the configured manual values.
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["found"] is True
    for key, expected in manual_values.items():
        assert lookup[key] == expected
        assert lookup["field_mapping"][key]["source"] == "manual"

    # Excel export in the template includes the manual values.
    export = client.post(
        "/ir-status/api/ir-status/download-bulk-excel",
        json={"items": [lookup]},
    )
    assert export.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(export.data)).active
    headers = [c.value for c in ws[1]]
    row = [c.value for c in ws[2]]
    assert row[headers.index("HLR Status")] == "Manual HLR"
    assert row[headers.index("CBS Status")] == "Manual CBS"
    assert row[headers.index("IR Pack")] == "Custom IR Pack"
    assert row[headers.index("Write Off")] == 125.5
    assert row[headers.index("No. of Open Invoices")] == 3
    assert row[headers.index("Barring Reason")] == "Manual Barring"

    # A manual Total Credit Limit is not overwritten by the auto formula.
    res = client.post(
        "/ir-status/api/config",
        json={"fields": [{"key": "total_credit_limit", "source": "manual", "manual_value": "9999"}]},
    )
    assert res.get_json()["success"] is True
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["total_credit_limit"] == "9999"

    # A Database-sourced field can be switched to Manual and back without losing its column.
    res = client.post(
        "/ir-status/api/config",
        json={"fields": [{"key": "card_status", "source": "manual", "manual_value": "Blocked"}]},
    )
    fields = {f["key"]: f for f in res.get_json()["fields"]}
    assert fields["card_status"]["source"] == "manual"
    assert fields["card_status"]["manual_value"] == "Blocked"
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["card_status"] == "Blocked"

    res = client.post(
        "/ir-status/api/config",
        json={"fields": [{"key": "card_status", "source": "database"}]},
    )
    fields = {f["key"]: f for f in res.get_json()["fields"]}
    assert fields["card_status"]["source"] == "database"
    assert fields["card_status"]["column"] == "Card/Deduction Status"
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["card_status"] != "Blocked"

    # Reset restores the default Manual source/values.
    reset = client.post("/ir-status/api/config/reset", json={})
    assert reset.get_json()["success"] is True
    fields = {f["key"]: f for f in reset.get_json()["fields"]}
    assert fields["hlr_status"]["source"] == "manual"
    assert fields["hlr_status"]["manual_value"] == "Active"
    assert fields["total_credit_limit"]["source"] != "manual"
    lookup = client.get("/ir-status/api/lookup-msisdn?msisdn=01844221919").get_json()
    assert lookup["hlr_status"] == "Active"
    assert lookup["barring_reason"] == "N/A"


def test_old_config_with_blank_database_manual_fields_migrates_to_manual(client, tmp_path):
    """Existing saved configs keep working; manual-only fields move from Database to Manual."""
    old_config = {
        "version": 1,
        "updated_at": "2026-01-01T00:00:00",
        "fields": {
            "hlr_status": {
                "source": "database",
                "column": "",
                "database_column": "",
                "current_balance_column": "",
                "default": "Active",
                "enabled": True,
            },
            "write_off_amount": {
                "source": "database",
                "column": "",
                "database_column": "",
                "current_balance_column": "",
                "default": "N/A",
                "enabled": True,
            },
            "bank": {
                "source": "database",
                "column": "BANK",
                "database_column": "BANK",
                "current_balance_column": "",
                "default": "N/A",
                "enabled": True,
            },
        },
    }
    config_dir = tmp_path / "ir_status"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "field_mapping.json").write_text(
        json.dumps(old_config), encoding="utf-8"
    )

    cfg = client.get("/ir-status/api/config").get_json()
    fields = {f["key"]: f for f in cfg["fields"]}
    assert fields["hlr_status"]["source"] == "manual"
    assert fields["hlr_status"]["manual_value"] == "Active"
    assert fields["hlr_status"]["column"] == ""
    assert fields["write_off_amount"]["source"] == "manual"
    assert fields["bank"]["source"] == "database"
    assert fields["bank"]["column"] == "BANK"


def test_toggle_field_enabled_persists_and_changes_output_and_export(client):
    # Default: all fields enabled.
    cfg = client.get("/ir-status/api/config").get_json()
    assert all(f["enabled"] for f in cfg["fields"])
    assert any(c["key"] == "card_status" for c in cfg["output_columns"])

    res = client.post(
        "/ir-status/api/fields/toggle",
        json={"key": "card_status", "enabled": False},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    fields = {f["key"]: f for f in body["fields"]}
    assert fields["card_status"]["enabled"] is False
    assert fields["card_status"]["source"] == "database"  # mapping preserved

    # Persisted across a fresh request and excluded from output columns.
    cfg = client.get("/ir-status/api/config").get_json()
    cfg_fields = {f["key"]: f for f in cfg["fields"]}
    assert cfg_fields["card_status"]["enabled"] is False
    assert all(c["key"] != "card_status" for c in cfg["output_columns"])

    # Export excludes the disabled field's column (template column removed/not appended).
    export = client.post(
        "/ir-status/api/ir-status/download-bulk-excel",
        json={"items": [{"msisdn": "8801844221919", "card_status": "Active", "company_name": "TEST"}]},
    )
    assert export.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(export.data)).active
    headers = [c.value for c in ws[1]]
    assert "Card/Deduction Status" not in headers
    assert "IR Service Status" in headers  # still enabled
    assert len(headers) == 18

    # One-click re-enable restores the appended column.
    res = client.post(
        "/ir-status/api/fields/toggle",
        json={"key": "card_status", "enabled": True},
    )
    assert res.get_json()["success"] is True
    cfg = client.get("/ir-status/api/config").get_json()
    cfg_fields = {f["key"]: f for f in cfg["fields"]}
    assert cfg_fields["card_status"]["enabled"] is True
    assert any(c["key"] == "card_status" for c in cfg["output_columns"])

    # Disabling a field that exists in the template removes that template column.
    res = client.post(
        "/ir-status/api/fields/toggle",
        json={"key": "bank", "enabled": False},
    )
    assert res.get_json()["success"] is True
    export = client.post(
        "/ir-status/api/ir-status/download-bulk-excel",
        json={"items": [{"msisdn": "8801844221919", "bank": "SCB"}]},
    )
    ws = openpyxl.load_workbook(io.BytesIO(export.data)).active
    headers = [c.value for c in ws[1]]
    assert "Bank" not in headers
    assert len(headers) == 18

    # Invalid field key is rejected.
    bad = client.post("/ir-status/api/fields/toggle", json={"key": "unknown_field", "enabled": False})
    assert bad.status_code == 400
    assert bad.get_json()["success"] is False


def test_template_upload_download_delete_and_export_uses_uploaded_template(client):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Custom Status"
    ws.append(["MSISDN", "Name", "IR CB", "Card No"])
    ws.append(["sample", "sample", 1, "sample"])
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)

    res = client.post(
        "/ir-status/template/upload",
        data={"file": (bio, "Custom M_IR Status.xlsx")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["meta"]["original_filename"] == "Custom M_IR Status.xlsx"
    assert body["meta"]["columns"] == ["MSISDN", "Name", "IR CB", "Card No"]

    cfg = client.get("/ir-status/api/config").get_json()
    assert cfg["template"]["is_default"] is False
    assert cfg["template"]["original_filename"] == "Custom M_IR Status.xlsx"
    assert [c["header"] for c in cfg["template"]["column_map"][:4]] == [
        "MSISDN",
        "Name",
        "IR CB",
        "Card No",
    ]
    # Template columns first, then enabled fields not present in the template.
    out = [c["key"] for c in cfg["output_columns"]]
    assert out[:4] == ["msisdn", "company_name", "current_balance", "card_no"]
    assert "bank" in out and "card_status" in out

    # Download returns the uploaded template file.
    dl = client.get("/ir-status/template/download")
    assert dl.status_code == 200
    dl_wb = openpyxl.load_workbook(io.BytesIO(dl.data))
    assert dl_wb.active.title == "Custom Status"
    assert [c.value for c in dl_wb.active[1]] == ["MSISDN", "Name", "IR CB", "Card No"]

    # Excel export fills the uploaded template layout (sample row cleared).
    export = client.post(
        "/ir-status/api/ir-status/download-bulk-excel",
        json={
            "items": [
                {
                    "msisdn": "8801844221919",
                    "company_name": "SQUARE",
                    "current_balance": "1507.0575",
                    "card_no_display": "**** 3794",
                    "bank": "CITY",
                }
            ]
        },
    )
    assert export.status_code == 200
    ws_out = openpyxl.load_workbook(io.BytesIO(export.data)).active
    assert ws_out.title == "Custom Status"
    headers = [c.value for c in ws_out[1]]
    assert headers[:4] == ["MSISDN", "Name", "IR CB", "Card No"]
    assert "Bank" in headers
    assert ws_out.max_row == 2
    row = [c.value for c in ws_out[2]]
    assert row[0] == "8801844221919"
    assert row[1] == "SQUARE"
    assert row[2] == 1507.0575
    assert row[3] == "**** 3794"
    assert row[headers.index("Bank")] == "CITY"

    # Delete reverts to the built-in M_IR Status template.
    deleted = client.post(
        "/ir-status/api/template/delete",
        json={},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert deleted.status_code == 200
    assert deleted.get_json()["removed"] is True
    cfg = client.get("/ir-status/api/config").get_json()
    assert cfg["template"]["is_default"] is True
    assert cfg["template"]["original_filename"] == "M_IR Status.xlsx"
    export_default = client.post(
        "/ir-status/api/ir-status/download-bulk-excel",
        json={"items": [{"msisdn": "8801844221919"}]},
    )
    ws_default = openpyxl.load_workbook(io.BytesIO(export_default.data)).active
    headers_default = [c.value for c in ws_default[1]]
    assert headers_default[:16] == [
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


def test_template_upload_rejects_invalid_files(client):
    res = client.post(
        "/ir-status/template/upload",
        data={"file": (io.BytesIO(b"bad"), "template.exe")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 400
    assert res.get_json()["success"] is False

    # A workbook with no recognizable IR Status header is rejected.
    wb = openpyxl.Workbook()
    wb.active.append(["Foo", "Bar", "Baz"])
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    res = client.post(
        "/ir-status/template/upload",
        data={"file": (bio, "bad_template.xlsx")},
        content_type="multipart/form-data",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res.status_code == 400
    body = res.get_json()
    assert body["success"] is False
    assert "header" in body["error"].lower()
    cfg = client.get("/ir-status/api/config").get_json()
    assert cfg["template"]["is_default"] is True
