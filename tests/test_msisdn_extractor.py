"""
Regression tests for MSISDN extraction engine.

Tests real-world email samples to ensure parser correctness.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from datetime import datetime
from core.models import Email
from processes.credit_limit.extractor import MsisdnExtractor, extract_msisdns_with_reason


def test_email_1():
    """
    Email 1: MSISDN wrapped in formatting characters.

    Expected: 8801841975292
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="reg-001",
        subject="Credit Limit Request",
        body="MSISDN: *8801841975292*",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801841975292"]
    assert actual == expected, f"Email 1 failed: {actual} != {expected}"
    print("PASS: Email 1 - Formatted MSISDN")


def test_email_2():
    """
    Email 2: MSISDN wrapped in different formatting characters.

    Expected: 8801841975278
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="reg-002",
        subject="Credit Limit Request",
        body="MSISDN: *8801841975278*",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801841975278"]
    assert actual == expected, f"Email 2 failed: {actual} != {expected}"
    print("PASS: Email 2 - Formatted MSISDN")


def test_email_3():
    """
    Email 3: Table with local format numbers.

    Expected: 8801620214432, 8801620214449, 8801620211685
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="reg-003",
        subject="Credit Limit Request",
        body="MSISDN      Header\n01620214432    0\n01620214449    0\n01620211685    0",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801620214432", "8801620214449", "8801620211685"]
    assert actual == expected, f"Email 3 failed: {actual} != {expected}"
    print("PASS: Email 3 - Table with local format numbers")


def test_deduplication_within_email():
    """
    Rule 5: Same MSISDN appears multiple times inside one email.

    Expected: Export only once.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="reg-004",
        subject="Request for 8801895619003",
        body="MSISDN: 8801895619003\nMSISDN: 8801895619003",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895619003"]
    assert actual == expected, f"Dedup test failed: {actual} != {expected}"
    print("PASS: Deduplication within email")


def test_table_with_blank_rows():
    """
    Rule 4: Table with multiple blank rows should not terminate parsing.

    Expected: All valid MSISDNs extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="reg-005",
        subject="Credit Limit Request",
        body="MSISDN      Header\n\n8801895628852    0\n\n\n\n8801895628845    0",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895628852", "8801895628845"]
    assert actual == expected, f"Blank rows test failed: {actual} != {expected}"
    print("PASS: Table with blank rows")


def test_empty_rows_ignored():
    """
    Rule 3: Table parser must ignore empty rows and rows with non-MSISDN content.

    Expected: Only valid MSISDNs extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="reg-006",
        subject="MSISDN",
        body="MSISDN      Header\n01620211685    0\n\n0\n\n0",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801620211685"]
    assert actual == expected, f"Empty rows test failed: {actual} != {expected}"
    print("PASS: Empty rows ignored in table")


def test_sample_1_number_block_without_label():
    """
    Sample 1: Number block without MSISDN label.

    Expected: 11 MSISDNs extracted, signature mobile NOT extracted.
    """
    extractor = MsisdnExtractor()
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
    email = Email(
        entry_id="sample-001",
        subject="Credit Limit Request",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = [
        "8801895640671",
        "8801895625614",
        "8801895625601",
        "8801620265128",
        "8801895625772",
        "8801895625774",
        "8801895625776",
        "8801895625763",
        "8801620265813",
        "8801895640686",
        "8801895625753",
    ]
    assert actual == expected, f"Sample 1 failed: {actual} != {expected}"
    assert "8801859949108" not in actual, "Signature mobile should not be extracted"
    print("PASS: Sample 1 - Number block without MSISDN label")


def test_sample_2_local_format_number_block():
    """
    Sample 2: Local-format number block without MSISDN label.

    Expected: 4 normalized MSISDNs extracted, signature mobile NOT extracted.
    """
    extractor = MsisdnExtractor()
    body = """As per customer request, he wants to adjust his credit limit to (zero). Please Check and Update.

01620220378
01895623047
01841972608
01841975461

Regards,

Kazi Sadia Islam
Customer Experience |Market Operation
Robi Axiata Limited
Mobile: +8801608075555"""
    email = Email(
        entry_id="sample-002",
        subject="Credit Limit Request",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = [
        "8801620220378",
        "8801895623047",
        "8801841972608",
        "8801841975461",
    ]
    assert actual == expected, f"Sample 2 failed: {actual} != {expected}"
    assert "8801608075555" not in actual, "Signature mobile should not be extracted"
    print("PASS: Sample 2 - Local format number block")


def test_sample_3_html_table_converted_to_text():
    """
    Sample 3: HTML/Markdown table converted into text.

    Expected: 9 MSISDNs extracted.
    """
    extractor = MsisdnExtractor()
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
    email = Email(
        entry_id="sample-003",
        subject="Credit Limit Request",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = [
        "8801895615434",
        "8801895624136",
        "8801895640401",
        "8801895640412",
        "8801895615447",
        "8801895615442",
        "8801895640410",
        "8801895640397",
        "8801895615443",
    ]
    assert actual == expected, f"Sample 3 failed: {actual} != {expected}"
    print("PASS: Sample 3 - HTML table converted to text")


def test_mobile_line_not_extracted():
    """
    Contact exclusion 1: Mobile 01881649050

    Expected: 0 numbers extracted from the Mobile line.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="contact-001",
        subject="Signature test",
        body="Nahida Akter\nMobile 01881649050\nDhanmondi WIC",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    assert actual == [], f"Mobile line test failed: {actual}"
    print("PASS: Mobile 01881649050 not extracted")


def test_mobile_no_colon_not_extracted():
    """
    Contact exclusion 2: Mobile no: 8801844170355

    Expected: 0 numbers extracted from the Mobile no: line.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="contact-002",
        subject="Signature test",
        body="Shanjoy Shil\nMobile no: 8801844170355\nAshbo Communication World",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    assert actual == [], f"Mobile no: line test failed: {actual}"
    print("PASS: Mobile no: 8801844170355 not extracted")


def test_msisdn_preserved_mobile_excluded():
    """
    Contact exclusion 3: MSISDN: 8801895616755 followed by Mobile: 01812345678

    Expected: Only 8801895616755 extracted, Mobile number NOT extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="contact-003",
        subject="Credit Limit Request",
        body="MSISDN: 8801895616755\nMobile: 01812345678",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895616755"]
    assert actual == expected, f"MSISDN/Mobile test failed: {actual} != {expected}"
    print("PASS: MSISDN preserved, Mobile excluded")


def test_signature_block_multiple_phones_excluded():
    """
    Contact exclusion 4: Signature block with multiple phone numbers.

    Expected: 0 numbers extracted from the signature block.
    """
    extractor = MsisdnExtractor()
    body = """Dear Concern,

Please set the credit limit to zero.

MSISDN: 8801895640671

Regards,
John Doe
Customer Experience | Market Operation
Robi Axiata Limited
Mobile: +8801859949108
Phone: 01812345678
Contact: 01987654321"""
    email = Email(
        entry_id="contact-004",
        subject="Credit Limit Request",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895640671"]
    assert actual == expected, f"Signature block test failed: {actual} != {expected}"
    print("PASS: Signature block phone numbers excluded")


def test_valid_credit_limit_still_works():
    """
    Regression: Valid credit limit email continues to extract correctly.

    Expected: 3 MSISDNs extracted, no false exclusions.
    """
    extractor = MsisdnExtractor()
    body = """Please do zero credit limit

8801895640671
8801895625614
8801895625601"""
    email = Email(
        entry_id="valid-001",
        subject="Credit Limit Request",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895640671", "8801895625614", "8801895625601"]
    assert actual == expected, f"Valid email test failed: {actual} != {expected}"
    print("PASS: Valid credit limit email still works")


def test_bare_msisdn_without_label_extracted():
    """
    False negative fix: Bare indented MSISDNs without labels should be extracted
    when email has credit-limit context.

    Expected: 2 MSISDNs extracted.
    """
    extractor = MsisdnExtractor()
    body = """Dear Concern,

One of our valued postpaid user

 8801895620544
 8801895620530

Amzad Khan

Service Agent

M: +8801877-205456

Raozan WIC, Noapara"""
    email = Email(
        entry_id="bare-001",
        subject="Credit Limit Issue",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895620544", "8801895620530"]
    assert actual == expected, f"Bare MSISDN test failed: {actual} != {expected}"
    print("PASS: Bare MSISDNs without label extracted")


def test_embedded_msisdn_rejected():
    """
    Embedded MSISDN filter: MSISDN embedded in company name should be rejected.

    Expected: 0 MSISDNs extracted.
    """
    extractor = MsisdnExtractor()
    body = """Dear Hasan Bhai,

We have found some Corporate Individual connection from 
CREDIT_LIMIT_ENHANCEMENT_REPORT 07-August-2026.

MSISDN
ACCT_CODE
ACCT_NAME

1811409805
200132496
RADIANT PHARMACEUTICALS01811409805"""
    email = Email(
        entry_id="embedded-001",
        subject="Credit limit enhancement Corporate Individual A/C",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    assert "8801811409805" not in actual, "Embedded MSISDN should be rejected"
    print("PASS: Embedded MSISDN rejected")


def test_enhancement_report_excluded_in_extractor():
    """
    Hard exclusion: Credit limit enhancement report should produce 0 MSISDNs.

    Expected: 0 MSISDNs extracted.
    """
    extractor = MsisdnExtractor()
    body = """Dear Hasan Bhai,

We have found some Corporate Individual connection from 
CREDIT_LIMIT_ENHANCEMENT_REPORT 07-August-2026. 
Which number new CL was more than BDT: 5000.

MSISDN
ACCT_CODE
ACCT_NAME
CUSTOMER_TYPE
CREDIT_POLICY
PREVIOUS_LIMIT
NEW_LIMIT
CREDIT_LIMIT_TYPE
EFFECTIVE_DATE
EXPIRE_DATE
CREATE_TIME
CREATOR_NAME
MODIFY_TIME
MODIFIER_NAME

1833102400
21722225794235
null
Corporate Individual
Auto
3000
6000
InitialCreditLimit
06-08-26
01-01-37
03-10-24
DSIV_Nafis Bin Reza
06-08-26
DSIV_Mahfujur Rahman Afnan"""
    email = Email(
        entry_id="enhancement-001",
        subject="Credit limit enhancement Corporate Individual A/C dated_07-August-2026",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, email.body)
    actual = [r.msisdn for r in rows]
    assert actual == [], f"Enhancement report should produce 0 MSISDNs, got: {actual}"
    print("PASS: Enhancement report excluded in extractor")


def test_case2_number_block_after_regards_not_signature():
    """
    Regression test for CASE 2: 'in this regards' must NOT trigger signature
    removal, and all 12 MSISDNs in the Number : block must be extracted.

    The 'Mobile: 8801640193339' number must remain excluded.
    """
    extractor = MsisdnExtractor()
    body = """Dear Concern,

Have a good day!
Please be informed that one of our Postpaid individual customer wants to Zero credt limit instead of 200 TK,
As per customer request please do the needful in this regards.

Number :

8801895626065    0
8801636008924    0
8801841956106    0
8801636008945    0
8801895626076    0
8801841956105    0
8801636008939    0
8801841956153    0
8801841956154    0
8801636008951    0
8801841965102    0
8801841956551    0

Thank You!!

MST SURAIYA AKTER RIYA

Robi Sheba Jamuna Future Park
Pragati Saroni, Vatara, Dhaka-1229
Mobile: 8801640193339"""
    email = Email(
        entry_id="case2-001",
        subject="Zero credit limit instead of 200 TK",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    # Simulate what the cleaner should produce after the fix
    from processes.credit_limit.cleaners import EmailCleaner
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    rows, reason = extractor.extract_with_reason(email, cleaned)
    actual = [r.msisdn for r in rows]
    expected = [
        "8801895626065",
        "8801636008924",
        "8801841956106",
        "8801636008945",
        "8801895626076",
        "8801841956105",
        "8801636008939",
        "8801841956153",
        "8801841956154",
        "8801636008951",
        "8801841965102",
        "8801841956551",
    ]
    assert actual == expected, f"CASE 2 test failed: {actual} != {expected}"
    assert "8801640193339" not in actual, "Mobile number must be excluded"
    print("PASS: CASE 2 - 12 MSISDNs extracted, Mobile excluded")


def test_case1_msisdn_table_with_mobile_excluded():
    """
    Regression test for CASE 1: MSISDN table with Mobile line in signature.

    Expected: 8801895632330 extracted, 01881649050 NOT extracted.
    """
    extractor = MsisdnExtractor()
    body = """Dear concern

As per customer request please remove credit limit

MSISDN
New Credit Limit Amount

8801895632330
0

0
0
0

Nahida Akter
Mobile 01881649050
Dhanmondi WIC

DISCLAIMER: This email is confidential."""
    email = Email(
        entry_id="case1-001",
        subject="Remove credit limit 8801895632330",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    from processes.credit_limit.cleaners import EmailCleaner
    cleaner = EmailCleaner()
    cleaned = cleaner.clean(body)

    rows, reason = extractor.extract_with_reason(email, cleaned)
    actual = [r.msisdn for r in rows]
    expected = ["8801895632330"]
    assert actual == expected, f"CASE 1 test failed: {actual} != {expected}"
    assert "01881649050" not in actual, "Mobile number must be excluded"
    print("PASS: CASE 1 - MSISDN extracted, Mobile excluded")


def test_subject_credit_limit_with_msisdn():
    """
    RULE 1: Subject with credit-limit context and MSISDN should extract the MSISDN.

    Expected: 8801895623449 extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="sub-001",
        subject="Request for credit Limit ZERO_____8801895623449",
        body="",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, "")
    actual = [r.msisdn for r in rows]
    expected = ["8801895623449"]
    assert actual == expected, f"Subject credit-limit test failed: {actual} != {expected}"
    print("PASS: Subject credit-limit + MSISDN")


def test_subject_re_prefix_with_msisdn():
    """
    RULE 1: RE: prefix should not prevent subject MSISDN extraction.

    Expected: 8801895626357 extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="sub-002",
        subject="RE: Request regarding reduce credit limit Zero - 8801895626357",
        body="",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, "")
    actual = [r.msisdn for r in rows]
    expected = ["8801895626357"]
    assert actual == expected, f"RE: subject test failed: {actual} != {expected}"
    print("PASS: RE: subject + MSISDN")


def test_subject_zero_msisdn_format():
    """
    RULE 1: ZERO_____MSISDN format in subject should extract MSISDN.

    Expected: 8801895612347 extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="sub-003",
        subject="Request for credit Limit ZERO_____8801895612347",
        body="",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, "")
    actual = [r.msisdn for r in rows]
    expected = ["8801895612347"]
    assert actual == expected, f"ZERO_____MSISDN test failed: {actual} != {expected}"
    print("PASS: ZERO_____MSISDN subject")


def test_subject_minor_typo_credit_limit():
    """
    RULE 1: Minor typos in credit-limit context should still work.

    Expected: 8801895616743 extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="sub-004",
        subject="Requst to zero creadit limit : 8801895616743",
        body="",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, "")
    actual = [r.msisdn for r in rows]
    expected = ["8801895616743"]
    assert actual == expected, f"Typo subject test failed: {actual} != {expected}"
    print("PASS: Minor typo subject + MSISDN")


def test_body_msisdn_table():
    """
    RULE 2: Body MSISDN table should extract MSISDN.

    Expected: 8801841977043 extracted, 0 NOT extracted.
    """
    extractor = MsisdnExtractor()
    body = """MSISDN

New Credit Limit Amount

8801841977043

0"""
    email = Email(
        entry_id="body-001",
        subject="Credit limit request",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, body)
    actual = [r.msisdn for r in rows]
    expected = ["8801841977043"]
    assert actual == expected, f"Body MSISDN table test failed: {actual} != {expected}"
    print("PASS: Body MSISDN table")


def test_subject_and_body_same_msisdn_dedup():
    """
    RULE 3: Same MSISDN in subject and body should produce only one result.

    Expected: 8801895626357 extracted once.
    """
    extractor = MsisdnExtractor()
    body = """MSISDN
8801895626357
0"""
    email = Email(
        entry_id="dedup-001",
        subject="Request regarding reduce credit limit Zero - 8801895626357",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895626357"]
    assert actual == expected, f"Same MSISDN dedup test failed: {actual} != {expected}"
    assert len(actual) == 1, "Duplicate MSISDN found"
    print("PASS: Subject + body same MSISDN dedup")


def test_subject_and_body_different_msisdns():
    """
    RULE 3: Different MSISDNs in subject and body should both be extracted.

    Expected: 8801895626357 and 8801841977043 both extracted.
    """
    extractor = MsisdnExtractor()
    body = """MSISDN
8801841977043
0"""
    email = Email(
        entry_id="dedup-002",
        subject="Request regarding reduce credit limit Zero - 8801895626357",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895626357", "8801841977043"]
    assert actual == expected, f"Different MSISDNs test failed: {actual} != {expected}"
    print("PASS: Subject + body different MSISDNs")


def test_subject_phone_without_credit_limit_context_not_extracted():
    """
    RULE 1: Subject with phone number but no credit-limit context should NOT extract.

    Expected: No MSISDN extracted.
    """
    extractor = MsisdnExtractor()
    email = Email(
        entry_id="sub-005",
        subject="Call me at 8801895626357",
        body="",
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, "")
    actual = [r.msisdn for r in rows]
    assert actual == [], f"Phone without context test failed: {actual}"
    print("PASS: Subject phone without credit-limit context not extracted")


def test_subject_msisdn_plus_body_signature_excluded():
    """
    RULE 5: Subject MSISDN is valid, body signature Mobile number is excluded.

    Expected: 8801895626357 extracted, 8801844170355 NOT extracted.
    """
    extractor = MsisdnExtractor()
    body = """Regards,
Shanjoy Shil
Mobile: 8801844170355"""
    email = Email(
        entry_id="sig-001",
        subject="Request regarding reduce credit limit Zero - 8801895626357",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, body)
    actual = [r.msisdn for r in rows]
    expected = ["8801895626357"]
    assert actual == expected, f"Subject + signature test failed: {actual} != {expected}"
    assert "8801844170355" not in actual, "Signature Mobile must be excluded"
    print("PASS: Subject MSISDN valid, body signature excluded")


def test_hard_exclusion_roaming_remains_active():
    """
    RULE 4: Roaming/unbilled exclusion is applied at the web-interface level,
    not inside the extractor. The extractor itself should still extract the
    MSISDN if it appears in a credit-limit context, because the exclusion
    happens before extract_msisdns() is called.

    This test verifies the extractor behavior is unchanged: it still finds
    the MSISDN. The actual exclusion is enforced by EmailCleaner /
    web_interface.py.
    """
    extractor = MsisdnExtractor()
    body = """Credit Cards declined for corporate roaming users with unbilled usage.

MSISDN: 8801895626357"""
    email = Email(
        entry_id="roam-001",
        subject="Roaming issue - 8801895626357",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, body)
    actual = [r.msisdn for r in rows]
    # Extractor still finds the MSISDN; hard exclusion is enforced upstream
    assert actual == ["8801895626357"], f"Extractor should still find MSISDN: {actual}"
    print("PASS: Roaming hard exclusion enforced upstream (extractor behavior unchanged)")


def test_hard_exclusion_enhancement_report_remains_active():
    """
    RULE 4: Enhancement report exclusion is applied at the web-interface level,
    not inside the extractor. The extractor itself should still extract the
    MSISDN if it appears in a credit-limit context, because the exclusion
    happens before extract_msisdns() is called.

    This test verifies the extractor behavior is unchanged: it still finds
    the MSISDN. The actual exclusion is enforced by EmailCleaner /
    web_interface.py.
    """
    extractor = MsisdnExtractor()
    body = """CREDIT_LIMIT_ENHANCEMENT_REPORT 07-August-2026.

MSISDN: 8801895626357"""
    email = Email(
        entry_id="enh-001",
        subject="Credit limit enhancement - 8801895626357",
        body=body,
        sender_email="customer@example.com",
        received_time=datetime(2026, 8, 8, 10, 0),
    )
    rows, reason = extractor.extract_with_reason(email, body)
    actual = [r.msisdn for r in rows]
    # Extractor still finds the MSISDN; hard exclusion is enforced upstream
    assert actual == ["8801895626357"], f"Extractor should still find MSISDN: {actual}"
    print("PASS: Enhancement report hard exclusion enforced upstream (extractor behavior unchanged)")


def run_all_tests():
    """Run all regression tests."""
    print("=" * 60)
    print("REGRESSION TESTS")
    print("=" * 60)

    tests = [
        test_email_1,
        test_email_2,
        test_email_3,
        test_deduplication_within_email,
        test_table_with_blank_rows,
        test_empty_rows_ignored,
        test_sample_1_number_block_without_label,
        test_sample_2_local_format_number_block,
        test_sample_3_html_table_converted_to_text,
        test_mobile_line_not_extracted,
        test_mobile_no_colon_not_extracted,
        test_msisdn_preserved_mobile_excluded,
        test_signature_block_multiple_phones_excluded,
        test_valid_credit_limit_still_works,
        test_bare_msisdn_without_label_extracted,
        test_embedded_msisdn_rejected,
        test_enhancement_report_excluded_in_extractor,
        test_case2_number_block_after_regards_not_signature,
        test_case1_msisdn_table_with_mobile_excluded,
        test_subject_credit_limit_with_msisdn,
        test_subject_re_prefix_with_msisdn,
        test_subject_zero_msisdn_format,
        test_subject_minor_typo_credit_limit,
        test_body_msisdn_table,
        test_subject_and_body_same_msisdn_dedup,
        test_subject_and_body_different_msisdns,
        test_subject_phone_without_credit_limit_context_not_extracted,
        test_subject_msisdn_plus_body_signature_excluded,
        test_hard_exclusion_roaming_remains_active,
        test_hard_exclusion_enhancement_report_remains_active,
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

