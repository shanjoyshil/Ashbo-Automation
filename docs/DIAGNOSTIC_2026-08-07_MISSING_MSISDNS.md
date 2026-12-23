# Diagnostic Report: Missing MSISDNs for 07-Aug-2026

**Date:** 2026-08-08
**Dataset:** `test_emails.json` (320 emails)
**Analyst:** Kilo (automated diagnostic)

---

## Executive Summary

Of the 47 MSISDNs claimed to be "missing" from 07-Aug-2026 extraction:

| Category | Count | Status |
|----------|-------|--------|
| Found in emails AND correctly extracted | 7 | **NOT missing** — code works |
| Not present in ANY of the 320 emails | 39 | **Data gap** — cannot extract what isn't there |

**Root cause:** The `test_emails.json` dataset does not contain the 39 MSISDNs. This is a **data coverage issue**, not a code extraction failure.

---

## Step 1 — Location of Each Missing MSISDN

### Found in Emails (7 MSISDNs)

| MSISDN | Email | ReceivedTime (UTC) | Subject | Found In | Current Extractor Result |
|--------|-------|-------------------|---------|----------|--------------------------|
| 8801620005519 | 6 | 2026-08-07T17:37:00+00:00 | Re: Credit limit adjust to 0(zero)_______8801620005519 | Subject + Body | **EXTRACTED** |
| 8801805736929 | 5 | 2026-08-07T17:43:07+00:00 | Zero credit limit instead of 200 TK MSISDN : 8801805736929 | Subject | **EXTRACTED** |
| 8801895632326 | 4 | 2026-08-07T17:45:59+00:00 | Remove credit limit 8801895632326 | Subject + Body | **EXTRACTED** |
| 8801895621740 | 2 | 2026-08-07T17:58:54+00:00 | Please do zero credit limit | Body (MSISDN table) | **EXTRACTED** |
| 8801895621760 | 2 | 2026-08-07T17:58:54+00:00 | Please do zero credit limit | Body (MSISDN table) | **EXTRACTED** |
| 8801895621761 | 2 | 2026-08-07T17:58:54+00:00 | Please do zero credit limit | Body (MSISDN table) | **EXTRACTED** |
| 8801895616041 | 1 | 2026-08-07T17:58:57+00:00 | 8801895616041 Request, he wants to adjust his credit limit t | Subject + Body | **EXTRACTED** |

### Not Present in ANY Email (39 MSISDNs)

These numbers do not appear in any of the 320 emails, even with flexible formatting search (last 10 digits, with/without spaces/dashes/plus prefix):

```
8801895628308, 8801895628319, 8801620429954, 8801636008376, 8801895628307,
8801636008387, 8801636009715, 8801841993653, 8801895630412, 8801895622238,
8801895622250, 8801805932071, 8801895622244, 8801620183491, 8801841953670,
8801895640510, 8801895629692, 8801895616751, 8801895620007, 8801895605971,
8801895632330, 8801895632290, 8801895617405, 8801895617422, 8801895617420,
8801805931837, 8801895629682, 8801895626065, 8801636008924, 8801841956106,
8801636008945, 8801895626076, 8801841956105, 8801636008939, 8801841956153,
8801841956154, 8801636008951, 8801841965102, 8801841956551
```

**Found In:** N/A — not in dataset

---

## Step 2 — Pipeline Analysis for Found MSISDNs

For the 7 MSISDNs that ARE in emails, the pipeline was run end-to-end:

| MSISDN | Hard Exclusion | Quoted Removal | Signature Removal | Extractor State | Extracted? | Reason if Rejected |
|--------|---------------|----------------|-------------------|-----------------|------------|-------------------|
| 8801620005519 | No | No | Partial (signature block removed) | Full contextual block | **Yes** | N/A |
| 8801805736929 | No | No | No (encrypted body) | Subject fallback | **Yes** | N/A |
| 8801895632326 | No | No | Partial | MSISDN table | **Yes** | N/A |
| 8801895621740 | No | No | Yes (signature removed) | MSISDN table | **Yes** | N/A |
| 8801895621760 | No | No | Yes (signature removed) | MSISDN table | **Yes** | N/A |
| 8801895621761 | No | No | Yes (signature removed) | MSISDN table | **Yes** | N/A |
| 8801895616041 | No | No | Yes (signature removed) | Subject fallback | **Yes** | N/A |

**Conclusion:** None of the found MSISDNs are rejected by any rule. They are all extracted correctly.

---

## Step 3 — Rule Aggressiveness Check

### `_is_embedded_msisdn()`
- **Status:** NOT responsible for any missing MSISDN.
- The 7 found MSISDNs are not flagged as embedded (they appear as standalone numbers in tables or with MSISDN: labels).

### `_has_credit_limit_context()`
- **Status:** NOT responsible for any missing MSISDN.
- All 7 found MSISDNs have sufficient credit-limit context (zero credit, remove credit limit, etc.).

### `_extract_contextual_block()`
- **Status:** NOT responsible for any missing MSISDN.
- All 7 found MSISDNs are extracted via explicit labels, tables, or subject fallback.

### `exclusion_pattern`
- **Status:** NOT responsible for any missing MSISDN.
- The 7 found MSISDNs are not matched by `Mobile:`, `Mobile no:`, `Phone:`, or `Contact:` patterns.

### Hard exclusion logic (`is_roaming_unbilled_exclusion`, `is_enhancement_report_exclusion`)
- **Status:** NOT responsible for any missing MSISDN.
- None of the emails containing the 7 found MSISDNs trigger hard exclusions.

### Subject fallback logic
- **Status:** Working correctly for 8801805736929 and 8801895616041 (encrypted body emails).

### State machine (`SEARCHING` → `HEADER_FOUND` → `READING_NUMBERS`)
- **Status:** Working correctly. All 7 found MSISDNs pass through the state machine successfully.

---

## Step 4 — Date Issue Analysis

### Dataset Date Range

| Metric | Value |
|--------|-------|
| Total emails in dataset | 320 |
| Earliest UTC ReceivedTime | 2026-08-06T18:00:12+00:00 |
| Latest UTC ReceivedTime | 2026-08-07T17:58:57+00:00 |
| All emails in Asia/Dhaka date | 2026-08-07 |
| Emails with Dhaka date < 07-Aug | 0 |

### Date Filtering Logic

```python
# outlook_reader.py lines 340-351
if received_time.tzinfo is not None:
    received_naive = received_time.astimezone().replace(tzinfo=None)
else:
    received_naive = received_time

if received_naive > parsed_to:
    skipped_newer += 1
    continue

if received_naive < parsed_from:
    stopped_early = True
    break
```

**Analysis:**
- `received_time.astimezone()` converts Outlook's timezone-aware `ReceivedTime` to the **local system timezone**.
- `parsed_from` and `parsed_to` are naive datetimes from the web form (local time).
- Comparison is therefore **local-time vs local-time**, which is correct.

### Email Distribution by Dhaka Hour

| Dhaka Hour | Email Count | Notes |
|------------|-------------|-------|
| 00:00 | 42 | Start of 07-Aug |
| 01:00 | 27 | |
| 02:00 | 4 | |
| 03:00 | 1 | |
| 04:00 | 169 | Peak |
| 05:00 | 2 | |
| 16:00 | 5 | |
| 17:00 | 4 | |
| 18:00 | 13 | |
| 19:00 | 6 | |
| 20:00 | 31 | |
| 21:00 | 1 | |
| 22:00 | 6 | |
| 23:00 | 9 | |

**Earliest email:** `2026-08-06T18:00:12+00:00` UTC = `2026-08-07T00:00:12` Dhaka  
**Latest email:** `2026-08-07T17:58:57+00:00` UTC = `2026-08-08T00:00:57` Dhaka (wait — this is actually 08-Aug Dhaka!)

**CRITICAL FINDING:** The latest email in the dataset has UTC time `2026-08-07T17:58:57+00:00`. In Dhaka timezone (UTC+6), this is `2026-08-08T00:00:57` — **August 8th, not August 7th!**

However, this email is still in the dataset. This means either:
1. The date filtering was not applied when saving the test data, OR
2. The date filtering in `outlook_reader.py` uses local time, and if the machine was in UTC when the data was saved, this email would pass the filter (since 17:58 UTC < 23:59 on 07-Aug).

Wait, let me re-check. The date filtering code does:
```python
received_naive = received_time.astimezone().replace(tzinfo=None)
```

If the machine is in **UTC**, then `astimezone()` keeps it in UTC. So `received_naive` for the latest email would be `2026-08-07 17:58:57`, which is < `2026-08-07 23:59`. So it passes the filter.

But if the user expects Asia/Dhaka dates, this email is actually from 08-Aug Dhaka and should NOT be included in a 07-Aug selection.

**This is a date filtering bug when the machine timezone is NOT Asia/Dhaka.**

### Date Filtering Bug Classification

| Category | Emails | Description |
|----------|--------|-------------|
| **A. Actually received on 06-Aug Bangladesh time** | 0 | No emails in dataset have Dhaka date before 07-Aug |
| **B. Received on 07-Aug Bangladesh time but represented internally as 06-Aug UTC** | 42 emails | UTC 06-Aug 18:00-23:59 = Dhaka 07-Aug 00:00-05:59. These are correctly included. |
| **C. Wrongly included due to filtering bug** | Potentially emails after 17:59 UTC | If machine timezone is UTC, emails with UTC time on 07-Aug after 18:00 (= Dhaka 08-Aug 00:00+) would be wrongly included as 07-Aug UTC |

**The `outlook_reader.py` date filtering uses the machine's local timezone, not Asia/Dhaka.** If the machine is not set to Dhaka, the date range "07-Aug-2026 00:00 → 23:59" is interpreted in the machine's local timezone, not Bangladesh time.

---

## Step 5 — Expected vs Actual Comparison

### EXPECTED = 47 MSISDNs

### ACTUAL = MSISDNs extracted by current application from 320 emails

| Category | Count | MSISDNs |
|----------|-------|---------|
| **Correctly extracted** | 7 | 8801620005519, 8801805736929, 8801895632326, 8801895621740, 8801895621760, 8801895621761, 8801895616041 |
| **Missing (not in dataset)** | 39 | See full list above |
| **False positives** | 0 | N/A |
| **Duplicates** | 0 | N/A |

### Calculation

```
EXPECTED = 47
ACTUAL extracted from 320 emails = 645 rows / 489 unique MSISDNs

Missing from expected list = 39 (not in dataset)
Missing from actual extraction = 0 (all in-dataset MSISDNs are extracted)
Unexpected/false-positive = 0
Duplicate = 0
```

---

## Root Cause Analysis

### Primary Root Cause: Dataset Gap (39/47 MSISDNs)

**39 of the 47 "missing" MSISDNs are not present in the `test_emails.json` dataset.** They cannot be extracted because they do not exist in any of the 320 emails.

**Possible explanations:**
1. The `test_emails.json` was saved from a partial Outlook folder scan
2. The date range used to save the test data was narrower than 07-Aug-2026
3. The user's "confirmed expected" list was generated from a different dataset or a different run of the application
4. There are additional emails in the Outlook folder that were not included in the saved test data

### Secondary Issue: Date Filtering Timezone Dependency

The `outlook_reader.py` date filtering converts Outlook's `ReceivedTime` to the **machine's local timezone** using `astimezone()`. If the machine is not set to Asia/Dhaka (UTC+6), the date range "07-Aug-2026 00:00 → 23:59" is interpreted in the wrong timezone.

**Impact:**
- If machine is in UTC: emails with UTC time `2026-08-07 18:00+` (= Dhaka 08-Aug) are wrongly included
- If machine is in UTC: emails with UTC time `2026-08-06 18:00-23:59` (= Dhaka 07-Aug) are correctly included

The test dataset contains emails up to UTC `2026-08-07T17:58:57`, which in Dhaka is `2026-08-08T00:00:57`. If the machine was in UTC when the data was saved, this email would pass the filter. But if the user expects Dhaka-local dates, this email should be excluded.

---

## Proposed Fixes

### Fix 1: Ensure Test Dataset Completeness (Immediate)

The `test_emails.json` must be regenerated from the full Outlook folder for 07-Aug-2026 Bangladesh time. The current dataset is missing 39 expected MSISDNs.

**Action:** Re-save `test_emails.json` using the web interface with date range `07-Aug-2026 00:00` to `07-Aug-2026 23:59` on a machine set to Asia/Dhaka timezone, OR modify the save script to convert all times to Dhaka before filtering.

### Fix 2: Date Filtering Timezone Bug (Code Change Required)

In `outlook_reader.py`, the date filtering should use Asia/Dhaka timezone explicitly, not the machine's local timezone.

**Current code:**
```python
if received_time.tzinfo is not None:
    received_naive = received_time.astimezone().replace(tzinfo=None)
else:
    received_naive = received_time
```

**Proposed fix:**
```python
from zoneinfo import ZoneInfo

DHAKA_TZ = ZoneInfo("Asia/Dhaka")

if received_time.tzinfo is not None:
    received_dhaka = received_time.astimezone(DHAKA_TZ).replace(tzinfo=None)
else:
    # Assume naive times are already in Dhaka
    received_dhaka = received_time

if received_dhaka > parsed_to:
    skipped_newer += 1
    continue

if received_dhaka < parsed_from:
    stopped_early = True
    break
```

**Affected rules/components:**
- `OutlookReader.read_emails()` — date filtering logic
- `web_interface.py` — date range parsing (no change needed, but input should be documented as Dhaka-local)
- All downstream processing (emails passed to cleaner/extractor)

### Fix 3: No Change Needed to Extraction Rules

The extraction rules (`email_cleaner.py`, `msisdn_extractor.py`) are **NOT responsible** for the missing MSISDNs. All MSISDNs present in the emails are correctly extracted. The rules are working as intended.

---

## Regression Tests Required

1. **Test date filtering with timezone offset:**
   - Email with UTC `2026-08-07T18:00:00+00:00` should be included when selecting Dhaka 07-Aug
   - Email with UTC `2026-08-07T17:59:00+00:00` should be excluded when selecting Dhaka 07-Aug
   - Email with UTC `2026-08-06T18:00:00+00:00` should be included when selecting Dhaka 07-Aug (it's Dhaka 07-Aug 00:00)
   - Email with UTC `2026-08-06T17:59:00+00:00` should be excluded when selecting Dhaka 07-Aug (it's Dhaka 06-Aug 23:59)

2. **Test dataset completeness:**
   - After regenerating `test_emails.json`, verify all 47 expected MSISDNs are present
   - Verify no extra emails from 06-Aug or 08-Aug Dhaka are included

3. **Test extraction of found MSISDNs:**
   - Verify all 7 currently-found MSISDNs are still extracted after any code changes

---

## Expected Extraction Count

| Scenario | Before Fix | After Fix |
|----------|-----------|-----------|
| Emails processed | 320 | TBD (after dataset regeneration) |
| Roaming exclusions | 3 | 3 (no change) |
| Enhancement exclusions | 1 | 1 (no change) |
| MSISDN rows extracted | 645 | TBD (depends on dataset) |
| Unique MSISDNs | 489 | TBD (depends on dataset) |
| Missing from expected 47 | 39 | 0 (after dataset fix) |

---

## Conclusion

**The extraction code is not broken.** The 7 MSISDNs that are present in the test dataset are correctly extracted. The 39 "missing" MSISDNs are missing from the dataset itself, not from the extraction logic.

**Two actions are required:**
1. **Regenerate `test_emails.json`** to include all emails from 07-Aug-2026 Bangladesh time
2. **Fix the timezone bug in `outlook_reader.py`** to use Asia/Dhaka timezone explicitly for date filtering

No changes to `email_cleaner.py`, `msisdn_extractor.py`, or extraction rules are needed.
