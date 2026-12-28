"""
Unit tests for Credit Limit filter rules and IR Evening stop-phrase protection.
"""

from processes.credit_limit.rules import (
    DEFAULT_CREDIT_LIMIT_RULES,
    is_credit_limit_email,
    load_credit_limit_rules,
    reset_credit_limit_rules,
    save_credit_limit_rules,
)
from processes.ir_evening.parser import _detect_category, extract_chain_msisdns
from processes.ir_evening.rules import load_rules


def test_credit_limit_rules_accept_and_ignore():
    """Verify accept keywords match, ignore keywords exclude, and hard exclusions apply."""
    # Normal credit limit email
    assert is_credit_limit_email("Please adjust credit limit to 5000 for 01811223344", "Credit limit request")

    # 200 TK special pattern
    assert is_credit_limit_email("Please add 200 tk to roaming line", "200tk request")

    # Unrelated emails must be rejected
    assert not is_credit_limit_email("Prepaid IR activation request for 01811223344", "Prepaid IR")
    assert not is_credit_limit_email("Meeting tomorrow at 3pm in room 4", "Discussion")

    # Ignore keywords must reject even if credit is mentioned
    assert not is_credit_limit_email("Workflow credit note waiver approved for account", "Credit note waiver")
    assert not is_credit_limit_email("Roaming unbilled usage cards declined notification", "Unbilled cards declined")


def test_credit_limit_rules_persistence(tmp_path):
    """Test saving custom ignore and accept rules."""
    custom_rules = {
        "accept_keywords": ["custom_cl_keyword", "credit limit"],
        "ignore_keywords": ["custom_ignore_term", "credit note waiver"],
    }
    saved = save_credit_limit_rules(custom_rules)
    assert "custom_cl_keyword" in saved["accept_keywords"]
    assert "custom_ignore_term" in saved["ignore_keywords"]

    # Test filtering with custom rules
    assert is_credit_limit_email("Please apply custom_cl_keyword", "Request", rules=saved)
    assert not is_credit_limit_email("custom_cl_keyword with custom_ignore_term", "Request", rules=saved)

    # Reset
    reset_credit_limit_rules()


def test_ir_evening_stop_phrases_do_not_falsely_classify():
    """Verify that 'dear concern,' and 'ref:' alone NEVER trigger prepaid or postpaid."""
    rules = load_rules()

    # Generic email with only dear concern / ref should NOT match prepaid
    generic_email = (
        "Dear Concern,\n"
        "Please find the meeting notes attached.\n"
        "Ref: INC000123456\n"
        "Regards,\nJohn Doe"
    )
    assert _detect_category(generic_email, rules=rules) is None

    # Legitimate prepaid activation MUST match
    prepaid_email = (
        "Dear Concern,\n"
        "Please activate prepaid IR service as soon as possible.\n"
        "MSISDN: 01811223344\n"
        "Regards,\nRafiur Alom Nibir"
    )
    assert _detect_category(prepaid_email, rules=rules) == "prepaid"

    # Signature phone numbers should never be extracted as MSISDN
    msisdns = extract_chain_msisdns(
        "Please activate prepaid IR service.\nMSISDN: 01811223344\n\nRegards,\nOps User\nMobile: +8801805997333"
    )
    assert 8801811223344 in msisdns
    assert 8801805997333 not in msisdns
