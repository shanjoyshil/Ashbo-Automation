from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook

from core.models import Email
from processes.payment.payment_report import summarize_payment_attachment, write_payment_report
from processes.payment.payment_report_rules import matches_payment_report_email, save_payment_report_rules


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


def test_payment_report_rules_match_body_only_and_exclusions():
    rules = {"include_keywords": ["bank file"], "exclude_keywords": ["internal use"]}
    body_match = Email("1", "unrelated subject", "Bank\tFile attached", "ops@example.com")
    subject_only = Email("2", "bank file", "The report is attached", "ops@example.com")
    excluded = Email("3", "bank file", "Bank file — internal use", "ops@example.com")

    assert matches_payment_report_email(body_match, rules)
    assert not matches_payment_report_email(subject_only, rules)
    assert not matches_payment_report_email(excluded, rules)
    assert not matches_payment_report_email(body_match, {"include_keywords": [], "exclude_keywords": []})


def test_payment_report_rule_lists_are_sanitized_and_deduplicated(tmp_path, monkeypatch):
    from processes.payment import payment_report_rules

    monkeypatch.setattr(payment_report_rules, "RULES_FILE", tmp_path / "payment_report_rules.json")
    saved = save_payment_report_rules({
        "include_keywords": [" Bank File ", "bank   file", "RIRSBILL"],
        "exclude_keywords": ["internal"],
    })

    assert saved == {"include_keywords": ["Bank File", "RIRSBILL"], "exclude_keywords": ["internal"]}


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


def test_payment_report_process_applies_body_rules_and_generates_workbook(tmp_path):
    from processes.payment.payment_report import PaymentReportProcess

    class FakeReader:
        def read_selected_folder(self, folder_entry_id, store_id, date_from, date_to, email_filter, max_emails):
            message = Email(
                "entry-1",
                "subject is ignored",
                "Bank File attached",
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
