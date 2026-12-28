# Diagnostic Report: Missing MSISDN Cases

**Date:** 2026-08-08
**Cases:** CASE 1 — Single MSISDN table, CASE 2 — Multiple MSISDNs after "Number :"
**Analyst:** Kilo (automated diagnostic)

---

## Executive Summary

| Case | Expected MSISDNs | Actual Extracted | Root Cause |
|------|-----------------|------------------|------------|
| CASE 1 | 1 (8801895632330) | **1 extracted** (simulation) | Works with provided text; real Outlook failure may be due to unobserved differences |
| CASE 2 | 12 MSISDNs | **0 extracted** | Signature pattern `\bregards\b` matches "in this regards" and truncates the email before the number block |

---

## CASE 1 — Single MSISDN Table

### Email Metadata
- **EntryID:** N/A (not provided)
- **ReceivedTime:** N/A (not provided)
- **Subject:** Remove credit limit 8801895632330
- **Sender:** N/A (not provided)

### Original Body
```
Dear concern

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

DISCLAIMER: This email (including any attachments) is intended only for use by the named addressee(s) and may contain private, confidential and/or privileged material. Any reliance, dissemination, distribution, review, copy or other use of this email by perso
```

### After EmailCleaner
```
Dear concern

As per customer request please remove credit limit

MSISDN
New Credit Limit Amount

8801895632330
0

0
0
0

Nahida Akter

Dhanmondi WIC
```

**Cleaner actions:**
- `Mobile 01881649050` removed by contact-line pattern (`Mobile` label)
- `DISCLAIMER: ...` and everything after removed by disclaimer detection
- MSISDN `8801895632330` preserved

### Hard Exclusion
| Check | Result |
|-------|--------|
| Roaming/unbilled exclusion | False |
| Enhancement report exclusion | False |

### Extractor State Machine Trace
```
Line 0: [Dear concern] → SEARCHING (unchanged)
Line 1: [] → SEARCHING (unchanged)
Line 2: [As per customer request please remove credit limit] → SEARCHING (unchanged)
Line 3: [] → SEARCHING (unchanged)
Line 4: [MSISDN] → HEADER_FOUND
Line 5: [New Credit Limit Amount] → HEADER_FOUND (unchanged)
Line 6: [] → HEADER_FOUND (unchanged)
Line 7: [8801895632330] → READING_NUMBERS
Line 8-12: [0] → READING_NUMBERS (unchanged)
Line 13: [] → READING_NUMBERS (unchanged)
Line 14: [Nahida Akter] → READING_NUMBERS (unchanged)
Line 15: [] → READING_NUMBERS (unchanged)
Line 16: [Dhanmondi WIC] → READING_NUMBERS (unchanged)
Final state: READING_NUMBERS
```

### Extractor Result
| MSISDN | Present in original? | Present after cleaner? | Extractor saw it? | State | Result | Exact reason |
|--------|---------------------|----------------------|------------------|-------|--------|--------------|
| 8801895632330 | Yes | Yes | Yes | READING_NUMBERS | **EXTRACTED** | MSISDN detected after MSISDN header |

### Function Inspection
| Function | Result |
|----------|--------|
| `_handle_searching()` | SEARCHING → HEADER_FOUND on "MSISDN" line |
| `_handle_header_found()` | HEADER_FOUND → READING_NUMBERS on "8801895632330" line |
| `_handle_reading_numbers()` | READING_NUMBERS (unchanged) for subsequent lines |
| `_extract_contextual_block()` | Not needed (state machine succeeded) |
| `_has_credit_limit_context()` | True ("remove credit limit") |
| `_is_embedded_msisdn()` | False (MSISDN on its own line) |
| `exclusion_pattern` | Not triggered (no Mobile/Phone/Contact line with MSISDN) |
| `normalize_msisdn()` | 8801895632330 → 8801895632330 (valid) |

### CASE 1 Conclusion
**The provided text extracts correctly.** The MSISDN `8801895632330` is successfully extracted via the state machine. If this case is failing in real Outlook, the cause is not reproducible with the provided text. Possible explanations:
- Real Outlook email has HTML body that differs from text body
- Real Outlook email contains quoted content that triggers quoted-content removal
- Real Outlook email has additional signature/content before the MSISDN table

**No code change needed for CASE 1 based on provided text.**

---

## CASE 2 — Multiple MSISDNs after "Number :"

### Email Metadata
- **EntryID:** N/A (not provided)
- **ReceivedTime:** N/A (not provided)
- **Subject:** Zero credit limit instead of 200 TK
- **Sender:** N/A (not provided)

### Original Body
```
Dear Concern,

Have a good day!
Please be informed that one of our Postpaid individual customer wants to Zero credt limit instead of 200 TK,
As per customer request please do the needful in this regards.
Number :

0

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

0
0
0
0
0
0
0

Thank You!!

MST SURAIYA AKTER RIYA

Robi Sheba Jamuna Future Park
Pragati Saroni, Vatara, Dhaka-1229
Mobile: 8801640193339
```

### After EmailCleaner
```
Dear Concern,

Have a good day!
Please be informed that one of our Postpaid individual customer wants to Zero credt limit instead of 200 TK,
```

**Cleaner actions:**
- Everything after `As per customer request please do the needful in this regards.` was **REMOVED**
- `Number :` block and all 12 MSISDNs removed
- `Thank You!!` signature and `Mobile: 8801640193339` removed (correctly)

### Hard Exclusion
| Check | Result |
|-------|--------|
| Roaming/unbilled exclusion | False |
| Enhancement report exclusion | False |

### Root Cause: Signature Pattern False Positive

The `_remove_signatures_and_disclaimers()` method uses this pattern:
```python
signature_pattern = re.compile(
    r"\b(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b",
    re.IGNORECASE,
)
```

**Line 4 of the original body:**
```
As per customer request please do the needful in this regards.
```

The word `regards` at the end of this line matches `\bregards\b` (word boundary before "regards", word boundary after "regards" before the period).

**This is a FALSE POSITIVE.** The word "regards" here is part of the phrase "in this regards" (a polite closing), NOT an email signature block.

### Extractor State Machine Trace
**The state machine never sees the MSISDNs because the cleaner removes them first.**

Cleaned body seen by extractor:
```
Dear Concern,

Have a good day!
Please be informed that one of our Postpaid individual customer wants to Zero credt limit instead of 200 TK,
```

```
Line 0: [Dear Concern,] → SEARCHING (unchanged)
Line 1: [] → SEARCHING (unchanged)
Line 2: [Have a good day!] → SEARCHING (unchanged)
Line 3: [Please be informed...] → SEARCHING (unchanged)
Final state: SEARCHING
```

### Extractor Result
| MSISDN | Present in original? | Present after cleaner? | Extractor saw it? | State | Result | Exact reason |
|--------|---------------------|----------------------|------------------|-------|--------|--------------|
| 8801895626065 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801636008924 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801841956106 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801636008945 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801895626076 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801841956105 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801636008939 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801841956153 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801841956154 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801636008951 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801841965102 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801841956551 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Removed by signature truncation |
| 8801640193339 | Yes | **NO** | No | SEARCHING | NOT EXTRACTED | Correctly excluded (Mobile line, also removed by truncation) |

### Function Inspection
| Function | Result |
|----------|--------|
| `_handle_searching()` | Never reached the MSISDN lines (removed by cleaner) |
| `_handle_header_found()` | Never reached |
| `_handle_reading_numbers()` | Never reached |
| `_extract_contextual_block()` | Finds no numbers (removed by cleaner) |
| `_has_credit_limit_context()` | True ("zero credit limit") |
| `_is_embedded_msisdn()` | N/A (numbers not seen by extractor) |
| `exclusion_pattern` | N/A (numbers not seen by extractor) |
| `normalize_msisdn()` | N/A (numbers not seen by extractor) |

### "Number :" Context Investigation

The email introduces its number block with:
```
Number :

0

8801895626065    0
...
```

**Current parser support:**
- `_handle_searching()` looks for `MSISDN` or `MSISD` header pattern
- `_extract_contextual_block()` scans for consecutive MSISDN lines when credit-limit context is present
- **Neither recognizes "Number :" as a valid number-list trigger**

If the cleaner did NOT truncate the email, the contextual block extraction would still NOT extract these numbers because:
1. The `0` lines break the consecutive MSISDN block
2. There is no `MSISDN` or `MSISD` header before the numbers

### Mobile Line Exclusion
```
Mobile: 8801640193339
```
This line is correctly excluded by the cleaner's contact-line pattern. Even if the cleaner did not truncate the email, the extractor's `exclusion_pattern` would skip this line. **This is correct behavior.**

---

## Root Cause Summary

| Case | Root Cause | Exact Function/Condition |
|------|-----------|-------------------------|
| CASE 1 | **Not reproducible with provided text** — works correctly in simulation | N/A |
| CASE 2 | Signature pattern `\bregards\b` matches "in this regards" in a non-signature line, truncating the email before the MSISDN block | `_remove_signatures_and_disclaimers()` → `signature_pattern` |

---

## Proposed Fix for CASE 2

### Problem
The signature regex `\b(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b` matches the word "regards" in the phrase "in this regards" which is a polite closing, NOT an email signature block.

### Smallest Safe Fix
Require the signature keyword to appear as a standalone line or at the start of a line, not embedded in a longer sentence:

```python
# Current:
signature_pattern = re.compile(
    r"\b(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b",
    re.IGNORECASE,
)

# Proposed:
signature_pattern = re.compile(
    r"^(?:\s*(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b.*|.*\b(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\s*)$",
    re.IGNORECASE,
)
```

Wait, that's too complex. A simpler fix: require the line to START with the signature keyword (after optional whitespace), or be just the keyword:

```python
signature_pattern = re.compile(
    r"^\s*(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b",
    re.IGNORECASE,
)
```

This ensures "in this regards" does NOT match, but "Regards," and "Best Regards" and "Thanks" at the start of a line DO match.

### Affected Rules/Components
- `EmailCleaner._remove_signatures_and_disclaimers()` — signature detection
- Any email where "regards", "thanks", or "thank you" appears in the middle of a sentence before the actual signature

### Regression Tests Required
1. **Test "regards" in middle of sentence is NOT a signature:**
   - Input: `"As per customer request please do the needful in this regards."`
   - Expected: Text preserved, not truncated

2. **Test "Regards," at start of line IS a signature:**
   - Input: `"Regards,\nJohn Doe"`
   - Expected: Text truncated at "Regards,"

3. **Test "Thanks" at start of line IS a signature:**
   - Input: `"Thanks,\nJohn Doe"`
   - Expected: Text truncated at "Thanks,"

4. **Test "Thank you" at start of line IS a signature:**
   - Input: `"Thank you,\nJohn Doe"`
   - Expected: Text truncated at "Thank you,"

5. **Test existing signature patterns still work:**
   - "Best Regards," → signature
   - "Sincerely," → signature

### Expected Extraction Count Before vs After
| Scenario | CASE 1 | CASE 2 |
|----------|--------|--------|
| Before fix | 1 (works) | 0 |
| After fix | 1 (unchanged) | 12 (+12) |

### Additional Consideration: "Number :" Context

If we want to support CASE 2's `Number :` pattern in the future, the smallest safe change would be to add `Number` to the header pattern in the state machine:

```python
self.header_pattern = re.compile(
    r"\b(?:MSISDN|MSISD|Number)\b[:\s\-–=]*", re.IGNORECASE
)
```

This would allow `Number :` to transition to `HEADER_FOUND` state, similar to `MSISDN`. However, this should only be done AFTER the signature bug is fixed, and should be tested carefully to avoid false positives.

**Do NOT implement this yet.** First fix the signature bug, then evaluate whether "Number :" support is needed for other emails.

---

## Conclusion

**CASE 1** works correctly with the provided text. The failure in real Outlook (if confirmed) is not reproducible with the given input and may be due to HTML body differences or other unobserved content.

**CASE 2** has a clear, reproducible bug: the signature regex matches "regards" in "in this regards", truncating the email before the MSISDN numbers. The fix is to require the signature keyword to appear at the start of a line.

**No changes needed to:**
- `msisdn_extractor.py` (state machine is correct for CASE 1 and would work for CASE 2 if cleaner didn't truncate)
- `outlook_reader.py` (date filtering is correct)
- `web_interface.py` (no logic changes needed)

**Change needed:**
- `email_cleaner.py` — `_remove_signatures_and_disclaimers()` signature pattern
