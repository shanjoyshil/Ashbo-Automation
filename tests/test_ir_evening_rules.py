"""Persistence and application tests for IR Evening trigger rules."""

from datetime import datetime

import pytest

from core.models import Email
from processes.ir_evening import rules as rules_mod
from processes.ir_evening.parser import parse_evening_emails
from web.app import create_app


CUSTOM_RULES = {
    "prepaid_triggers": ["my custom activation phrase", "another prepaid style phrase"],
    "postpaid_triggers": ["special corporate bundle request"],
    "card_update_trigger_head": "card details refreshed",
    "card_update_trigger_bodies": ["new body marker", "second marker"],
    "exclusion_triggers": ["spam promo", "not relevant"],
}


def _make_email(subject: str, body: str, entry_id: str = "x-1") -> Email:
    return Email(
        entry_id=entry_id,
        subject=subject,
        sender_email="ops@robi.com.bd",
        received_time=datetime(2026, 11, 11, 16, 30, 0),
        body=body,
        html_body="",
    )


def test_save_and_load_roundtrip_keeps_exact_custom_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mod, "RULES_FILE", tmp_path / "ir_evening_rules.json")

    saved = rules_mod.save_rules(CUSTOM_RULES)
    assert saved == CUSTOM_RULES

    loaded = rules_mod.load_rules()
    # Exact saved values, no hidden re-adding of defaults
    assert loaded == CUSTOM_RULES
    assert "please activate prepaid ir service" not in loaded["prepaid_triggers"]
    assert "credit policy for ir account" not in loaded["postpaid_triggers"]
    assert "as per dcrm" not in loaded["card_update_trigger_bodies"]


def test_modified_and_removed_rules_persist_after_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mod, "RULES_FILE", tmp_path / "ir_evening_rules.json")

    rules_mod.save_rules(CUSTOM_RULES)
    edited = dict(CUSTOM_RULES)
    edited["prepaid_triggers"] = ["edited phrase only"]
    edited["exclusion_triggers"] = []
    rules_mod.save_rules(edited)

    loaded = rules_mod.load_rules()
    assert loaded["prepaid_triggers"] == ["edited phrase only"]
    assert loaded["exclusion_triggers"] == []


def test_save_rejects_generic_stop_phrase_with_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mod, "RULES_FILE", tmp_path / "ir_evening_rules.json")

    with pytest.raises(ValueError) as exc_info:
        rules_mod.save_rules({"prepaid_triggers": ["dear concern"]})
    assert "generic stop phrase" in str(exc_info.value)


def test_custom_rules_are_applied_by_parser(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mod, "RULES_FILE", tmp_path / "ir_evening_rules.json")
    active = rules_mod.save_rules(
        {
            "prepaid_triggers": ["my custom activation phrase"],
            "postpaid_triggers": ["special corporate bundle request"],
            "card_update_trigger_head": "card details refreshed",
            "card_update_trigger_bodies": ["new body marker"],
            "exclusion_triggers": ["spam promo"],
        }
    )

    prepaid_mail = _make_email(
        "Request",
        "Hello,\nMy custom activation phrase for MSISDN: 01811223344\nRegards,\nRafiur Alom Nibir",
        entry_id="custom-pre",
    )
    postpaid_mail = _make_email(
        "Request",
        "Hello,\nSpecial corporate bundle request\nMSISDN: 01899887766\nRegards,\nTanvir Ahmed",
        entry_id="custom-post",
    )
    excluded_mail = _make_email(
        "Promo",
        "My custom activation phrase spam promo\nMSISDN: 01811223344",
        entry_id="custom-ex",
    )

    res = parse_evening_emails([prepaid_mail, postpaid_mail, excluded_mail], rules=active)
    assert res["prepaid_count"] == 1
    assert res["prepaid_rows"][0]["msisdn"] == 8801811223344
    assert res["postpaid_count"] == 1
    assert res["postpaid_rows"][0]["msisdn"] == 8801899887766
    assert res["matched_emails"] == 2

    # Disabling all prepaid triggers must not silently fall back to defaults
    disabled = dict(active)
    disabled["prepaid_triggers"] = []
    res2 = parse_evening_emails(
        [
            _make_email(
                "Prepaid IR",
                "Please activate prepaid IR service as soon as possible.\nMSISDN: 01811223344",
                entry_id="default-pre",
            )
        ],
        rules=disabled,
    )
    assert res2["prepaid_count"] == 0


def test_optional_trigger_lists_roundtrip_and_empty_disables_extras(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mod, "RULES_FILE", tmp_path / "ir_evening_rules.json")

    active = dict(CUSTOM_RULES)
    active["card_update_extra_triggers"] = ["custom extra confirmation"]
    active["easypay_triggers"] = []
    saved = rules_mod.save_rules(active)
    assert saved == active
    assert rules_mod.load_rules() == active

    active["card_update_extra_triggers"] = []
    saved_empty = rules_mod.save_rules(active)
    assert saved_empty["card_update_extra_triggers"] == []
    assert rules_mod.load_rules()["card_update_extra_triggers"] == []
    res = parse_evening_emails(
        [
            _make_email(
                "RE: card update",
                "We have already updated.\nMSISDN: 01811223344",
                entry_id="extra-disabled",
            )
        ],
        rules=saved_empty,
    )
    assert res["postpaid_and_card_count"] == 0


def test_rules_api_roundtrip_and_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mod, "RULES_FILE", tmp_path / "ir_evening_rules.json")
    app = create_app()
    client = app.test_client()

    resp = client.post("/ir-evening/api/rules", json=CUSTOM_RULES)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "success"
    assert body["rules"] == CUSTOM_RULES

    get_resp = client.get("/ir-evening/api/rules")
    assert get_resp.status_code == 200
    assert get_resp.get_json()["rules"] == CUSTOM_RULES

    bad = client.post("/ir-evening/api/rules", json={"prepaid_triggers": ["dear concern"]})
    assert bad.status_code == 400
    assert bad.get_json()["status"] == "error"
    assert "generic stop phrase" in bad.get_json()["message"]

    # Invalid save must not overwrite previously persisted rules
    assert client.get("/ir-evening/api/rules").get_json()["rules"] == CUSTOM_RULES

    reset = client.post("/ir-evening/api/rules/reset")
    assert reset.status_code == 200
    assert reset.get_json()["rules"] == rules_mod.DEFAULT_RULES
    assert client.get("/ir-evening/api/rules").get_json()["rules"] == rules_mod.DEFAULT_RULES
