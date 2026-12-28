# Extraction Rule Analysis — 7-Aug-2026 Dataset

## 1. Dataset Summary

| Metric | Value |
|--------|-------|
| Total emails analyzed | 320 |
| Date range | 2026-08-07 |
| Total MSISDNs extracted | 693 |
| Unique MSISDNs extracted | 537 |
| Emails with extraction | 243 (75.9%) |
| Emails without extraction | 77 (24.1%) |

## 2. Business Email Categories

### Category A — Zero Credit Limit Request (137 emails, 216 extractions)

**Pattern:** Customer requests to set credit limit to zero.

**Subject patterns:**
- `Zero credit limit`
- `Remove credit limit`
- `Zero limit`
- `Customer Request for Zero Credit Limit`
- `Please do zero credit limit`
- `Request for credit limit ZERO`
- `ZERO LIMIT`
- `Cx request for ZERO credit limit`
- `Customer wants to Zero credit limit`

**Body patterns:**
- Explicit `MSISDN: 8801...` or `MSISDN – 8801...`
- Number list without label
- Table format: `MSISDN / New Credit Limit Amount`

**Verdict:** These are the PRIMARY valid emails. All MSISDNs in these emails should be extracted.

---

### Category B — Credit Limit Adjustment (49 emails, 73 extractions)

**Pattern:** Customer requests to change/reduce/adjust credit limit (not necessarily to zero).

**Subject patterns:**
- `Credit Limit adjust to 0(zero)`
- `Credit Limit Issue`
- `Credit Limit reduce Request`
- `Change/ Reduce Credit Limit`
- `Request to Cancel Initial Credit Limit`
- `Credit limit adjust zeroo`
- `Initial Credit Limit Remove`
- `Credit Limit Adjust 200 to 0`
- `Credit Limit withdraw`
- `Credit limit update request`

**Body patterns:**
- Similar to Category A but may include previous limit / new limit values
- May contain tables with multiple MSISDNs

**Verdict:** These are VALID emails. MSISDNs should be extracted.

---

### Category C — Credit Limit Enhancement / Reporting (1 email, 1 extraction)

**Pattern:** Automated report about credit limit enhancements.

**Example:**
```
Subject: Credit limit enhancement Corporate Individual A/C dated_07-August-2026
Body: We have found some Corporate Individual connection from 
      CREDIT_LIMIT_ENHANCEMENT_REPORT 07-August-2026. 
      Which number new CL was more than BDT: 5000.
```

**Table columns:** MSISDN, ACCT_CODE, ACCT_NAME, CUSTOMER_TYPE, CREDIT_POLICY, PREVIOUS_LIMIT, NEW_LIMIT, etc.

**Current extraction:** `8801811409805`

**Analysis:** This is a REPORT about existing enhancements, not a new credit limit request. The "MSISDN" column contains mixed identifiers - some are valid MSISDNs, some are account codes (10-digit numbers), and some are concatenated text (e.g., `RADIANT PHARMACEUTICALS01811409805`).

**Verdict:** This is a BORDERLINE case. The numbers in this report are NOT customer requests to change credit limits. They are system-generated enhancement records.

**Recommendation:** Consider excluding emails with `CREDIT_LIMIT_ENHANCEMENT_REPORT` in the subject/body, OR require explicit request language before extracting.

---

### Category D — Roaming / Unbilled Usage (3 emails, 65 extractions)

**Pattern:** Request for list of roaming customers with unbilled usage and declined cards.

**Example:**
```
Subject: Credit Cards declined for corporate roaming users with unbilled usage
Body: Please have the list of corporate roaming customers with 
      unbilled usage (50% and above to Total Limit) whose cards 
      have been declined.
```

**Current extraction:** 6 MSISDNs (email 49), 7 MSISDNs (email 50), 52 MSISDNs (email 51)

**Verdict:** HARD EXCLUSION. These are NOT credit limit requests. They are roaming/collection requests for a different business process.

**Status:** Already implemented as hard exclusion in `web_interface.py`.

---

### Category E — Signature / Contact Numbers (multiple emails)

**Pattern:** Phone numbers in sender signatures or contact blocks.

**Examples:**
```
Mobile: +8801859949108
Mobile no: 8801844170355
Phone: 01812345678
Pull Phone No: 8801844170355
Personal No: 8801642347909
M: +8801877-205456
```

**Current extraction:** Very few signature numbers are being extracted (mostly in roaming emails which are already excluded).

**Verdict:** Already handled by hard exclusion rules in `msisdn_extractor.py` and contact-line removal in `email_cleaner.py`.

---

### Category F — Quoted / Replied / Forwarded Content (multiple emails)

**Pattern:** Reply emails where the MSISDN is in the quoted original email, not in the current message.

**Example (Email 21):**
```
Current message (Milton):
  "As per below mail, Local Initial Credit limit set Zero 
   for requested number accordingly. Please check."
  
Quoted original (Samim Mia):
  From: Samim/MO/Samim Mia
  Sent: Friday, August 7, 2026 12:28 PM
  Subject: Remove credit limit
  
  Please remove credit limit as per customer request.
  
  8801895640671
  8801895625614
```

**Current extraction:** 0 (correct - MSISDNs are in quoted content)

**Verdict:** CORRECT behavior. The MSISDNs are in the original email (email 61: "Remove credit limit") which IS being processed separately.

---

### Category G — Subject-Only MSISDN (10 emails)

**Pattern:** Emails where the body is encrypted/protected and only contains a link.

**Example:**
```
Subject: Zero credit limit instead of 200 TK MSISDN : 8801805736929
Body: Md. Zahid has sent you a protected message.
      <https://outlook.office365.com/Encryption/lock.png>
      Read the message
```

**Current extraction:** MSISDN from subject only

**Verdict:** CORRECT. The body is inaccessible (encrypted), so subject extraction is the only way to get the MSISDN.

---

### Category H — Non-Credit-Limit Emails (3 emails)

**Pattern:** Emails that are not credit limit requests.

**Examples:**
- `[Approved] Credit Note Waiver v3.2 #138645 Notification` — financial approval, not credit limit
- `Recredit  limit issue` — this IS a credit limit request (recredit = reduce credit)
- `credit  limit issue` — this IS a credit limit request

**Current extraction:** 0 for non-credit-limit emails

**Verdict:** CORRECT.

---

## 3. False Positives

### FP-1: Roaming/Unbilled Emails (3 emails, 65 MSISDNs)

| Email | Subject | Extracted MSISDNs | Decision |
|-------|---------|-------------------|----------|
| 49 | Credit Cards declined for corporate roaming users... | 6 | **EXCLUDE** |
| 50 | Credit Cards declined for corporate roaming users... | 7 | **EXCLUDE** |
| 51 | Credit card declined for roaming customers... | 52 | **EXCLUDE** |

**Reason:** These are roaming/unbilled-usage requests, NOT credit limit requests. The MSISDNs are customer numbers from a different business process.

**Status:** Already excluded by hard exclusion rule in `web_interface.py`.

---

### FP-2: Credit Limit Enhancement Report (1 email, 1 MSISDN)

| Email | Subject | Extracted MSISDN | Decision |
|-------|---------|-----------------|----------|
| 71 | Credit limit enhancement Corporate Individual A/C | 8801811409805 | **EXCLUDE** |

**Reason:** This is an automated report about existing credit limit enhancements, not a new request. The number appears in a report table alongside account codes, company names, and other non-MISDN data.

**Rule:** Exclude emails containing `CREDIT_LIMIT_ENHANCEMENT_REPORT`.

---

### FP-3: Embedded MSISDN in Company Name (1 occurrence)

| Email | Context | Extracted MSISDN | Decision |
|-------|---------|-----------------|----------|
| 71 | `RADIANT PHARMACEUTICALS01811409805` | 8801811409805 | **EXCLUDE** |

**Reason:** The MSISDN `01811409805` is embedded inside the company name string without any separator. This is a data formatting error in the source report, not a legitimate MSISDN entry.

**Rule:** Do not extract MSISDNs that are embedded within alphanumeric strings without separators.

---

## 4. False Negatives

### FN-1: Bare Indented MSISDNs Without Labels (1 email, 2 MSISDNs)

| Email | Subject | Body Pattern | Missed MSISDNs | Decision |
|-------|---------|--------------|----------------|----------|
| 3 | Credit Limit Issue | ` 8801895620544` (indented, no label) | 8801895620544, 8801895620530 | **EXTRACT** |

**Reason:** The email contains valid MSISDNs for a credit limit request, but they appear as bare indented numbers without any label like "MSISDN:". The state machine only extracts bare numbers in `HEADER_FOUND` or `READING_NUMBERS` states, not in `SEARCHING` state.

**Rule:** Add a contextual number block extraction for emails with credit-limit context that contain bare MSISDN lists.

---

## 5. Ambiguous Cases

### AMB-1: "Recredit  limit issue" (Emails 306, 307)

**Subject:** `Recredit  limit issue   8801895618514`

**Body:**
```
One of our valued postpaid user MSISD

8801895618514
8801895618519
...
```

**Analysis:** The label "MSISD" appears to be a truncated "MSISDN". The numbers are clearly customer MSISDNs for a credit limit reduction request.

**Decision:** **KEEP** — These are valid credit limit requests.

---

### AMB-2: "credit  limit issue" (Emails 125, 232, 241, 307)

**Subject:** `credit  limit issue   8801895618518, 8801895618511, ...`

**Body:** Similar to AMB-1, contains MSISDNs with truncated "MSISD" label.

**Decision:** **KEEP** — Valid credit limit requests.

---

## 6. Rule Decision Matrix

| Pattern | Extract? | Priority | Reason |
|---------|----------|----------|--------|
| `MSISDN: 8801...` in current request | **YES** | Highest | Explicit MSISDN label |
| `MSISDN – 8801...` | **YES** | Highest | Explicit MSISDN label |
| `MSISD` (truncated) + number | **YES** | Highest | Explicit MSISDN label (truncated) |
| MSISDN table (header + numbers) | **YES** | High | Customer number table |
| Number list under credit-limit request | **YES** | High | Customer numbers |
| Subject-only MSISDN (encrypted body) | **YES** | Medium | Only accessible source |
| `Mobile: 8801...` | **NO** | Highest | Contact/signature number |
| `Mobile no: 8801...` | **NO** | Highest | Contact/signature number |
| `Phone: 8801...` | **NO** | Highest | Contact/signature number |
| `Contact: 8801...` | **NO** | Highest | Contact/signature number |
| Signature block phone numbers | **NO** | Highest | Sender contact |
| Group Email | **NO** | Highest | Contact information |
| Quoted old email MSISDN | **NO** | Highest | Historical content |
| Roaming + unbilled usage + declined cards | **NO** | Highest | Different business process |
| Credit-limit enhancement report | **NO** | High | Not a request |
| MSISDN embedded in company name | **NO** | High | Data formatting error |
| Random number in body | **NO** | Highest | No MSISDN context |

---

## 7. Extraction Priority Model

```
1. HARD EXCLUSIONS (highest priority, override everything)
   ├── Roaming + unbilled usage + declined cards
   ├── Credit-limit enhancement report
   ├── Signature/contact numbers
   └── Quoted/replied/forwarded content

2. BUSINESS CONTEXT VALIDATION
   ├── Email must express credit-limit intent
   └── Or be subject-only (encrypted body)

3. EXPLICIT MSISDN LABEL (highest confidence)
   ├── MSISDN: 8801...
   ├── MSISDN – 8801...
   └── MSISD (truncated) + number

4. MSISDN TABLE (high confidence)
   └── Header row + data rows

5. VALID CUSTOMER NUMBER LIST (medium-high confidence)
   └── Bare numbers in credit-limit context

6. SUBJECT-ONLY FALLBACK (medium confidence)
   └── Only when body is inaccessible
```

---

## 8. Recommended Parser Changes

### Change 1: Credit-Limit Enhancement Report Exclusion

Add hard exclusion for emails containing `CREDIT_LIMIT_ENHANCEMENT_REPORT`.

**Location:** `web_interface.py` email processing loop, after quoted-content removal.

**Rule:** If cleaned body contains `CREDIT_LIMIT_ENHANCEMENT_REPORT` (case-insensitive), skip email entirely.

---

### Change 2: Contextual Number Block Extraction (False Negative Fix)

Currently, bare MSISDNs without labels are only extracted if the state machine is already in `HEADER_FOUND` or `READING_NUMBERS` state. Add a fallback that scans for bare MSISDNs when:

1. The email has credit-limit context (subject or body contains credit-limit keywords)
2. The state machine found no numbers
3. The email contains a block of consecutive MSISDN-like numbers

**Location:** `src/msisdn_extractor.py` — `StateMachineParser.parse()` method, after state machine execution.

**Rule:** If `body_and_context` is empty and email has credit-limit context, scan for consecutive MSISDN-pattern lines and extract them.

---

### Change 3: Embedded MSISDN Filter

Add check to reject MSISDNs that are embedded within alphanumeric strings without separators.

**Example:** `RADIANT PHARMACEUTICALS01811409805` → reject `01811409805`

**Rule:** A valid MSISDN must be:
- On its own line, OR
- Preceded by a contact label (which will be excluded), OR
- In a table cell separated by whitespace/delimiters

**Location:** `src/msisdn_extractor.py` — add validation after extraction.

---

## 9. Test Cases Derived from Real Emails

### Valid Cases (KEEP)

| Test | Email # | Pattern | Expected |
|------|---------|---------|----------|
| Explicit MSISDN label | 5, 16, 69 | `MSISDN: 8801...` | Extract |
| Truncated MSISD label | 306, 307 | `MSISD` + numbers | Extract |
| Number block without label | 61, 258 | Bare numbers in request | Extract |
| Table format | 75, 248 | `MSISDN / New Credit Limit Amount` | Extract |
| Subject-only (encrypted) | 5, 12, 16 | MSISDN in subject, encrypted body | Extract from subject |
| Local format | 110, 186 | `01XXXXXXXXX` | Extract and normalize |
| Multiple numbers | 134, 136 | Comma-separated numbers | Extract all |

### Invalid Cases (EXCLUDE)

| Test | Email # | Pattern | Expected |
|------|---------|---------|----------|
| Roaming/unbilled | 49, 50, 51 | `roaming` + `unbilled usage` + `cards declined` | Exclude all |
| Enhancement report | 71 | `CREDIT_LIMIT_ENHANCEMENT_REPORT` | Exclude all |
| Mobile contact | Multiple | `Mobile: 8801...` | Exclude |
| Phone contact | Multiple | `Phone: 0181...` | Exclude |
| Quoted old email | 21, 23, 34 | `From:` / `Sent:` / quoted content | Exclude quoted MSISDNs |
| Embedded in text | 71 | `RADIANT PHARMACEUTICALS01811409805` | Exclude |

---

## 10. Summary Statistics

| Category | Emails | MSISDNs Extracted | Action |
|----------|--------|-------------------|--------|
| Zero Credit Limit | 137 | 216 | KEEP |
| Credit Limit Adjustment | 49 | 73 | KEEP |
| Roaming/Unbilled | 3 | 65 | EXCLUDE (hard exclusion) |
| Enhancement Report | 1 | 1 | EXCLUDE (new rule) |
| Reply with quoted MSISDN | 6+ | 0 | CORRECT (no extraction) |
| Subject-only (encrypted) | 10 | 10 | KEEP (subject fallback) |
| False negative (bare numbers) | 1 | 2 | FIX NEEDED |
| Other | ~113 | ~328 | KEEP (various valid patterns) |

---

## 11. Confidence Levels

| Rule | Confidence | Evidence |
|------|-----------|----------|
| Explicit `MSISDN:` label | **Very High** | 100% of labeled numbers are valid |
| Number block in zero-limit request | **High** | 95%+ are valid customer requests |
| Subject-only fallback | **Medium** | Valid when body is encrypted |
| Roaming exclusion | **Very High** | 100% of roaming emails are non-credit-limit |
| Enhancement report exclusion | **High** | 1 clear example, generalizable pattern |
| Bare number extraction | **Medium** | Works for credit-limit context, may need refinement |

---

## 12. Next Steps

1. **Implement Change 1:** Add credit-limit enhancement report exclusion
2. **Implement Change 2:** Add contextual number block fallback for bare MSISDNs
3. **Implement Change 3:** Add embedded MSISDN filter
4. **Add regression tests** for all new rules
5. **Run full test suite** to ensure no regressions
6. **Re-run analysis** on 7-Aug-2026 data to verify improvements

---

*Report generated: 2026-08-08*
*Dataset: 320 emails from 7-Aug-2026*
*Total MSISDNs analyzed: 693*
