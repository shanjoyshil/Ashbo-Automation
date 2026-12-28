"""Regression tests for Dec 2026 IR Evening parser/report fixes."""

from datetime import datetime, timezone

from core.models import Email
from processes.ir_evening.parser import classify_and_parse_email, parse_evening_emails
from processes.ir_evening.rules import DEFAULT_RULES, load_rules
from processes.ir_evening.service import _filter_emails_for_report_window


def _mail(body: str, subject: str = "RE: Card update", entry_id: str = "r-1") -> Email:
    return Email(
        entry_id=entry_id,
        subject=subject,
        sender_email="ops@robi.com.bd",
        received_time=datetime(2026, 12, 7, 2, 38, 0),
        body=body,
        html_body="",
    )


def test_explicit_label_does_not_hide_second_msisdn_in_same_segment():
    mail = _mail(
        "Dear Concern,\n"
        "MSISDN: 8801678862892\n"
        "8801678861199 Card information updated accordingly. IR service ok.\n\n"
        "Regards,\nOps"
    )
    parsed = classify_and_parse_email(mail, rules=DEFAULT_RULES)
    assert parsed is not None
    assert parsed["category"] == "card_update"
    assert parsed["msisdns"] == [8801678862892, 8801678861199]


def test_status_table_numbers_are_suppressed_but_confirmed_number_is_kept():
    mail = _mail(
        "Dear Concern,\n"
        "Card information updated accordingly. IR service ok.\n\n"
        "MSISDN BDT USD\n"
        "8801841042725 5000 42\n"
        "Please Note. MSISDN status.\n"
        "8801833122123 Bar (Claim-Lost)\n"
        "8801847350005 Local CBS Pre-Deactive\n\n"
        "Regards,\nOps"
    )
    parsed = classify_and_parse_email(mail, rules=DEFAULT_RULES)
    assert parsed is not None
    assert parsed["msisdns"] == [8801841042725]


def test_short_confirmation_uses_nearest_number_bearing_quote_only():
    mail = _mail(
        "Dear Concern,\n"
        "We have already updated.\n\n"
        "Regards,\nOps\n\n"
        "From: Customer\n"
        "Sent: Tuesday, December 2, 2026 4:00 PM\n"
        "Subject: Request\n\n"
        "What is the update for-8801841944488 & 8801885644444?\n\n"
        "From: Older\n"
        "Sent: Monday, December 1, 2026 4:00 PM\n"
        "Subject: old\n\n"
        "Card information updated accordingly.\n"
        "MSISDN: 01811111111"
    )
    parsed = classify_and_parse_email(mail, rules=DEFAULT_RULES)
    assert parsed is not None
    assert parsed["category"] == "card_update"
    assert parsed["msisdns"] == [8801841944488, 8801885644444]


def test_city_easypay_only_keeps_irbill_tagged_numbers():
    mail = _mail(
        "Dear Concern,\n"
        "Checked till the below numbers\n"
        "8801817043435IRBILL\n"
        "8801888818603IRBILL\n"
        "8801600880949IRPREPAID\n"
        "8801711111111\n\n"
        "Regards,\nOps",
        subject="RIRSBILL_20261208",
    )
    parsed = classify_and_parse_email(mail, rules=DEFAULT_RULES)
    assert parsed is not None
    assert parsed["category"] == "card_update"
    assert parsed["msisdns"] == [8801817043435, 8801888818603]


def test_combined_report_dedups_rows_per_msisdn():
    first = _mail(
        "Card information updated accordingly. IR service ok.\nMSISDN: 01817043435",
        entry_id="c-1",
    )
    second = _mail(
        "We have already updated.\nMSISDN: 01817043435",
        entry_id="c-2",
    )
    res = parse_evening_emails([first, second], rules=DEFAULT_RULES)
    assert res["postpaid_and_card_count"] == 1
    assert [r["msisdn"] for r in res["postpaid_and_card_rows"]] == [8801817043435]


def test_service_report_window_uses_utc_boundary_for_dec_1_10():
    edge = Email(
        entry_id="edge",
        subject="edge",
        sender_email="ops@robi.com.bd",
        received_time=datetime(2026, 11, 30, 18, 29, 15, tzinfo=timezone.utc),
        body="",
        html_body="",
    )
    in_window = Email(
        entry_id="in-window",
        subject="in-window",
        sender_email="ops@robi.com.bd",
        received_time=datetime(2026, 12, 1, 10, 33, 0, tzinfo=timezone.utc),
        body="",
        html_body="",
    )
    filtered = _filter_emails_for_report_window(
        [edge, in_window], "2026-12-01 00:00", "2026-12-10 23:59"
    )
    assert [e.entry_id for e in filtered] == ["in-window"]


def test_saved_default_rules_include_extended_trigger_configuration():
    loaded = load_rules()
    assert "we have already updated" in loaded["card_update_extra_triggers"]
    assert "checked till the below numbers" in loaded["easypay_triggers"]
