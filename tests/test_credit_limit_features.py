"""Tests for mandatory 880 MSISDN normalization and 200 TK request email detection/UI."""

from datetime import datetime
from unittest.mock import patch

import openpyxl
import pytest

from core.models import Email
from core.utils import is_valid_msisdn_format, normalize_msisdn
from processes.credit_limit.extractor import MsisdnExtractor
from processes.credit_limit.progress_tracker import create_job, mark_completed
from processes.credit_limit.service import CreditLimitProcess, detect_200tk_request
from web.app import create_app


def test_normalize_msisdn_always_enforces_880_prefix():
    """Every valid BD MSISDN variant must normalize to 13-digit 8801[3-9]XXXXXXXX."""
    cases = {
        "1895674190": "8801895674190",
        "1636010233": "8801636010233",
        "881895674190": "8801895674190",
        "881636010233": "8801636010233",
        "1810127491": "8801810127491",
        "01812345678": "8801812345678",
        "8801812345678": "8801812345678",
        "+8801712345678": "8801712345678",
        "008801912345678": "8801912345678",
    }
    for raw, expected in cases.items():
        actual = normalize_msisdn(raw)
        assert actual == expected
        assert actual.startswith("880")
        assert len(actual) == 13
        assert is_valid_msisdn_format(actual) is True

    assert is_valid_msisdn_format("881895674190") is False


def test_extractor_outputs_only_880_prefixed_numbers():
    """Extractor must convert bare 189/163, 88189/88163, 01..., and inline MSISDN: 1... to 880."""
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="prefix-test-1",
        subject="Credit Limit Request",
        body=(
            "MSISDN\n"
            "1895674190\n"
            "1636010233\n"
            "881898912052\n"
            "01812345678\n"
            "MSISDN: 1810127491\n"
        ),
        sender_email="requester@robi.com.bd",
        received_time=datetime(2026, 11, 8, 17, 7),
    )
    rows, _ = extractor.extract_with_reason(email, email.body)
    msisdns = [r.msisdn for r in rows]
    assert msisdns == [
        "8801895674190",
        "8801636010233",
        "8801898912052",
        "8801812345678",
        "8801810127491",
    ]
    assert all(num.startswith("880") and len(num) == 13 for num in msisdns)


def test_detect_200tk_request_precision():
    """Detect genuine 200 TK requests while avoiding phone numbers, account IDs, and USD."""
    assert detect_200tk_request("Zero credit limit instead of 200 TK", "MSISDN: 01812345678") is not None
    assert detect_200tk_request("Credit Limit Request", "Please add 200TK for 8801895674190") is not None
    assert detect_200tk_request("Credit Limit Adjust 200 to 0", "Number: 1895674190") is not None
    assert detect_200tk_request("CL update", "Keep credit limit BDT 200 for this number") is not None
    assert detect_200tk_request("Add 200 taka", "Please process quickly") is not None

    # False positives that must NOT match
    assert detect_200tk_request("Credit limit zero", "ACCT_CODE 200132496\nMSISDN: 01812345678") is None
    assert detect_200tk_request("Roaming limit", "Temporary limit USD $200 approved") is None
    assert detect_200tk_request("Zero limit", "MSISDN 8801895674190\n0") is None


def test_credit_limit_process_excel_880_and_tk200_list(tmp_path):
    """End-to-end CreditLimitProcess outputs 880 MSISDNs in Excel and returns matching 200 TK emails."""
    emails = [
        Email(
            entry_id="cl-1",
            subject="Zero credit limit instead of 200 TK - 1895674190",
            body="Dear Concern,\nPlease add 200TK credit limit for 1895674190 and 881636010233.",
            sender_email="agent1@robi.com.bd",
            received_time=datetime(2026, 11, 10, 11, 30),
        ),
        Email(
            entry_id="cl-2",
            subject="Credit Limit Zero Request",
            body="MSISDN\n1898912052\n01711223344",
            sender_email="agent2@robi.com.bd",
            received_time=datetime(2026, 11, 10, 12, 0),
        ),
    ]

    with patch("processes.credit_limit.service.read_credit_limit_emails", return_value=emails):
        proc = CreditLimitProcess(output_dir=tmp_path)
        result = proc.process(
            date_from="2026-11-10T00:00",
            date_to="2026-11-10T23:59",
            max_emails=100,
            output_filename="test_cl_880.xlsx",
        )

    assert result["unique_msisdns"] == 4
    wb = openpyxl.load_workbook(result["output_path"], data_only=True)
    ws = wb.active
    headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    msisdn_col = headers.index("MSISDN") + 1
    exported_msisdns = [str(ws.cell(r, msisdn_col).value) for r in range(2, ws.max_row + 1)]
    assert exported_msisdns == [
        "8801895674190",
        "8801636010233",
        "8801898912052",
        "8801711223344",
    ]
    assert all(m.startswith("880") and len(m) == 13 for m in exported_msisdns)

    tk200 = result["tk200_emails"]
    assert len(tk200) == 1
    assert tk200[0]["sender"] == "agent1@robi.com.bd"
    assert tk200[0]["msisdns"] == ["8801895674190", "8801636010233"]
    assert "200TK" in tk200[0]["snippet"]


def test_credit_limit_route_renders_tk200_table():
    """GET /credit-limit?job_id=... renders the 200 TK Request Emails panel and MSISDNs."""
    job = create_job()
    mark_completed(
        job.job_id,
        output_path="output/test_cl.xlsx",
        filename="test_cl.xlsx",
        total_emails=5,
        processed_emails=5,
        total_numbers=6,
        unique_numbers=5,
        tk200_emails=[
            {
                "received_time": "2026-11-11 10:15",
                "sender": "corp@robi.com.bd",
                "subject": "Zero credit limit instead of 200 TK",
                "msisdns": ["8801895674190"],
                "snippet": "Please add 200 TK credit limit for this number.",
            }
        ],
    )

    app = create_app()
    client = app.test_client()
    resp = client.get(f"/credit-limit?job_id={job.job_id}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "200 TK Request Emails" in html
    assert "corp@robi.com.bd" in html
    assert "8801895674190" in html
    assert "Please add 200 TK credit limit for this number." in html


def test_bare_10digit_table_184_and_162_extracted_as_880():
    """Bare 10-digit numbers like 1841998610 / 1620295997 in an MSISDN table extract with 880."""
    body = (
        "Dear Concern:\n\n"
        "As per customer request Local Initial Credit limit set Zero\n\n\n"
        "MSISDN:\n\n\n\n"
        "MSISDN\tNew Credit Limit Amount\n"
        "1841998610\t0\n"
        "1841962338\t0\n"
        "1620295997\t0\n"
    )
    html_body = (
        "<p>Dear Concern:</p>"
        "<p>As per customer request Local Initial Credit limit set Zero</p>"
        "<p>MSISDN:</p>"
        "<table>"
        "<tr><th>MSISDN</th><th>New Credit Limit Amount</th></tr>"
        "<tr><td>1841998610</td><td>0</td></tr>"
        "<tr><td>1841962338</td><td>0</td></tr>"
        "<tr><td>1620295997</td><td>0</td></tr>"
        "</table>"
    )

    from processes.credit_limit.cleaners import EmailCleaner

    cleaner = EmailCleaner()
    extractor = MsisdnExtractor()

    plain_email = Email(
        entry_id="tbl-plain",
        subject="Local Initial Credit limit set Zero",
        body=body,
        sender_email="req@robi.com.bd",
        received_time=datetime(2026, 11, 11, 14, 0),
    )
    cleaned_plain = cleaner.clean(plain_email.body, None)
    rows_plain, _ = extractor.extract_with_reason(plain_email, cleaned_plain)
    assert [r.msisdn for r in rows_plain] == [
        "8801841998610",
        "8801841962338",
        "8801620295997",
    ]

    html_email = Email(
        entry_id="tbl-html",
        subject="Local Initial Credit limit set Zero",
        body=body,
        html_body=html_body,
        sender_email="req@robi.com.bd",
        received_time=datetime(2026, 11, 11, 14, 0),
    )
    cleaned_html = cleaner.clean(html_email.body, html_email.html_body)
    rows_html, _ = extractor.extract_with_reason(html_email, cleaned_html)
    assert [r.msisdn for r in rows_html] == [
        "8801841998610",
        "8801841962338",
        "8801620295997",
    ]


def test_credit_note_waiver_excluded_and_inbox_filtered(tmp_path):
    """Credit note waiver emails are ignored; only credit-limit emails are taken from Inbox."""
    emails = [
        Email(
            entry_id="waiver-1",
            subject="Workflow credit note waiver approved",
            body=(
                "Dear Complaint Management Team,\n\n"
                "Following Workflow credit note waiver have been approved by management and accordingly "
                "we have adjusted against respective accounts in system. Details are given below. "
                "Please do the needful.\n\n"
                "MSISDN\n"
                "8801895674190\n"
                "1841998610\n"
            ),
            sender_email="complaint@robi.com.bd",
            received_time=datetime(2026, 11, 11, 15, 0),
            folder_name="Credit Limit Requests",
        ),
        Email(
            entry_id="inbox-ir-activation",
            subject="Prepaid IR activation request",
            body="Dear Concern,\nPlease activate prepaid IR service as soon as possible.\nMSISDN: 01811112222",
            sender_email="agent@robi.com.bd",
            received_time=datetime(2026, 11, 11, 15, 5),
            folder_name="Inbox",
        ),
        Email(
            entry_id="inbox-cl-1",
            subject="Local Initial Credit limit set Zero",
            body=(
                "Dear Concern:\n\n"
                "As per customer request Local Initial Credit limit set Zero\n\n"
                "MSISDN\tNew Credit Limit Amount\n"
                "1841998610\t0\n"
                "1841962338\t0\n"
                "1620295997\t0\n"
            ),
            sender_email="frontline@robi.com.bd",
            received_time=datetime(2026, 11, 11, 15, 10),
            folder_name="Inbox",
        ),
    ]

    with patch("processes.credit_limit.service.read_credit_limit_emails", return_value=emails):
        proc = CreditLimitProcess(output_dir=tmp_path)
        result = proc.process(
            date_from="2026-11-11T00:00",
            date_to="2026-11-11T23:59",
            max_emails=100,
            output_filename="test_inbox_filter.xlsx",
        )

    assert result["unique_msisdns"] == 3
    wb = openpyxl.load_workbook(result["output_path"], data_only=True)
    ws = wb.active
    headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    msisdn_col = headers.index("MSISDN") + 1
    exported = [str(ws.cell(r, msisdn_col).value) for r in range(2, ws.max_row + 1)]
    assert exported == ["8801841998610", "8801841962338", "8801620295997"]


def test_outlook_reader_reads_credit_limit_folder_and_inbox():
    """OutlookReader.read_emails combines Credit Limit Requests folder and Inbox and deduplicates."""
    from types import SimpleNamespace
    from infrastructure.outlook.reader import OutlookReader

    shared_item = Email(
        entry_id="dup-1",
        subject="CL 1",
        body="MSISDN: 01812345678",
        sender_email="a@robi.com.bd",
        received_time=datetime(2026, 11, 11, 10, 0),
        folder_name="Credit Limit Requests",
    )
    inbox_only = Email(
        entry_id="inb-2",
        subject="Local Initial Credit limit set Zero",
        body="MSISDN\n1841998610",
        sender_email="b@robi.com.bd",
        received_time=datetime(2026, 11, 11, 11, 0),
        folder_name="Inbox",
    )

    cl_folder_obj = object()
    inbox_folder_obj = SimpleNamespace(EntryID="inbox-default")
    namespace = SimpleNamespace(
        GetDefaultFolder=lambda idx: inbox_folder_obj if idx == 6 else None,
        Stores=SimpleNamespace(Count=0),
    )

    reader = OutlookReader()

    def fake_read_folder(folder, df, dt, folder_name=""):
        if folder is cl_folder_obj:
            return [shared_item]
        if folder is inbox_folder_obj:
            dup_copy = Email(
                entry_id="dup-1",
                subject="CL 1",
                body="MSISDN: 01812345678",
                sender_email="a@robi.com.bd",
                received_time=datetime(2026, 11, 11, 10, 0),
                folder_name=folder_name,
            )
            return [dup_copy, inbox_only]
        return []

    with patch.object(reader, "connect", return_value=True), \
         patch.object(reader, "_find_credit_limit_folders", return_value=[{
             "store_name": "Primary",
             "folder_path": "Primary -> Inbox -> Credit Limit Requests",
             "folder": cl_folder_obj,
             "item_count": 1,
         }]), \
         patch.object(reader, "_read_folder_emails", side_effect=fake_read_folder), \
         patch("infrastructure.outlook.reader.pythoncom.CoInitialize"), \
         patch("infrastructure.outlook.reader.pythoncom.CoUninitialize"):
        reader.outlook = SimpleNamespace(GetNamespace=lambda name: namespace)
        results = reader.read_emails("2026-11-11 00:00", "2026-11-11 23:59")

    assert [e.entry_id for e in results] == ["inb-2", "dup-1"]
    assert results[0].folder_name == "Inbox"
    assert results[1].folder_name == "Credit Limit Requests"


def test_forwarded_chain_and_10digit_and_unmatched_tracking(tmp_path):
    from unittest.mock import patch
    from processes.credit_limit.rules import is_credit_limit_email

    # 1. Non-CL IR activation email must be rejected even if it mentions roaming/limit words
    assert is_credit_limit_email(
        "Dear Concern, Please activate prepaid IR service for 8801812345678.",
        subject="Prepaid IR activation",
    ) is False

    # 2. Forwarded chain with bare 10-digit 17... number + subject bare 10-digit 18... number
    forwarded_email = Email(
        entry_id="fwd-1",
        subject="Credit limit zero for 1811223344",
        body=(
            "Please do the needful for below.\n\n"
            "-----Original Message-----\n"
            "From: KAM <kam@robi.com.bd>\n"
            "Sent: Today\n"
            "MSISDN\n"
            "1711223344\n"
            "01911223344\n"
        ),
        sender_email="kam@robi.com.bd",
        received_time=datetime(2026, 12, 6, 9, 0),
    )
    unmatched_cl_email = Email(
        entry_id="miss-1",
        subject="Credit limit zero request",
        body="Dear Concern, please set credit limit zero for the attached subscriber.",
        sender_email="kam2@robi.com.bd",
        received_time=datetime(2026, 12, 6, 9, 5),
    )

    proc = CreditLimitProcess(output_dir=tmp_path)
    with patch("processes.credit_limit.service.read_credit_limit_emails", return_value=[forwarded_email, unmatched_cl_email]):
        res = proc.process("2026-12-06 00:00", "2026-12-06 23:59", 100, "out.xlsx")

    assert res["unique_msisdns"] == 3
    wb = __import__("openpyxl").load_workbook(tmp_path / "out.xlsx")
    ws = wb.active
    extracted = {str(ws.cell(r, 2).value) for r in range(2, ws.max_row + 1)}
    assert extracted == {"8801811223344", "8801711223344", "8801911223344"}

    assert len(res["unmatched_emails"]) == 1
    assert res["unmatched_emails"][0]["subject"] == "Credit limit zero request"


def test_real_glued_msisdn_and_initial_limit_withdrawal_cases():
    from processes.credit_limit.cleaners import EmailCleaner
    from processes.credit_limit.extractor import extract_msisdns_with_reason

    cleaner = EmailCleaner()

    # Case 1: MSISDN glued to 'Present' (e.g. from HTML table cell) + 14-digit typo in subject
    e1 = Email(
        entry_id="r1",
        subject="Customer Request for Zero Credit Limit 88018957102123",
        body=(
            "Please be informed that one of our Postpaid individual customer wants to \n"
            "Zero credit limit instead of 200 TK,\n"
            "MSISDN 8801895710213Present Credit limit : 200 TK"
        ),
        sender_email="rumel.ahmad@robi.com.bd",
        received_time=datetime(2026, 12, 5, 12, 5),
    )
    rows1, _ = extract_msisdns_with_reason(e1, cleaner.clean(e1.body))
    assert [r.msisdn for r in rows1] == ["8801895710213"]

    # Case 2: INITIAL LIMIT WITHDRAWAL ISSUE with comma-separated numbers
    e2 = Email(
        entry_id="r2",
        subject="INITIAL LIMIT WITHDRAWAL ISSUE  8801895695131,8801895695130",
        body="INITIAL LIMIT WITHDRAWAL ISSUE  8801895695131,8801895695130",
        sender_email="test@robi.com.bd",
        received_time=datetime(2026, 12, 5, 12, 5),
    )
    rows2, _ = extract_msisdns_with_reason(e2, cleaner.clean(e2.body))
    assert [r.msisdn for r in rows2] == ["8801895695131", "8801895695130"]

    # Case 3: MSISDN glued directly to number with no space/colon
    e3 = Email(
        entry_id="r3",
        subject="Fw: Credit Limit Issue-01895696412 OO TK",
        body="Dear concern,\nAs per customer request Please make initial credit limit  00  in below number .\nMSISDN01895696412",
        sender_email="jannatul.nayeem@robi.com.bd",
        received_time=datetime(2026, 12, 3, 16, 16),
    )
    rows3, _ = extract_msisdns_with_reason(e3, cleaner.clean(e3.body))
    assert [r.msisdn for r in rows3] == ["8801895696412"]


def test_credit_limit_folder_api_returns_discovered_folders():
    app = create_app()
    client = app.test_client()
    folders = [{
        "entry_id": "folder-entry-1",
        "name": "Customer CL",
        "path": "Mailbox -> Inbox -> Customer CL",
        "store_name": "Mailbox",
        "item_count": 12,
    }]

    with patch(
        "infrastructure.outlook.reader.OutlookReader.list_mail_folders",
        return_value=folders,
    ), patch(
        "infrastructure.outlook.reader.OutlookReader.last_account",
        "Mailbox",
        create=True,
    ):
        response = client.get("/credit-limit/api/folders")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "success"
    assert payload["folders"] == folders


def test_credit_limit_outlook_status_api_reports_connection():
    app = create_app()
    client = app.test_client()

    with patch(
        "infrastructure.outlook.reader.OutlookReader.get_connection_info",
        return_value={
            "connected": True,
            "account": "credit.limit@robi.com.bd",
            "inbox_total": 100,
            "sent_total": 50,
        },
    ):
        response = client.get("/credit-limit/api/status")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "connected"
    assert payload["connected"] is True
    assert payload["account"] == "credit.limit@robi.com.bd"


def test_credit_limit_process_reads_explicit_selected_folders(tmp_path):
    selected_ids = ["folder-entry-1", "folder-entry-2"]
    emails = [
        Email(
            entry_id="selected-cl-1",
            subject="Credit limit request",
            body="MSISDN: 01812345678",
            sender_email="customer@robi.com.bd",
            received_time=datetime(2026, 12, 28, 10, 0),
            folder_name="Customer CL",
        )
    ]

    with patch(
        "processes.credit_limit.service.read_selected_credit_limit_emails",
        return_value=emails,
    ) as selected_reader, patch(
        "processes.credit_limit.service.read_credit_limit_emails",
    ) as default_reader:
        proc = CreditLimitProcess(output_dir=tmp_path)
        proc.process(
            "2026-12-28 00:00",
            "2026-12-28 23:59",
            100,
            "selected_folders.xlsx",
            selected_folder_ids=selected_ids,
        )

    selected_reader.assert_called_once_with(
        "2026-12-28 00:00",
        "2026-12-28 23:59",
        selected_ids,
    )
    default_reader.assert_not_called()


def test_credit_limit_folder_preferences_api(tmp_path):
    app = create_app()
    client = app.test_client()

    with patch("core.config.DATA_DIR", tmp_path):
        response = client.post(
            "/credit-limit/api/folders/preferences",
            json={
                "selected_folder_ids": ["folder-entry-1", "folder-entry-2"],
                "selected_folders": [
                    {"entry_id": "folder-entry-1", "path": "Mailbox -> Inbox -> Customer CL"},
                    {"entry_id": "folder-entry-2", "path": "Mailbox -> Other CL"},
                ],
            },
        )
        assert response.status_code == 200
        assert response.get_json()["selected_folder_ids"] == ["folder-entry-1", "folder-entry-2"]

        response = client.get("/credit-limit/api/folders/preferences")
    assert response.status_code == 200
    assert response.get_json()["selected_folder_ids"] == ["folder-entry-1", "folder-entry-2"]


