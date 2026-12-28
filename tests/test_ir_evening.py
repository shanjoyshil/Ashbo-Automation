"""Unit and route tests for IR Report (Evening) module."""

from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import openpyxl

from core.models import Email
from infrastructure.outlook.reader import OutlookConnectionError
from processes.ir_evening.parser import (
    extract_regards_name,
    format_expiry_mm_yy,
    parse_evening_emails,
)
from processes.ir_evening.service import export_evening_excel
from web.app import create_app


def _make_email(subject: str, body: str, hour: int = 16, entry_id: str = "id-1") -> Email:
    return Email(
        entry_id=entry_id,
        subject=subject,
        sender_email="ops@robi.com.bd",
        received_time=datetime(2026, 11, 11, hour, 30, 0),
        body=body,
        html_body="",
    )


def test_expiry_normalization_variants():
    assert format_expiry_mm_yy("12—28") == "12--28"
    assert format_expiry_mm_yy("12–28") == "12--28"
    assert format_expiry_mm_yy("12/2028") == "12--28"
    assert format_expiry_mm_yy("30/06/2031") == "06--31"
    assert format_expiry_mm_yy("03-29") == "03--29"
    assert format_expiry_mm_yy("9/27") == "09--27"


def test_real_multiline_table_card_update_variant():
    mail = _make_email(
        entry_id="cu-real-1",
        subject="RE: Card update Request- 8801616227777",
        body=(
            "Dear Concern,\n"
            "Card information updated accordingly. IR service ok.\n\n"
            "From: Md Yousuf Chowdhury\n"
            "Sent: Wednesday, November 11, 2026 1:48 PM\n\n"
            "Subscriber Name\n\nMD JAHANGIR ALAM\n\n"
            "Service Number\n\n8801616227777\n\n"
            "Card no\n\n376948112150558\n\n"
            "Expiry Date\n\n09/2027\n\n"
            "Bank Name\n\n CITY BANK (AMEX)\n"
        ),
    )
    res = parse_evening_emails([mail])
    assert res["postpaid_count"] == 0
    assert res["postpaid_and_card_count"] == 1
    row = res["postpaid_and_card_rows"][0]
    assert row["source_type"] == "Card Update"
    assert row["msisdn"] == 8801616227777
    assert row["card_number"] == "376948112150558"
    assert row["expiry_date"] == "09--27"
    assert row["bank_name"] == "CITY BANK (AMEX)"
    assert len(res["scanned_log"]) == 1


def test_regards_name_extraction_ignores_title_and_mobile():
    sig_body = (
        "Dear Concern,\n"
        "Please activate prepaid IR service as soon as possible.\n"
        "Ref: 01811223344\n\n"
        "Regards,\n\n"
        "Rafiur Alom Nibir\n"
        "Customer Experience | Market Operation\n"
        "International Roaming\n"
        "Robi Axiata PLC.\n"
        "Mobile: +8801805997333\n"
    )
    assert extract_regards_name(sig_body) == "Rafiur Alom Nibir"


def test_prepaid_postpaid_and_card_update_chain_classification():
    prepaid_mail = _make_email(
        entry_id="pre-1",
        subject="Prepaid IR Activation Request - 01811223344",
        body=(
            "Dear Concern,\n"
            "Please activate prepaid IR service as soon as possible.\n"
            "Ref: 01811223344\n\n"
            "Regards,\n\n"
            "Rafiur Alom Nibir\n"
            "Customer Experience | Market Operation\n"
            "International Roaming\n"
            "Robi Axiata PLC.\n"
            "Mobile: +8801805997333\n"
        ),
    )

    postpaid_mail = _make_email(
        entry_id="post-1",
        subject="Postpaid IR Account Creation - 01899887766",
        body=(
            "Dear Concern,\n"
            "Please do the needful as soon as possible.\n\n"
            "Please arrange to create roaming account using respective credit card number, "
            "card expiry, card issuing bank name, customer name.\n\n"
            "Assign IR plan as desired by the customer /or 139Tk Unlimited Data offer as default.\n"
            "Credit Policy for IR Account – Lifecycle\n"
            "Credit Class for IR Account – Lifecycle\n"
            "Bill Medium – Detailed E-Bill\n"
            "Taxing Model – Robi Standard CPS\n"
            "Payment Type for IR Account – Auto Debit\n"
            "Dunning class – 90 Days life cycle\n"
            "Red List Flag – NO\n"
            "Unbar IDD service.\n"
            "IR Deposit/ Credit Limit: BDT 5000\n\n"
            "Card Info: 1111 1111 1111 1111\n"
            "Expiry: 12—28\n"
            "Bank Name: City Bank PLC\n"
            "Account Name / Card H. Name: Test Customer\n"
            "MSISDN: 01899887766\n\n"
            "Please confirm by return mail once IR activated as per above info.\n\n"
            "Regards,\n"
            "Tanvir Ahmed\n"
            "Mobile: +8801805997333\n"
        ),
    )

    card_update_variant_1 = _make_email(
        entry_id="card-1",
        subject="RE: Card Update - 01855443322",
        body=(
            "Dear Concern,\n"
            "Card information updated accordingly. IR bill deducted amount BDT 5000 (EQV USD $ 42). "
            "It will be update in our system next working day. Now we have provided IR temporary limit. "
            "IR service is ok as per DCRM.\n\n"
            "Regards,\nBilling Team\nMobile: +8801800001111\n\n"
            "From: Ops User\n"
            "Sent: Tuesday, November 10, 2026 4:00 PM\n"
            "Subject: Postpaid IR\n\n"
            "Please arrange to create roaming account using respective credit card number.\n"
            "Card Info: 4532 7511 8899 1234\n"
            "Expiry: 07/2029\n"
            "Bank Name: BRAC Bank\n"
            "MSISDN: +8801855443322\n"
        ),
    )

    card_update_variant_2 = _make_email(
        entry_id="card-2",
        subject="RE: IR Bill & Card Update - 01877665544",
        body=(
            "Card information updated accordingly. IR Bill BDT 3500 (EQV USD $ 30) "
            "has been deducted & updated accordingly. IR service is ok as per DCRM. Please check.\n\n"
            "-----Original Message-----\n"
            "Card Info: 5412 3456 7890 4321\n"
            "Expiry: 05-27\n"
            "Bank Name: EBL\n"
            "MSISDN: 01877665544\n"
        ),
    )

    res = parse_evening_emails(
        [prepaid_mail, postpaid_mail, card_update_variant_1, card_update_variant_2]
    )

    assert res["prepaid_count"] == 1
    assert res["prepaid_rows"][0]["msisdn"] == 8801811223344
    assert res["prepaid_rows"][0]["regards_name"] == "Rafiur Alom Nibir"

    # Signature phone 8801805997333 must never appear
    all_msisdns = [
        r["msisdn"]
        for r in (res["prepaid_rows"] + res["postpaid_rows"] + res["postpaid_and_card_rows"])
    ]
    assert 8801805997333 not in all_msisdns

    # Only postpaid_mail counts as Postpaid Activation; card_update chains must NOT duplicate into postpaid_rows
    assert res["postpaid_count"] == 1
    assert res["postpaid_rows"][0]["msisdn"] == 8801899887766
    assert res["postpaid_rows"][0]["bank_name"] == "City Bank PLC"
    assert res["postpaid_rows"][0]["regards_name"] == "Tanvir Ahmed"

    # Section 3 combines 1 Postpaid Activation + 2 Card Updates = 3
    assert res["postpaid_and_card_count"] == 3
    combined = res["postpaid_and_card_rows"]
    assert [c["source_type"] for c in combined] == [
        "Postpaid Activation",
        "Card Update",
        "Card Update",
    ]
    assert combined[0]["card_number"] == "1111111111111111"
    assert combined[0]["expiry_date"] == "12--28"
    assert combined[1]["msisdn"] == 8801855443322
    assert combined[1]["card_number"] == "4532751188991234"
    assert combined[1]["expiry_date"] == "07--29"
    assert combined[1]["bank_name"] == "BRAC Bank"
    assert combined[2]["msisdn"] == 8801877665544
    assert combined[2]["expiry_date"] == "05--27"
    assert combined[2]["bank_name"] == "EBL"


def test_export_evening_excel_number_mode_and_borders(tmp_path: Path):
    prepaid = _make_email(
        entry_id="p1",
        subject="Prepaid",
        body="Dear Concern,\nPlease activate prepaid IR service as soon as possible.\nRef: 01812345678\n\nRegards,\nRafiur Alom Nibir\nMobile: +8801805997333",
    )
    postpaid = _make_email(
        entry_id="po1",
        subject="Postpaid",
        body=(
            "Dear Concern,\nPlease arrange to create roaming account.\n"
            "Card Info: 1111 1111 1111 1111\nExpiry: 12—28\nBank Name: Prime Bank\nMSISDN: 01899001122\n"
            "Regards,\nNadia\n"
        ),
    )
    data = parse_evening_emails([prepaid, postpaid])
    out_file = tmp_path / "evening_test.xlsx"
    export_evening_excel(data, out_file)

    wb = openpyxl.load_workbook(out_file)
    assert wb.sheetnames == ["Prepaid Activation", "Postpaid Activation", "Postpaid & Card Update"]

    ws_pre = wb["Prepaid Activation"]
    assert ws_pre["B1"].font.size == 9
    assert ws_pre["B2"].font.size == 9
    assert ws_pre["B2"].value == 8801812345678
    assert isinstance(ws_pre["B2"].value, int)
    assert ws_pre["B2"].number_format == "0"
    assert ws_pre["B2"].border.left.style == "thin"

    ws_comb = wb["Postpaid & Card Update"]
    assert ws_comb["A1"].font.size == 9
    assert ws_comb["C2"].font.size == 9
    assert ws_comb["C2"].value == 8801899001122
    assert ws_comb["D2"].value == "1111111111111111"
    assert ws_comb["E2"].value == "12--28"


def test_normalize_date_custom_formats():
    from web.routes.ir_evening import _normalize_date
    assert _normalize_date("2026-11-26") == "2026-11-26"
    assert _normalize_date("26-11-2026") == "2026-11-26"
    assert _normalize_date("26/11/2026") == "2026-11-26"
    assert _normalize_date("2026/11/26") == "2026-11-26"
    assert _normalize_date("26.11.2026") == "2026-11-26"
    assert _normalize_date("26-Nov-2026") == "2026-11-26"
    assert _normalize_date("26 November 2026") == "2026-11-26"
    assert _normalize_date("20261126") == "2026-11-26"
    assert len(_normalize_date("today")) == 10
    assert len(_normalize_date("yesterday")) == 10
    assert _normalize_date("invalid_date_abc") == ""


def test_date_range_search_window(tmp_path: Path):
    from web.routes.ir_evening import _parse_datetime_flexible
    dt1 = _parse_datetime_flexible("25-Nov-2026 12:00 AM", is_end=False)
    assert dt1 is not None
    assert dt1.strftime("%Y-%m-%d %H:%M") == "2026-11-25 00:00"

    dt2 = _parse_datetime_flexible("26-Nov-2026 11:22 AM", is_end=True)
    assert dt2 is not None
    assert dt2.strftime("%Y-%m-%d %H:%M") == "2026-11-26 11:22"

    dt3 = _parse_datetime_flexible("2026-11-25T00:00")
    assert dt3 is not None
    assert dt3.strftime("%Y-%m-%d %H:%M") == "2026-11-25 00:00"

    app = create_app()
    client = app.test_client()

    mock_stats = {
        "connected": True,
        "account": "shanjoy@ashbo.com.bd",
        "folder_stats": [{"folder": "Inbox", "matched_date": 1}],
        "folders_count": 1,
        "emails": [],
    }

    with patch(
        "infrastructure.outlook.reader.OutlookReader.read_date_scope_with_stats",
        return_value=mock_stats,
    ):
        r_post = client.post(
            "/ir-evening/api/run",
            json={
                "date_from": "25-Nov-2026 12:00 AM",
                "date_to": "26-Nov-2026 11:22 AM",
                "scope": "inbox_sent",
            },
        )
        assert r_post.status_code == 200
        data = r_post.get_json()["data"]
        assert data["date_from"] == "2026-11-25 00:00"
        assert data["date_to"] == "2026-11-26 11:22"
        assert "25-Nov-2026 to 26-Nov-2026" in data["report_date"]


def test_ir_evening_routes_and_outlook_error(tmp_path: Path):
    app = create_app()
    client = app.test_client()

    r_get = client.get("/ir-evening")
    assert r_get.status_code == 200
    assert b"IR Report (Evening)" in r_get.data
    assert b"checkOutlookConnection" in r_get.data
    assert b"runEveningReport" in r_get.data
    assert b"copySectionTable" in r_get.data
    assert b".evening-controls-card" in r_get.data

    sample_emails = [
        _make_email(
            entry_id="e1",
            subject="Prepaid IR",
            body="Dear Concern,\nPlease activate prepaid IR service as soon as possible.\nMSISDN: 01822334455\nRegards,\nRafiur Alom Nibir\n",
        )
    ]

    mock_stats = {
        "connected": True,
        "account": "shanjoy@ashbo.com.bd",
        "folder_stats": [{"folder": "Inbox", "matched_date": 1}],
        "folders_count": 1,
        "emails": sample_emails,
    }

    with patch(
        "infrastructure.outlook.reader.OutlookReader.get_connection_info",
        return_value={"connected": True, "account": "shanjoy@ashbo.com.bd", "inbox_total": 100, "sent_total": 20},
    ):
        r_status = client.get("/ir-evening/api/status")
        assert r_status.status_code == 200
        assert r_status.get_json()["status"] == "connected"
        assert r_status.get_json()["account"] == "shanjoy@ashbo.com.bd"

    with patch(
        "infrastructure.outlook.reader.OutlookReader.read_date_scope_with_stats",
        return_value=mock_stats,
    ):
        r_post = client.post(
            "/ir-evening/api/run",
            json={"report_date": "2026-11-11", "scope": "inbox_sent"},
        )
        assert r_post.status_code == 200
        payload = r_post.get_json()
        assert payload["status"] == "success"
        run_id = payload["data"]["run_id"]
        assert payload["data"]["prepaid_count"] == 1
        assert payload["data"]["outlook_account"] == "shanjoy@ashbo.com.bd"

        with patch("processes.ir_evening.service.IREveningService.get_output_path", return_value=tmp_path / "dl.xlsx"):
            r_dl = client.get(f"/ir-evening/download/{run_id}")
            assert r_dl.status_code == 200
            assert "spreadsheetml" in r_dl.content_type

    with patch(
        "infrastructure.outlook.reader.OutlookReader.read_date_scope_with_stats",
        side_effect=OutlookConnectionError("Outlook not running"),
    ):
        r_err = client.post(
            "/ir-evening/api/run",
            json={"report_date": "2026-11-11"},
        )
        assert r_err.status_code == 502
        assert r_err.get_json()["status"] == "error"
