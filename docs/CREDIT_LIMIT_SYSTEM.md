# Credit Limit Email Reporting System — Documentation

## 1. Overview

This document records the actual work completed on the **Credit Limit email reporting system** as of the current codebase state.

The system reads Outlook emails from a dedicated `Credit Limit Requests` folder, normalizes and cleans the content, extracts MSISDN numbers using a state-machine parser, applies hard exclusions for non-actionable emails, and exports the results to Excel.

**Current scope:** Credit Limit processing only.  
**Target platform:** Windows + Outlook COM + Flask web UI.

---

## 2. Current System Architecture

```
Outlook COM (Credit Limit Requests folder)
        │
        ▼
  OutlookReader (outlook_reader.py)
        │
        ▼
  List[Email]  ──────────────────────┐
        │                           │
        ▼                           │
  Flask Web UI (web_interface.py)    │
        │                           │
        ▼                           │
  EmailCleaner (email_cleaner.py)    │
        │                           │
        ▼                           │
  Cleaned body text                  │
        │                           │
        ▼                           │
  MsisdnExtractor (msisdn_extractor.py)
        │
        ▼
  List[MsisdnRow]
        │
        ▼
  ExcelExporter → Excel file
```

**Key modules:**

| Module | File | Responsibility |
|--------|------|----------------|
| OutlookReader | `src/outlook_reader.py` | Outlook COM connection, folder discovery, date filtering |
| EmailCleaner | `src/email_cleaner.py` | HTML-to-text, quoted-content removal, signature/disclaimer removal |
| MsisdnExtractor | `src/msisdn_extractor.py` | State-machine MSISDN extraction, context detection, typo normalization |
| ExcelExporter | `src/excel_exporter.py` | Excel output generation |
| Web UI | `web_interface.py` | Flask form, orchestration, hard exclusions |

---

## 3. Outlook Email Reading (`outlook_reader.py`)

### 3.1 Folder Discovery

- Connects to Outlook COM via `win32com.client`.
- Searches all stores for a folder named `Credit Limit Requests`.
- Preferred location: `Shanjoy_23_05_26 -> Inbox -> Credit Limit Requests`.
- Falls back to the first matching folder name if the preferred store is not found.

### 3.2 Date Filtering — Bangladesh Local Time

The application selects emails for a **Bangladesh calendar date** (`Asia/Dhaka`, UTC+6).

**Boundary calculation (08-Aug-2026 example):**

```
Bangladesh start: 2026-08-08 00:00:00 +06:00
UTC start:       2026-08-07 18:00:00 +00:00

Bangladesh end:   2026-08-08 23:59:59 +06:00
UTC end:          2026-08-08 17:59:59 +00:00
```

**Implementation:**

```python
from zoneinfo import ZoneInfo
from datetime import datetime, timezone

DHAKA_TZ = ZoneInfo("Asia/Dhaka")

# Convert selected range to aware Dhaka datetimes
parsed_from_dhaka = parsed_from.replace(tzinfo=DHAKA_TZ)
parsed_to_dhaka = parsed_to.replace(tzinfo=DHAKA_TZ)

# Convert to UTC for comparison
start_utc = parsed_from_dhaka.astimezone(timezone.utc)
end_utc = parsed_to_dhaka.astimezone(timezone.utc)

# For each Outlook item:
if received_time.tzinfo is not None:
    received_utc = received_time.astimezone(timezone.utc)
else:
    received_utc = received_time.replace(tzinfo=DHAKA_TZ).astimezone(timezone.utc)

if received_utc > end_utc:
    skipped_newer += 1
    continue

if received_utc < start_utc:
    skipped_older += 1
    break  # early break on descending sort
```

### 3.3 Sorting and Early-Break Logic

- Outlook items are sorted descending by `ReceivedTime`: `items.Sort("[ReceivedTime]", True)`.
- The loop skips items newer than the end boundary.
- When an item older than the start boundary is encountered, the loop breaks early because all remaining items are guaranteed to be older.
- Counters tracked: `in_range`, `skipped_newer`, `skipped_older`.
- Diagnostic logging emitted every 50 items and at completion.

### 3.4 MailItem Filtering

- Only items with `Class == 43` (MailItem) are processed.
- Items without a `ReceivedTime` are skipped.
- Safety limit: 10,000 items per scan.

---

## 4. Email Cleaning Pipeline (`email_cleaner.py`)

### 4.1 Pipeline Order

1. **Source selection:** Prefer HTML body if plain text is empty or shorter than 10 characters.
2. **Normalize line endings:** Convert CRLF/CR to LF.
3. **HTML to plain text:** Strip tags when HTML markers (`<` and `>`) are present.
4. **Remove forwarded/quoted content:** Five strategies:
   - Separator + header block (`--- Original Message ---`, `--- Forwarded message ---`)
   - Header block (`From:`, `Sent:`, `To:`, `Subject:` sequence)
   - `On <date>, <person> wrote:` pattern
   - Quoted lines starting with `>`
   - HTML `<blockquote>` tags
5. **Remove signatures and disclaimers:**
   - Disclaimer: line containing `DISCLAIMER` keyword
   - Company signatures: `Robi Axiata`, `Customer Experience`, `Market Operation`, `Service Provider`
   - **Line-start signature keywords only:** `Regards`, `Best Regards`, `Thanks`, `Thank you`, `Sincerely`
6. **Collapse whitespace:** Normalize blank lines and trailing whitespace.

### 4.2 Quoted/Reply/Forwarded Removal Details

| Strategy | Trigger | Removes |
|----------|---------|---------|
| Separator + headers | `--- Original Message ---` or `--- Forwarded message ---` followed by `From:`/`Sent:` | Everything after marker |
| Header block | `From:` + `Sent:` within 12 lines | Block and everything after |
| On-wrote | `On <date>, <person> wrote:` | That line and everything after |
| Quoted lines | Lines starting with `>` | All contiguous quoted lines |
| HTML blockquote | `<blockquote>` | Entire blockquote section |

### 4.3 Signature and Disclaimer Removal Details

- **Disclaimer:** First line containing `DISCLAIMER` (case-insensitive) stops processing.
- **Company signatures:** Any line containing `Robi Axiata`, `Customer Experience`, `Market Operation`, or `Service Provider` stops processing.
- **Personal signatures:** Line must **start with** (after optional whitespace) one of:
  - `Regards`
  - `Best Regards`
  - `Thanks`
  - `Thank you`
  - `Sincerely`

**Important fix:** The signature regex was changed from matching anywhere in a line to matching only at the **start of a line**. This prevents false positives like `"in this regards"` or `"with regards to"` from being treated as signatures.

---

## 5. Hard Exclusions (`web_interface.py`)

These exclusions are applied **after** cleaning, before MSISDN extraction.

### 5.1 Roaming / Unbilled Usage / Declined Cards

**Trigger condition:** Cleaned body contains all of:
- `roaming`
- `unbilled usage`
- `cards has been declined` or `cards have been declined`

**Result:** Email is excluded; 0 MSISDNs extracted.

### 5.2 Credit Limit Enhancement Report

**Trigger condition:** Cleaned body contains `CREDIT_LIMIT_ENHANCEMENT_REPORT`.

**Result:** Email is excluded; 0 MSISDNs extracted.

---

## 6. MSISDN Extraction (`msisdn_extractor.py`)

### 6.1 State Machine

```
SEARCHING → HEADER_FOUND → READING_NUMBERS → SIGNATURE_FOUND / STOP
```

| State | Purpose | Transitions to |
|-------|---------|----------------|
| `SEARCHING` | Look for MSISDN header or inline label | `HEADER_FOUND` (on header), `READING_NUMBERS` (on inline MSISDN) |
| `HEADER_FOUND` | MSISDN header detected, expecting numbers | `READING_NUMBERS` (on valid MSISDN), stays `HEADER_FOUND` (on blank/non-number lines) |
| `READING_NUMBERS` | Actively reading numbers | Stays `READING_NUMBERS` (any line), `SIGNATURE_FOUND` (on signature), `STOP` (on disclaimer) |

### 6.2 MSISDN Pattern

- Matches `8801` followed by `[3-9]` and 8 digits, or `01` followed by `[3-9]` and 8 digits.
- Formatting characters `*()[]{}<>` are stripped before validation.

### 6.3 Contact/Signature Phone-Number Exclusion

Lines containing these keywords are **never** treated as MSISDN sources:

```
Mobile, Cell, Phone, Contact, Alternative, Alternate, Secondary,
Hotline, Customer Alt Number, Mobile no, Mobile Number, Contact Number,
Group Email, E-mail, Tel, Telephone, Direct, Extension, Ext
```

### 6.4 Embedded MSISDN Protection

An MSISDN is rejected if it appears concatenated with alphanumeric text without separators. Example: `RADIANT PHARMACEUTICALS01811409805` → rejected.

### 6.5 Credit-Limit Context Detection

The parser requires credit-limit context before extracting MSISDNs from bare number blocks. Context keywords include:

```
credit limit, zero credit, remove credit, adjust credit, reduce credit,
customer request, new credit limit, credit limit amount, initial credit limit,
credit limit issue, credit limit zero, zero limit, zero initial credit,
credit limits adjust, credit limit adjust, credit limit reduce,
credit limit withdrawal, credit limit withdraw, remove initial credit limit,
cancel initial credit limit, request to cancel initial credit limit,
request for zero initial credit, requesting you to remove credit limit,
customer request for zero credit limit, request for credit limit zero,
initial limit zero, recredit, credit limit set, credit limit enhancement
```

### 6.6 Typo Normalization

Common typos in context text are corrected before keyword matching:

| Typo | Correction |
|------|-----------|
| `creadit` | `credit` |
| `requst` | `request` |
| `adjsut` | `adjust` |
| `recude` | `reduce` |
| `remoVe` | `remove` |

### 6.7 Subject MSISDN Extraction

If the **email subject** contains a valid MSISDN **and** the subject has credit-limit context, the MSISDN is extracted.

- Subject extraction is **gated** by `_has_credit_limit_context("", subject)`.
- Arbitrary phone numbers in subjects without credit-limit context are **not** extracted.
- Supports `RE:` prefixes and various separators (`-`, `_`, `:`, spaces).

### 6.8 Subject + Body Combination and Deduplication

Processing order:
1. Extract from subject (if subject has credit-limit context).
2. Run state machine on body.
3. Run contextual block extraction on body.
4. Combine subject + body + contextual numbers.
5. Deduplicate within the same email using `dict.fromkeys()`.

If the same MSISDN appears in both subject and body, it appears **once** in the output.

### 6.9 MSISDN Table Extraction

The state machine handles table formats:

```
MSISDN          ← header detected → HEADER_FOUND
New Credit Limit Amount   ← stays HEADER_FOUND
8801841977043   ← valid MSISDN → READING_NUMBERS
0              ← stays READING_NUMBERS
```

The `0` value is not treated as an MSISDN because it does not match the MSISDN pattern.

### 6.10 Contextual Number Block Extraction

When the state machine finds no numbers but the email has credit-limit context, a fallback scan looks for consecutive MSISDN lines before a signature or disclaimer. This handles emails with bare indented MSISDNs or number blocks introduced by labels like `Number :`.

---

## 7. Web Interface (`web_interface.py`)

### 7.1 Form Inputs

- `date_from`: Start date/time (`datetime-local`)
- `date_to`: End date/time (`datetime-local`)
- `output_filename`: Excel filename
- `max_emails`: Maximum emails to process (default: 10,000)

### 7.2 Processing Loop

1. Read emails from Outlook via `read_credit_limit_emails()`.
2. For each email:
   - Clean body via `EmailCleaner.clean()`.
   - Check roaming/unbilled hard exclusion.
   - Check enhancement-report hard exclusion.
   - Extract MSISDNs via `extract_msisdns()`.
3. Deduplicate across all emails.
4. Export to Excel via `ExcelExporter`.
5. Provide download/open links.

### 7.3 Diagnostic Logging

The web interface logs:
- Request receipt
- Email load count and duration
- Per-email processing progress (every 25 emails)
- Cleaning start/completion
- Excel export start/completion

---

## 8. Regression Testing

### 8.1 Test Files

| File | Tests | Coverage |
|------|-------|----------|
| `tests/test_email_cleaner.py` | 26 | Quoted removal, signature removal, disclaimer removal, roaming exclusion, enhancement exclusion, regards false-positive fix |
| `tests/test_msisdn_extractor.py` | 28 | Table extraction, inline extraction, contextual block, subject extraction, deduplication, embedded MSISDN rejection, hard exclusions, regards fix end-to-end, CASE 1/CASE 2 |
| `tests/test_outlook_reader.py` | 5 | UTC-to-Dhaka boundary conversion for date filtering |

**Total: 60 tests, all passing.**

### 8.2 Key Regression Tests Added

| Test | Purpose |
|------|---------|
| `test_regards_in_middle_of_sentence_not_signature` | `"in this regards"` does not trigger signature removal |
| `test_regard_in_middle_of_sentence_not_signature` | `"in this regard"` does not trigger signature removal |
| `test_regards_with_regards_to_not_signature` | `"with regards to"` does not trigger signature removal |
| `test_regards_at_line_start_is_signature` | `"Regards,"` at line start DOES trigger signature removal |
| `test_best_regards_at_line_start_is_signature` | `"Best Regards,"` at line start triggers removal |
| `test_thanks_at_line_start_is_signature` | `"Thanks,"` at line start triggers removal |
| `test_thank_you_at_line_start_is_signature` | `"Thank you,"` at line start triggers removal |
| `test_sincerely_at_line_start_is_signature` | `"Sincerely,"` at line start triggers removal |
| `test_case2_number_block_after_regards_not_signature` | End-to-end: 12 MSISDNs extracted after `"in this regards"` |
| `test_case1_msisdn_table_with_mobile_excluded` | End-to-end: MSISDN table extracted, Mobile excluded |
| `test_subject_credit_limit_with_msisdn` | Subject with credit-limit context extracts MSISDN |
| `test_subject_re_prefix_with_msisdn` | `RE:` prefix does not block subject extraction |
| `test_subject_zero_msisdn_format` | `ZERO_____MSISDN` format works |
| `test_subject_minor_typo_credit_limit` | Typo-tolerant context extraction |
| `test_body_msisdn_table` | Body MSISDN table extracts correctly |
| `test_subject_and_body_same_msisdn_dedup` | Same MSISDN in subject+body → one result |
| `test_subject_and_body_different_msisdns` | Different MSISDNs in subject+body → both extracted |
| `test_subject_phone_without_credit_limit_context_not_extracted` | No context → no extraction |
| `test_subject_msisdn_plus_body_signature_excluded` | Subject MSISDN valid, body Mobile excluded |
| `test_hard_exclusion_roaming_remains_active` | Roaming exclusion enforced upstream |
| `test_hard_exclusion_enhancement_report_remains_active` | Enhancement report exclusion enforced upstream |

---

## 9. Diagnostic History

### 9.1 Missing MSISDN Analysis (07-Aug-2026)

- Generated `docs/EXTRACTION_RULE_ANALYSIS_2026-08-07.md`.
- Generated `docs/DIAGNOSTIC_2026-08-07_MISSING_MSISDNS.md`.
- Generated `docs/DIAGNOSTIC_MISSING_MSISDN_CASES.md`.
- Key finding: 39 of 47 "missing" MSISDNs were not present in `test_emails.json` at all — a data coverage issue, not an extraction bug.
- 8 MSISDNs were found in emails and correctly extracted.

### 9.2 `test_emails.json` Limitation

- `test_emails.json` was saved from a partial Outlook scan.
- It does not contain all emails for a given Bangladesh date.
- It is **not** a reliable ground-truth dataset for recall measurement.
- Any future analysis must regenerate this file from the full Outlook folder with correct Dhaka-local date filtering.

### 9.3 Outlook Date-Filtering Issues

- Original code used `received_time.astimezone()` (machine-local conversion) and compared naive datetimes.
- This caused unreliable results when the machine timezone did not match the intended Bangladesh-local interpretation.
- The `skipped_older` counter was never incremented, misleading diagnostics.
- Fixed by converting everything to timezone-aware UTC and comparing UTC-to-UTC.

---

## 10. Current System Limitations / Lessons Learned

1. **`test_emails.json` is incomplete.** Do not use it as a definitive ground-truth dataset. Always verify against live Outlook data.
2. **Date filtering must use explicit timezones.** Never rely on `astimezone()` without an explicit target zone. Always compare UTC-to-UTC.
3. **Signature detection must be line-start anchored.** Word-boundary matching inside sentences causes false positives (e.g., `"in this regards"`).
4. **Early-break logic depends on sort order.** If `Items.Sort("[ReceivedTime]")` does not guarantee strict chronological ordering, the early-break optimization must be removed or validated.
5. **Hard exclusions are applied upstream** (in `web_interface.py`), not inside the extractor. The extractor itself will still find MSISDNs in excluded emails; the web layer prevents them from reaching the output.

---

## 11. Recommended Future Architecture

When adding new report types (e.g., Data Top-Up, Roaming Report, Complaint Tracker), use this structure:

```
┌─────────────────────────────────────────────┐
│              Outlook Reader                  │
│  (unchanged: folder discovery + date filter) │
└──────────────────┬──────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────┐
│         Common Email Normalizer              │
│  (quoted removal, signature removal,         │
│   disclaimer removal, HTML-to-text)          │
└──────────────────┬──────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────┐
│          Report Type Detection               │
│  (classify email into: Credit Limit,         │
│   Data Top-Up, Roaming, Complaint, etc.)     │
└──────────────────┬──────────────────────────┘
                   │
          ┌────────┴────────┐
          ▼                 ▼
┌─────────────────┐  ┌─────────────────┐
│ Credit Limit    │  │ Data Top-Up     │
│ Rule Engine     │  │ Rule Engine     │
│ (current)       │  │ (future)        │
└────────┬────────┘  └────────┬────────┘
         │                    │
         ▼                    ▼
┌─────────────────┐  ┌─────────────────┐
│ Credit Limit    │  │ Data Top-Up     │
│ Extractor       │  │ Extractor       │
│ (current)       │  │ (future)        │
└────────┬────────┘  └────────┬────────┘
         │                    │
         └────────┬────────────┘
                  ▼
         ┌─────────────────┐
         │ Validation /    │
         │ Deduplication   │
         └────────┬────────┘
                  ▼
         ┌─────────────────┐
         │ Report Generator│
         │ (Excel/CSV/etc.) │
         └─────────────────┘
```

### Key Design Principles for Future Modules

1. **OutlookReader is report-type agnostic.** It only handles COM connection, folder discovery, and date filtering.
2. **Common Email Normalizer** handles all shared cleaning logic (quoted content, signatures, disclaimers, HTML conversion).
3. **Report Type Detection** classifies each email before rule-specific processing. This can be based on subject keywords, body markers, or folder structure.
4. **Each report type has its own Rule Engine** for hard exclusions and context detection.
5. **Each report type has its own Extractor** for domain-specific data (MSISDN, data volume, roaming zones, complaint IDs, etc.).
6. **Validation/Deduplication** is shared across all report types.
7. **Report Generator** is output-format agnostic (Excel, CSV, JSON, database).

---

## 12. Future Report Modules

This section is a placeholder for future report types. Each entry should document:
- Report type name
- Folder location (if different from Credit Limit Requests)
- Hard exclusion rules
- Extraction rules
- Context keywords
- Output format

### 12.1 Data Top-Up Report (Planned)

- **Purpose:** Track data top-up requests and amounts.
- **Folder:** `Data Top-Up Requests` (or subfolder of Credit Limit Requests).
- **Hard exclusions:** TBD.
- **Extraction:** Phone numbers, data amounts, customer IDs.

### 12.2 Roaming Activation Report (Planned)

- **Purpose:** Track roaming activation/deactivation requests.
- **Folder:** `Roaming Requests`.
- **Hard exclusions:** TBD.
- **Extraction:** MSISDNs, roaming zones, activation dates.

### 12.3 Complaint Tracker (Planned)

- **Purpose:** Track customer complaints and resolution status.
- **Folder:** `Customer Complaints`.
- **Hard exclusions:** TBD.
- **Extraction:** Complaint IDs, customer MSISDNs, complaint categories, dates.

### 12.4 Payment Processing Report (Planned)

- **Purpose:** Track payment confirmations and failed payments.
- **Folder:** `Payment Confirmations`.
- **Hard exclusions:** TBD.
- **Extraction:** Transaction IDs, MSISDNs, amounts, payment methods.

---

## 13. File Inventory

| File | Purpose | Modified in this project? |
|------|---------|---------------------------|
| `src/outlook_reader.py` | Outlook COM + date filtering | Yes — UTC conversion, diagnostic logging |
| `src/email_cleaner.py` | Email normalization | Yes — signature line-start fix |
| `src/msisdn_extractor.py` | MSISDN extraction | Yes — subject gating, dedup, typo normalization |
| `src/excel_exporter.py` | Excel generation | No |
| `src/models.py` | Data models | No |
| `src/constants.py` | Shared constants | No |
| `src/utils.py` | Utility functions | No |
| `src/exceptions.py` | Custom exceptions | No |
| `web_interface.py` | Flask UI | No |
| `tests/test_email_cleaner.py` | Cleaner regression tests | Yes — 10 new tests |
| `tests/test_msisdn_extractor.py` | Extractor regression tests | Yes — 11 new tests |
| `tests/test_outlook_reader.py` | Date-filter tests | Yes — new file, 5 tests |
| `docs/EXTRACTION_RULE_ANALYSIS_2026-08-07.md` | Analysis report | Yes — new file |
| `docs/DIAGNOSTIC_2026-08-07_MISSING_MSISDNS.md` | Diagnostic report | Yes — new file |
| `docs/DIAGNOSTIC_MISSING_MSISDN_CASES.md` | Case diagnostic report | Yes — new file |
| `docs/CREDIT_LIMIT_SYSTEM.md` | This document | Yes — new file |

---

## 14. Test Coverage Summary

| Category | Tests | Status |
|----------|-------|--------|
| Email cleaner | 26 | All passing |
| MSISDN extractor | 28 | All passing |
| Outlook reader | 5 | All passing |
| **Total** | **60** | **60/60 passing** |

---

*Last updated: 2026-08-09*
