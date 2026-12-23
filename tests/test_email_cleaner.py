"""
Regression tests for EmailCleaner quoted-content removal.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from processes.credit_limit.cleaners import EmailCleaner


def test_reply_with_old_msisdn():
    """
    Test A: Reply with old MSISDN in quoted content.

    Current message contains a new MSISDN.
    Quoted old message contains an old MSISDN.
    Expected: Only current MSISDN remains.
    """
    cleaner = EmailCleaner()
    body = """Dear Concern,

Please set the credit limit to zero.

MSISDN: 8801895640671

--------------------------------
From: previous sender
Sent: 06-Aug-2026
Subject: previous request

8801805720473
[OLD QUOTED CONTENT]"""
    cleaned = cleaner.clean(body)
    assert "8801805720473" not in cleaned, "Old quoted MSISDN should be removed"
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    print("PASS: Reply with old MSISDN")


def test_forwarded_message():
    """
    Test B: Forwarded message.

    Current message contains a request number.
    Forwarded content contains another number.
    Expected: Only current request number remains.
    """
    cleaner = EmailCleaner()
    body = """Please check this request.

MSISDN: 8801895640671

----- Forwarded message -----
From: old@example.com
Sent: 05-Aug-2026
Subject: old request

8801805720473
"""
    cleaned = cleaner.clean(body)
    assert "8801805720473" not in cleaned, "Forwarded MSISDN should be removed"
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    print("PASS: Forwarded message")


def test_normal_email_headers_not_removed():
    """
    Test C: Normal email headers.

    A normal current email contains words like Subject: or From:.
    Expected: Current content must NOT be incorrectly removed.
    """
    cleaner = EmailCleaner()
    body = """Subject: Please process this request

From: customer@example.com

Please set credit limit to zero for MSISDN: 8801895640671

Thanks"""
    cleaned = cleaner.clean(body)
    assert "8801895640671" in cleaned, "MSISDN should be preserved"
    assert "Please process this request" in cleaned, "Current content should be preserved"
    print("PASS: Normal email headers not removed")


def test_on_wrote_pattern():
    """
    Test: "On <date>, <person> wrote:" pattern removal.

    Expected: Content after "On ... wrote:" is removed.
    """
    cleaner = EmailCleaner()
    body = """Please process this request.

MSISDN: 8801895640671

On Aug 6, 2026, John Doe wrote:
> 8801805720473
> old quoted content
"""
    cleaned = cleaner.clean(body)
    assert "8801805720473" not in cleaned, "Quoted MSISDN should be removed"
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    print("PASS: On ... wrote pattern removed")


def test_original_message_marker():
    """
    Test: "-----Original Message-----" marker removal.

    Expected: Content after marker is removed.
    """
    cleaner = EmailCleaner()
    body = """Please process this request.

MSISDN: 8801895640671

-----Original Message-----
From: old@example.com
Sent: 06-Aug-2026
Subject: old request

8801805720473
"""
    cleaned = cleaner.clean(body)
    assert "8801805720473" not in cleaned, "Original message MSISDN should be removed"
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    print("PASS: Original Message marker removed")


def test_quoted_lines_removal():
    """
    Test: Lines starting with > (quoted text) removal.

    Expected: Quoted lines are removed.
    """
    cleaner = EmailCleaner()
    body = """Please process this request.

MSISDN: 8801895640671

> 8801805720473
> old quoted content
> more quoted text
"""
    cleaned = cleaner.clean(body)
    assert "8801805720473" not in cleaned, "Quoted MSISDN should be removed"
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    print("PASS: Quoted lines removed")


def test_html_blockquote_removal():
    """
    Test: HTML <blockquote> removal.

    Expected: Content inside blockquote is removed.
    """
    cleaner = EmailCleaner()
    body = """Please process this request.

MSISDN: 8801895640671

<blockquote>
<p>8801805720473</p>
<p>old quoted content</p>
</blockquote>
"""
    cleaned = cleaner.clean(body)
    assert "8801805720473" not in cleaned, "Blockquoted MSISDN should be removed"
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    print("PASS: HTML blockquote removed")


def test_signature_removal():
    """
    Test: Signature block removal.

    Expected: Content after signature is removed.
    """
    cleaner = EmailCleaner()
    body = """Please process this request.

MSISDN: 8801895640671

Regards,
John Doe
Customer Experience | Market Operation
Robi Axiata Limited
Mobile: +8801859949108
"""
    cleaned = cleaner.clean(body)
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    assert "8801859949108" not in cleaned, "Signature mobile should be removed"
    print("PASS: Signature removed")


def test_disclaimer_removal():
    """
    Test: Disclaimer removal.

    Expected: Content after DISCLAIMER is removed.
    """
    cleaner = EmailCleaner()
    body = """Please process this request.

MSISDN: 8801895640671

DISCLAIMER: This is a confidential message.
8801805720473
"""
    cleaned = cleaner.clean(body)
    assert "8801895640671" in cleaned, "Current MSISDN should be preserved"
    assert "8801805720473" not in cleaned, "Disclaimer MSISDN should be removed"
    print("PASS: Disclaimer removed")


def test_existing_sample_1_number_block():
    """
    Test D: Existing Sample 1 - Number block without MSISDN label.

    Expected: All 11 MSISDNs extracted, signature mobile NOT extracted.
    """
    cleaner = EmailCleaner()
    body = """Please remove credit limit as per customer request.

8801895640671
8801895625614
8801895625601
8801620265128
8801895625772
8801895625774
8801895625776
8801895625763
8801620265813
8801895640686
8801895625753

Regards,

SAMIM MIA
Customer Experience | Market Operation
Robi Axiata Limited
Mobile: +8801859949108"""
    cleaned = cleaner.clean(body)
    assert "8801895640671" in cleaned
    assert "8801859949108" not in cleaned
    print("PASS: Existing Sample 1 preserved")


def test_existing_sample_3_html_table():
    """
    Test D: Existing Sample 3 - HTML table converted to text.

    Expected: All 9 MSISDNs extracted.
    """
    cleaner = EmailCleaner()
    body = """MSISDN
New Credit Limit Amount

8801895615434
0

8801895624136
0

8801895640401
0

8801895640412
0

8801895615447
0

8801895615442
0

8801895640410
0

8801895640397
0

8801895615443
0"""
    cleaned = cleaner.clean(body)
    assert "8801895615434" in cleaned
    assert "8801895624136" in cleaned
    assert "8801895640401" in cleaned
    print("PASS: Existing Sample 3 preserved")


def test_individual_roaming_exclusion():
    """
    Test: Individual roaming email exclusion.

    Email contains:
    - roaming
    - unbilled usage
    - cards has been declined
    - valid MSISDN

    Expected: is_roaming_unbilled_exclusion returns True, ZERO extraction.
    """
    cleaner = EmailCleaner()
    body = """Dear Concern,

Please have the list of individual roaming customers with unbilled usage (50% and above to Total Limit) whose cards has been declined. Please do the needful from your end.

Ref: 8801895640671"""
    assert cleaner.is_roaming_unbilled_exclusion(body) is True
    cleaned = cleaner.clean(body)
    # After cleaning, the exclusion should still be detected
    assert cleaner.is_roaming_unbilled_exclusion(cleaned) is True
    print("PASS: Individual roaming exclusion detected")


def test_corporate_roaming_exclusion():
    """
    Test: Corporate roaming email exclusion.

    Email contains:
    - roaming
    - unbilled usage
    - cards have been declined
    - valid MSISDN

    Expected: is_roaming_unbilled_exclusion returns True, ZERO extraction.
    """
    cleaner = EmailCleaner()
    body = """Dear Concern,

Please have the list of corporate roaming customers with unbilled usage (50% and above to Total Limit) whose cards have been declined. Please communicate with customers to settle dues in order to ensure uninterrupted roaming service.

Ref: 8801895640671"""
    assert cleaner.is_roaming_unbilled_exclusion(body) is True
    cleaned = cleaner.clean(body)
    assert cleaner.is_roaming_unbilled_exclusion(cleaned) is True
    print("PASS: Corporate roaming exclusion detected")


def test_roaming_exclusion_with_msisdn_table():
    """
    Test: Roaming email with MSISDN table still excluded.

    Even if the email contains a valid MSISDN table, it should be excluded.

    Expected: is_roaming_unbilled_exclusion returns True.
    """
    cleaner = EmailCleaner()
    body = """Dear Concern,

Please have the list of individual roaming customers with unbilled usage (50% and above to Total Limit) whose cards has been declined.

MSISDN
8801895640671
8801895625614"""
    assert cleaner.is_roaming_unbilled_exclusion(body) is True
    print("PASS: Roaming exclusion with MSISDN table detected")


def test_normal_zero_credit_still_works():
    """
    Test: Normal zero credit limit email is NOT excluded.

    Expected: is_roaming_unbilled_exclusion returns False, extraction works.
    """
    cleaner = EmailCleaner()
    body = """Dear Concern,

Please set the credit limit to zero.

MSISDN: 8801895640671

Thanks"""
    assert cleaner.is_roaming_unbilled_exclusion(body) is False
    cleaned = cleaner.clean(body)
    assert "8801895640671" in cleaned
    print("PASS: Normal zero credit email not excluded")


def test_enhancement_report_exclusion():
    """
    Test: Credit limit enhancement report exclusion.

    Expected: is_enhancement_report_exclusion returns True.
    """
    cleaner = EmailCleaner()
    body = """Dear Hasan Bhai,

We have found some Corporate Individual connection from 
CREDIT_LIMIT_ENHANCEMENT_REPORT 07-August-2026. 
Which number new CL was more than BDT: 5000.

MSISDN
ACCT_CODE
ACCT_NAME
...
"""
    assert cleaner.is_enhancement_report_exclusion(body) is True
    print("PASS: Enhancement report exclusion detected")


def test_normal_email_not_enhancement_report():
    """
    Test: Normal credit limit email is NOT excluded as enhancement report.

    Expected: is_enhancement_report_exclusion returns False.
    """
    cleaner = EmailCleaner()
    body = """Dear Concern,

Please set the credit limit to zero.

MSISDN: 8801895640671

Thanks"""
    assert cleaner.is_enhancement_report_exclusion(body) is False
    print("PASS: Normal email not excluded as enhancement report")


def test_regards_in_middle_of_sentence_not_signature():
    """
    Regression test: 'regards' in the middle of a sentence must NOT trigger
    signature removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "As per customer request please do the needful in this regards.\n"
        "\n"
        "Number :\n"
        "\n"
        "8801895626065    0\n"
        "\n"
        "Thanks\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "8801895626065" in cleaned, (
        "Content after 'in this regards.' must be preserved"
    )


def test_regard_in_middle_of_sentence_not_signature():
    """
    Regression test: 'regard' (without 's') in the middle of a sentence must
    NOT trigger signature removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "Please check the request and do the needful in this regard.\n"
        "\n"
        "Number :\n"
        "\n"
        "8801636008924    0\n"
        "\n"
        "Thanks\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "8801636008924" in cleaned, (
        "Content after 'in this regard.' must be preserved"
    )


def test_regards_with_regards_to_not_signature():
    """
    Regression test: 'with regards to' must NOT trigger signature removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "We are writing with regards to the request.\n"
        "\n"
        "Number :\n"
        "\n"
        "8801841956106    0\n"
        "\n"
        "Thanks\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "8801841956106" in cleaned, (
        "Content after 'with regards to the request.' must be preserved"
    )


def test_regards_at_line_start_is_signature():
    """
    Regression test: 'Regards,' at the start of a line MUST trigger signature
    removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "Please do the needful.\n"
        "\n"
        "Regards,\n"
        "Bijoy Das\n"
        "\n"
        "Number :\n"
        "\n"
        "8801636008945    0\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "Regards," not in cleaned, (
        "Signature 'Regards,' at line start must be removed"
    )
    assert "8801636008945" not in cleaned, (
        "Content after 'Regards,' signature must be removed"
    )


def test_best_regards_at_line_start_is_signature():
    """
    Regression test: 'Best Regards,' at the start of a line MUST trigger
    signature removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "Please do the needful.\n"
        "\n"
        "Best Regards,\n"
        "John Doe\n"
        "\n"
        "Number :\n"
        "\n"
        "8801895626076    0\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "Best Regards," not in cleaned, (
        "Signature 'Best Regards,' at line start must be removed"
    )
    assert "8801895626076" not in cleaned, (
        "Content after 'Best Regards,' signature must be removed"
    )


def test_thanks_at_line_start_is_signature():
    """
    Regression test: 'Thanks,' at the start of a line MUST trigger signature
    removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "Please do the needful.\n"
        "\n"
        "Thanks,\n"
        "John Doe\n"
        "\n"
        "Number :\n"
        "\n"
        "8801841956105    0\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "Thanks," not in cleaned, (
        "Signature 'Thanks,' at line start must be removed"
    )
    assert "8801841956105" not in cleaned, (
        "Content after 'Thanks,' signature must be removed"
    )


def test_thank_you_at_line_start_is_signature():
    """
    Regression test: 'Thank you,' at the start of a line MUST trigger signature
    removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "Please do the needful.\n"
        "\n"
        "Thank you,\n"
        "John Doe\n"
        "\n"
        "Number :\n"
        "\n"
        "8801636008939    0\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "Thank you," not in cleaned, (
        "Signature 'Thank you,' at line start must be removed"
    )
    assert "8801636008939" not in cleaned, (
        "Content after 'Thank you,' signature must be removed"
    )


def test_sincerely_at_line_start_is_signature():
    """
    Regression test: 'Sincerely,' at the start of a line MUST trigger signature
    removal.
    """
    body = (
        "Dear Concern,\n"
        "\n"
        "Please do the needful.\n"
        "\n"
        "Sincerely,\n"
        "John Doe\n"
        "\n"
        "Number :\n"
        "\n"
        "8801841956153    0\n"
    )
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    assert "Sincerely," not in cleaned, (
        "Signature 'Sincerely,' at line start must be removed"
    )
    assert "8801841956153" not in cleaned, (
        "Content after 'Sincerely,' signature must be removed"
    )


def run_all_tests():
    """Run all email cleaner tests."""
    print("=" * 60)
    print("EMAIL CLEANER REGRESSION TESTS")
    print("=" * 60)

    tests = [
        test_reply_with_old_msisdn,
        test_forwarded_message,
        test_normal_email_headers_not_removed,
        test_on_wrote_pattern,
        test_original_message_marker,
        test_quoted_lines_removal,
        test_html_blockquote_removal,
        test_signature_removal,
        test_disclaimer_removal,
        test_existing_sample_1_number_block,
        test_existing_sample_3_html_table,
        test_individual_roaming_exclusion,
        test_corporate_roaming_exclusion,
        test_roaming_exclusion_with_msisdn_table,
        test_normal_zero_credit_still_works,
        test_enhancement_report_exclusion,
        test_normal_email_not_enhancement_report,
        test_regards_in_middle_of_sentence_not_signature,
        test_regard_in_middle_of_sentence_not_signature,
        test_regards_with_regards_to_not_signature,
        test_regards_at_line_start_is_signature,
        test_best_regards_at_line_start_is_signature,
        test_thanks_at_line_start_is_signature,
        test_thank_you_at_line_start_is_signature,
        test_sincerely_at_line_start_is_signature,
    ]

    passed = 0
    failed = 0

    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"FAIL: {test.__name__} - {e}")
            failed += 1
        except Exception as e:
            print(f"ERROR: {test.__name__} - {e}")
            failed += 1

    print()
    print("=" * 60)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)

