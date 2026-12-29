from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook, load_workbook

from core.models import Email
from processes.payment.payment_report import parse_report_range, summarize_payment_attachment, write_payment_report
from processes.payment.payment_report_rules import matches_payment_report_email, save_payment_report_rules


def test_payment_report_range_uses_dhaka_time_and_accepts_single_instant():
    start, end = parse_report_range("2026-03-14T00:00", "2026-03-14T00:00")
    assert start.isoformat() == "2026-03-14T00:00:00+06:00"
    assert end == start

    aware_start, aware_end = parse_report_range(
        "2026-03-13T18:00:00+00:00",
        "2026-03-14T17:59:00+00:00",
    )
    assert aware_start.isoformat() == "2026-03-14T00:00:00+06:00"
    assert aware_end.isoformat() == "2026-03-14T23:59:00+06:00"


def test_payment_report_range_rejects_invalid_or_excessive_ranges():
    import pytest

    with pytest.raises(ValueError, match="after From"):
        parse_report_range("2026-03-14T12:00", "2026-03-14T11:59")
    with pytest.raises(ValueError, match="cannot exceed 366 days"):
        parse_report_range("2025-01-01T00:00", "2026-01-03T00:00")
    with pytest.raises(ValueError, match="valid From and To"):
        parse_report_range("not-a-date", "2026-03-14T23:59")


def _source_workbook_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "RIRSBILL"
    worksheet.append([
        "MSISDN", "Account Type", "Payment Method", "Payment Amount", "Remarks",
        "Reason Code", "Bank Name", "Bank Branch Name", "Card Holder Name",
        "Card Type", "Credit Card Number", "Check Number", "Check Date", "Account Holder Name",
    ])
    worksheet.append(["8801812345678", "Roaming", 2001, 9009.88, None, "Auth_1", "HSBC", "CITYCR", "", "Credit Card", "", 1, 20261228, ""])
    worksheet.append(["8801812345679", "Roaming", 2001, 4608.20, None, "Auth_2", "HSBC", "CITYCR", "", "Credit Card", "", 2, 20261228, ""])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_payment_report_rules_require_matching_bank_file_subject_and_current_body():
    rules = {"include_keywords": ["bank file"], "exclude_keywords": ["internal use"]}
    body_match = Email("1", "Bank File_RIRSBILL_20260312", "RIRSBILL_20260312 attached", "ops@example.com")
    subject_match = Email("2", "Bank File_Radiant_Distributions_20260311", "Radiant_Distributions_20260311.csv summary", "ops@example.com")
    unrelated_subject = Email("3", "Re: Bank File_RIRSBILL_20260312", "RIRSBILL_20260312", "ops@example.com")
    chain_only_match = Email(
        "4",
        "Bank File_RIRSBILL_20260312",
        "Please review.\n-----Original Message-----\nRIRSBILL_20260312",
        "ops@example.com",
    )
    excluded = Email("5", "Bank File_RIRSBILL_20260312", "RIRSBILL_20260312 — internal use", "ops@example.com")

    assert matches_payment_report_email(body_match, rules)
    assert matches_payment_report_email(subject_match, rules)
    assert not matches_payment_report_email(unrelated_subject, rules)
    assert not matches_payment_report_email(chain_only_match, rules)
    assert not matches_payment_report_email(excluded, rules)
    assert matches_payment_report_email(body_match, {"include_keywords": [], "exclude_keywords": []})


def test_payment_report_rule_lists_are_sanitized_and_deduplicated(tmp_path, monkeypatch):
    from processes.payment import payment_report_rules

    monkeypatch.setattr(payment_report_rules, "RULES_FILE", tmp_path / "payment_report_rules.json")
    saved = save_payment_report_rules({
        "include_keywords": [" Bank File ", "bank   file", "RIRSBILL"],
        "exclude_keywords": ["internal"],
    })

    assert saved == {"include_keywords": ["Bank File", "RIRSBILL"], "exclude_keywords": ["internal"]}


def _summary_workbook_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Summary Sheet"
    worksheet.append(["Summary Sheet"])
    worksheet.append(["For the date of Mar 14, 2026"])
    worksheet.append(["Bank File Name", "Records", "Amount (BDT)"])
    worksheet.append(["Radiant_Distributions_20260311.csv", 771, 356560.00])
    worksheet.append(["Total", 771, 356560.00])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_summary_sheet_attachment_extracts_and_exports_expected_fields(tmp_path):
    from processes.payment.payment_report import summarize_payment_attachment

    summary = summarize_payment_attachment("Radiant_Distributions_Summary.xlsx", _summary_workbook_bytes())
    assert summary["summary_sheet"] is True
    assert len(summary["summary_rows"]) == 1
    assert summary["summary_rows"][0]["filename"] == "Radiant_Distributions_20260311.csv"
    assert summary["summary_rows"][0]["records"] == 771
    assert str(summary["summary_rows"][0]["amount"]) == "356560"

    output = write_payment_report([summary], "2026-03-14T00:00", "2026-03-14T23:59", tmp_path / "summary.xlsx")
    workbook = load_workbook(output, data_only=False)
    worksheet = workbook["Summary Sheet"]
    assert worksheet["A2"].value == "For the date of Mar 14, 2026"
    assert [worksheet.cell(4, column).value for column in range(1, 5)] == ["Sl", "Bank File Name", "Records", "Amount (BDT)"]
    assert [worksheet.cell(5, column).value for column in range(1, 5)] == [1, "Radiant_Distributions_20260311.csv", 771, 356560.0]
    assert worksheet["C6"].value == "=SUM(C5:C5)"
    assert worksheet["D6"].value == "=SUM(D5:D5)"

    detail = summarize_payment_attachment("RIRSBILL_20261228_01.xlsx", _source_workbook_bytes())
    detail.update({"received_time": datetime(2026, 3, 14, 9, 0), "payment_ref": "OPS"})
    mixed_output = write_payment_report(
        [summary, detail],
        "2026-03-14T00:00",
        "2026-03-14T23:59",
        tmp_path / "mixed.xlsx",
    )
    mixed_workbook = load_workbook(mixed_output, data_only=True)
    assert mixed_workbook.sheetnames == ["Summary Sheet", "Sheet1"]
    assert mixed_workbook["Sheet1"].cell(6, 4).value == 2


def test_payment_report_extracts_current_body_detail_row_and_ignores_quoted_chain():
    from processes.payment.payment_report import _email_body_detail

    body = (
        "Payment summary\n"
        "11-03-26\tERM MD. ATIQUR RAHMAN\t91770611418317\tPetroleum Transmission Company PLC-2"
        "\t8221.31\tRobi AIR TIME\t2880839\t11-03-26\tJANATA BANK\t11-03-26\tEBL\t12-03-26\n"
        "-----Original Message-----\n"
        "01-01-26\tOld ERM\t000\tOld Company\t9.00\tOld Type\tOLD\t01-01-26\tOld Bank\t01-01-26\tOld Deposit\t01-01-26"
    )
    message = Email("1", "Bank File_Petroleum_20260312", body, "ops@example.com")
    details = _email_body_detail(message)

    assert details["filename"] == "Petroleum Transmission Company PLC-2"
    assert details["account_no"] == "91770611418317"
    assert details["payment_location"] == "ERM MD. ATIQUR RAHMAN"
    assert details["amount"] == Decimal("8221.31")
    assert details["payment_type"] == "Robi AIR TIME"
    assert details["issuing_bank"] == "JANATA BANK"
    assert details["deposit_bank"] == "EBL"


def test_payment_report_attachment_summary_and_template_output(tmp_path):
    summary = summarize_payment_attachment("RIRSBILL_20261228_01.xlsx", _source_workbook_bytes())
    assert summary["total_msisdn"] == 2
    assert summary["payment_type"] == "Robi AIR TIME"
    assert summary["instrument"] == "CrCARD"
    assert summary["deposit_bank"] == "HSBC"
    assert str(summary["amount"]) == "13618.08"

    summary.update({"received_time": datetime(2026, 12, 28, 11, 7), "payment_ref": "RAYIAN"})
    output = write_payment_report(
        [summary],
        "2026-12-28T00:00",
        "2026-12-28T23:59",
        tmp_path / "payment_report.xlsx",
    )

    workbook = load_workbook(output, data_only=True)
    worksheet = workbook["Sheet1"]
    assert worksheet.cell(5, 1).value == "SL"
    assert worksheet.cell(6, 1).value == 1
    assert worksheet.cell(6, 2).value == "RIRSBILL_20261228_01"
    assert worksheet.cell(6, 4).value == 2
    assert worksheet.cell(6, 7).value == "CrCARD"
    assert worksheet.cell(6, 9).value == 13618.08
    assert worksheet.cell(6, 14).value == "HSBC"
    assert worksheet.cell(6, 17).value == "RAYIAN"
    assert str(worksheet.cell(3, 5).value).startswith("Dated_28/12/2026")
    assert "E2:N2" in {str(rng) for rng in worksheet.merged_cells.ranges}


def test_payment_report_page_is_registered():
    from web.app import create_app

    app = create_app()
    app.config["TESTING"] = True
    response = app.test_client().get("/payment/report")

    assert response.status_code == 200
    assert b"Payment Report" in response.data
    assert b"Outlook folder" in response.data


def test_payment_report_api_is_available_without_password_session():
    from web.app import create_app

    app = create_app()
    client = app.test_client()
    response = client.get("/payment/report/api/rules")

    assert response.status_code == 200
    assert response.json["rules"]["include_keywords"] == []


def test_payment_report_folder_api_returns_signed_folder_choices(monkeypatch):
    from processes.payment.payment_report import PaymentReportProcess
    from web.app import create_app

    monkeypatch.setattr(
        PaymentReportProcess,
        "list_folders",
        lambda self: [{"entry_id": "private-entry", "store_id": "private-store", "path": "Mailbox / Inbox / Bank Files"}],
    )
    app = create_app()
    app.config["TESTING"] = True
    response = app.test_client().get("/payment/report/api/folders")

    assert response.status_code == 200
    folder = response.json["folders"][0]
    assert folder["path"] == "Mailbox / Inbox / Bank Files"
    assert "private-entry" not in folder["id"]
    assert "private-store" not in folder["id"]


def test_payment_report_process_uses_email_detail_row_in_output_template(tmp_path):
    from processes.payment.payment_report import PaymentReportProcess

    class FakeReader:
        def read_selected_folder(self, folder_entry_id, store_id, date_from, date_to, email_filter, max_emails):
            message = Email(
                "entry-body",
                "Bank File_Radiant_Distributions_20260311",
                "Bank File_Radiant_Distributions_20260311\n"
                "11-03-26\tERM MD. ATIQUR RAHMAN\t91770611418317\tPetroleum Transmission Company PLC-2"
                "\t8221.31\tRobi AIR TIME\t2880839\t11-03-26\tJANATA BANK\t11-03-26\tEBL\t12-03-26",
                "ops@example.com",
                received_time=datetime(2026, 3, 14, 9, 0),
            )
            if not email_filter(message):
                return []
            return [{"email": message, "attachments": [{"filename": "summary.xlsx", "content": _summary_workbook_bytes()}]}]

    process = PaymentReportProcess(output_dir=tmp_path, reader=FakeReader())
    result = process.generate(
        "folder", "store", "2026-03-14T00:00", "2026-03-14T23:59", "body.xlsx",
        {"include_keywords": ["Bank File"], "exclude_keywords": []},
    )

    workbook = load_workbook(result["output_path"], data_only=True)
    detail = workbook["Sheet1"]
    assert detail.cell(6, 2).value == "Petroleum Transmission Company PLC-2"
    assert detail.cell(6, 3).value == "91770611418317"
    assert detail.cell(6, 5).value == "ERM MD. ATIQUR RAHMAN"
    assert detail.cell(6, 6).value == "Robi AIR TIME"
    assert detail.cell(6, 9).value == 8221.31
    assert detail.cell(6, 13).value == "JANATA BANK"
    assert detail.cell(6, 14).value == "EBL"


def test_payment_report_process_applies_body_rules_and_generates_workbook(tmp_path):
    from processes.payment.payment_report import PaymentReportProcess

    class FakeReader:
        def read_selected_folder(self, folder_entry_id, store_id, date_from, date_to, email_filter, max_emails):
            message = Email(
                "entry-1",
                "Bank File_RIRSBILL_20261228_01",
                "Bank File_RIRSBILL_20261228_01 attached",
                "rayian@example.com",
                received_time=datetime(2026, 12, 28, 11, 7),
            )
            return [{"email": message, "attachments": [{"filename": "RIRSBILL_20261228_01.xlsx", "content": _source_workbook_bytes()}]}] if email_filter(message) else []

    process = PaymentReportProcess(output_dir=tmp_path, reader=FakeReader())
    result = process.generate(
        folder_entry_id="folder-id",
        store_id="store-id",
        date_from="2026-12-28T00:00",
        date_to="2026-12-28T23:59",
        output_filename="payment_report.xlsx",
        rules={"include_keywords": ["bank file"], "exclude_keywords": []},
    )

    assert result["email_count"] == 1
    assert result["report_rows"] == 1
    assert result["filename"] == "payment_report.xlsx"
    assert (tmp_path / "payment_report.xlsx").is_file()
