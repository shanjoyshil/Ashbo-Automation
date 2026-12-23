# Credit Limit Email Processing System
## Technical Design Document

**Version:** 1.0
**Status:** Design Review
**Platform:** Windows (Offline)
**Dependencies:** `pywin32`, `pandas`, `openpyxl`, `streamlit`

---

## 1. Overall Architecture

The system follows a **Pipeline Architecture** with four distinct stages:

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐     ┌──────────────┐
│  Outlook Reader │────▶│ Number Extractor │────▶│  Excel Handler  │────▶│  Background  │
│  (Ingestion)    │     │  (Transformation)│     │  (Persistence)  │     │  Service     │
└─────────────────┘     └──────────────────┘     └─────────────────┘     └──────────────┘
```

**Key Principles:**
- **Rule-based parsing only** (no ML/AI)
- **Offline-first** (no network dependency)
- **Template-driven extraction** with fallback heuristics
- **Idempotent processing** (dedup at multiple layers)
- **Fault-tolerant** (partial failures do not block pipeline)

---

## 2. Module Breakdown

### 2.1 `outlook_reader.py` — Outlook Integration Layer
**Responsibility:** Connect to Outlook COM, discover `Credit Limit Requests` folder, retrieve and filter emails.

**Current State:**
- Uses `win32com.client` (Outlook.Application COM)
- Multi-store support (checks all stores for folder)
- Filters by sender, class (MailItem=43), and date range
- Returns list of dicts with `entry_id`, `subject`, `sender_email`, `received_time`, `body`

**Design Considerations:**
- COM is inherently slow for bulk operations
- `ReceivedTime` comparison requires timezone normalization
- EntryID-based cache prevents re-processing same emails

### 2.2 `number_extractor.py` — Rule-Based Parser
**Responsibility:** Extract valid MSISDN numbers from cleaned email text using deterministic rules.

**Current State:**
- Regex pattern: `r'(?:8801|01)[3-9][0-9]{8}'`
- Context filtering: signature detection, alternative number detection, name-following detection
- Request keyword validation
- Normalization to `8801XXXXXXXXX` format
- Forwarded/quoted content removal

### 2.3 `excel_handler.py` — Excel Persistence Layer
**Responsibility:** Write deduplicated results to Excel with file-lock safety.

**Current State:**
- Uses `pandas` + `openpyxl`
- Daily filename mode (`credit_limit_YYYY-MM-DD.xlsx`)
- Append mode with duplicate detection against existing file
- File-lock detection with timestamped fallback filename

### 2.4 `cross_matcher.py` — Reconciliation Utility
**Responsibility:** Set-based comparison between two MSISDN lists.

**Current State:**
- Normalizes both lists to 8801 format
- Returns matched, missing, extra sets with match percentage

### 2.5 `background_service.py` — Orchestration Layer
**Responsibility:** Poll Outlook periodically, process new emails, append to daily Excel.

**Current State:**
- Configurable poll interval
- JSON-based cache for processed EntryIDs
- Daily Excel mode with append

### 2.6 `app.py` — Streamlit Dashboard
**Responsibility:** Web UI for manual and Outlook modes.

**Current State:**
- Manual paste mode
- Outlook date-range mode
- Download Excel button

---

## 3. Proposed Folder Structure

```
credit-limit-processing/
├── src/
│   ├── __init__.py
│   ├── outlook_reader.py          # Outlook COM integration
│   ├── number_extractor.py        # Rule-based MSISDN extraction
│   ├── excel_handler.py           # Excel read/write operations
│   ├── cross_matcher.py           # Set-based reconciliation
│   └── models.py                  # Data classes (Email, MSISDN, ExtractionResult)
├── config/
│   ├── __init__.py
│   ├── templates.yaml             # Template definitions (Format 1, 2, 3, etc.)
│   ├── ignored_senders.yaml       # Sender blocklist
│   └── logging.yaml               # Logging configuration
├── services/
│   ├── __init__.py
│   └── background_service.py      # Continuous monitoring
├── tests/
│   ├── __init__.py
│   ├── test_outlook_reader.py
│   ├── test_number_extractor.py
│   ├── test_excel_handler.py
│   └── fixtures/
│       ├── sample_emails.yaml
│       └── expected_outputs.yaml
├── logs/
│   └── app.log
├── main.py                        # CLI entry point
├── app.py                         # Streamlit dashboard
├── requirements.txt
├── pyproject.toml
└── README.md
```

**Changes from current structure:**
- Move all modules under `src/` for proper packaging
- Extract configuration to YAML files
- Add `models.py` for type-safe data structures
- Add `tests/` directory with fixtures
- Use `pyproject.toml` for modern Python packaging

---

## 4. Parsing Strategy

### 4.1 Phase 1: Pre-processing (Cleaning)
1. Normalize line endings (`\r\n` → `\n`)
2. Remove HTML tags if present (`<html>`, `<body>`, `<br>`, `<table>`)
3. Strip quoted/replied/forwarded sections
4. Collapse multiple spaces/tabs

### 4.2 Phase 2: Template Detection
The system must detect which of the 10–15 templates an email uses.

**Detection Strategy (priority order):**
1. **Header-based:** Look for unique structural markers
   - `"MSISDN      New Credit Limit Amount"` → Format 1/2 (table)
   - `"MSISDN :"` → Format 3 (key-value)
2. **Layout-based:** Count columns/patterns
   - Tab/space-separated columns → table format
   - Single number on line → key-value format
3. **Fallback:** Generic regex on full body if no template matches

### 4.3 Phase 3: Extraction (Template-Specific)
Each template has a dedicated extraction function.

**Format 1/2 (Table):**
```python
def extract_table_format(body: str) -> List[str]:
    # Find lines with MSISDN pattern in column position
    # Filter header row
    # Return all matching MSISDNs
```

**Format 3 (Key-Value):**
```python
def extract_kv_format(body: str) -> List[str]:
    # Look for "MSISDN : <number>" pattern
    # Return first match
```

### 4.4 Phase 4: Context Filtering
Apply rules to eliminate false positives:
- Signature context (after "Thanks", "Regards")
- Alternative number context (keywords: alternative, alt, secondary)
- Name-following context (number preceded by person name)
- Request context validation (email must mention credit limit keywords)

### 4.5 Phase 5: Normalization & Validation
- Convert `01XXXXXXXXX` → `8801XXXXXXXXX`
- Validate length (must be exactly 13 digits)
- Validate prefix (must start with `8801` or `01` followed by `[3-9]`)
- Deduplicate within email and across batch

---

## 5. Template Detection Strategy

### 5.1 Template Registry
Store templates in `config/templates.yaml`:

```yaml
templates:
  - id: "table_columnar"
    name: "Table Columnar"
    priority: 1
    detect:
      - pattern: "MSISDN\\s+New Credit Limit Amount"
    extractor: "extract_table_format"
  
  - id: "kv_single"
    name: "Key-Value Single"
    priority: 2
    detect:
      - pattern: "MSISDN\\s*:\\s*\\d{13}"
    extractor: "extract_kv_format"
```

### 5.2 Detection Algorithm
```python
def detect_template(body: str) -> Optional[str]:
    for template in sorted(templates, key=lambda t: t.priority):
        for pattern in template.detect:
            if re.search(pattern, body, re.IGNORECASE):
                return template.id
    return "generic"  # Fallback
```

### 5.3 Template Addition Workflow
To add a new template:
1. Collect 3–5 sample emails
2. Identify unique structural marker
3. Write extraction function
4. Add entry to `templates.yaml`
5. Add unit test with samples

---

## 6. MSISDN Extraction Strategy

### 6.1 Core Regex
```python
MSISDN_PATTERN = re.compile(r'(?:8801|01)[3-9][0-9]{8}')
```

**Rationale:**
- Bangladesh mobile numbers: `01XXXXXXXXX` (11 digits) or `8801XXXXXXXXX` (13 digits)
- Operator codes: `013-019` (after stripping leading 0/88)
- Excludes landlines (`02X`), shortcodes, and invalid prefixes

### 6.2 Extraction Rules
| Rule | Action |
|------|--------|
| Number in signature block | Skip |
| Number preceded by "Alternative" / "Alt" / "Secondary" | Skip |
| Number preceded by person name on previous line | Skip (unless it's the only number in email) |
| Multiple numbers in table format | Keep all |
| Number in subject line only | Keep if body also contains request context |
| Number in forwarded section | Skip (forwarded content stripped in cleaning) |

### 6.3 Context Window Analysis
For each match, examine a context window:
- **Before:** 200 characters (to detect signature, alternatives, names)
- **After:** 50 characters (to detect "available", "or", etc.)

---

## 7. Validation Rules

### 7.1 MSISDN Validation
```python
def validate_msisdn(number: str) -> bool:
    # Must be 11 or 13 digits
    if not re.match(r'^(\d{11}|\d{13})$', number):
        return False
    
    # Must start with 8801 or 01
    if not number.startswith(('8801', '01')):
        return False
    
    # Operator code validation (after normalization)
    normalized = normalize(number)
    operator_code = normalized[3:5]  # 4th and 5th digits
    if operator_code not in VALID_OPERATOR_CODES:
        return False
    
    return True
```

### 7.2 Email Validation
- Must have non-empty body
- Must have valid date within expected range
- Sender must not be in ignored list

### 7.3 Excel Validation
- MSISDN must be unique across sheet
- Serial numbers must be sequential
- File must be valid `.xlsx` format

---

## 8. Duplicate Handling

### 8.1 Deduplication Layers
| Layer | Scope | Method |
|-------|-------|--------|
| Within email | Same email body | Set-based dedup during extraction |
| Within batch | All emails in one run | Set-based dedup before Excel write |
| Across runs | Previous Excel file | Check existing file before append |
| Across days | Daily files | No cross-day dedup (historical record preserved) |

### 8.2 Deduplication Logic
```python
def deduplicate_batch(numbers: List[Dict]) -> List[Dict]:
    seen = set()
    result = []
    for entry in numbers:
        msisdn = entry['msisdn']
        if msisdn not in seen:
            seen.add(msisdn)
            result.append(entry)
    return result
```

**Edge Case:** If same MSISDN appears in 2 emails with different subjects, keep first occurrence only.

---

## 9. HTML Email Handling

### 9.1 Problem
Outlook can return HTML-formatted emails via `HTMLBody` property.

### 9.2 Solution
```python
def clean_html_body(html_body: str) -> str:
    # Strip HTML tags
    text = re.sub(r'<[^>]+>', '', html_body)
    
    # Decode HTML entities
    text = html.unescape(text)
    
    # Collapse whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    
    return text
```

### 9.3 Current Gap
`outlook_reader.py` currently only reads `Body` (plain text). Need to add:
- Prefer `Body` if available and non-empty
- Fallback to `HTMLBody` → text conversion if `Body` is empty

---

## 10. Outlook Integration Approach

### 10.1 COM Connection
```python
import win32com.client

outlook = win32com.client.Dispatch("Outlook.Application")
namespace = outlook.GetNamespace("MAPI")
```

### 10.2 Folder Discovery
- Use `namespace.Stores` to enumerate all stores
- For each store, get default Inbox (`store.GetDefaultFolder(6)`)
- Recursively search subfolders for `Credit Limit Requests`
- Select folder with highest item count (handles duplicate folder names)

### 10.3 Item Retrieval
```python
items = folder.Items
items.Sort("[ReceivedTime]", True)  # Descending (newest first)
```

### 10.4 Filtering
- **Sender filter:** Compare extracted email against blocklist
- **Class filter:** Only `MailItem` (Class=43)
- **Date filter:** Compare `ReceivedTime` (UTC) against parsed range (UTC)

### 10.5 EntryID Cache
Store processed `EntryID` values to avoid re-processing:
```json
{
    "processed_ids": ["AAMkAD...", "AAMkAD..."]
}
```

### 10.6 Error Handling
- COM exceptions during iteration: skip item, continue
- Folder access denied: log and skip store
- Timeout during bulk read: implement pagination (read 100 items at a time)

---

## 11. Excel Export Design

### 11.1 Schema
| Column | Type | Description |
|--------|------|-------------|
| Serial No | Integer | Auto-incrementing row number |
| MSISDN Number | String | Normalized 8801XXXXXXXXX |
| Sender Email | String | Extracted sender address |
| Subject | String | Email subject line |
| Received Time | String | ISO format timestamp |

### 11.2 Modes
| Mode | Filename | Behavior |
|------|----------|----------|
| Default | `credit_limit_numbers.xlsx` | Overwrite each run |
| Daily | `credit_limit_YYYY-MM-DD.xlsx` | Append within same day |
| Append | Custom filename | Append to existing file |

### 11.3 File Lock Handling
```python
def _is_file_locked(filepath: str) -> bool:
    try:
        with open(filepath, 'r+b') as f:
            pass
        return False
    except (PermissionError, OSError):
        return True
```

If locked, generate: `credit_limit_YYYYMMDD_HHMMSS.xlsx`

### 11.4 Deduplication on Append
When appending to existing file:
1. Read existing MSISDN column into set
2. Filter new entries against set
3. Concatenate and write back

---

## 12. Logging Strategy

### 12.1 Log Levels
| Level | Usage |
|-------|-------|
| DEBUG | Template detection, regex matches, context analysis |
| INFO | Emails processed, numbers extracted, Excel saved |
| WARNING | File locked, sender ignored, no template matched |
| ERROR | COM failures, Excel write errors, cache corruption |

### 12.2 Log Format
```
2026-08-06 19:30:00,123 - INFO - Processing email: "Credit Limit Request" from user@example.com
2026-08-06 19:30:00,124 - DEBUG - Detected template: table_columnar
2026-08-06 19:30:00,125 - INFO - Extracted 3 MSISDNs: [8801805931595, ...]
2026-08-06 19:30:00,126 - WARNING - Sender system@robi.com ignored
2026-08-06 19:30:00,127 - ERROR - Failed to write Excel: [Errno 13] Permission denied
```

### 12.3 Log Rotation
Use `RotatingFileHandler`:
- Max file size: 10 MB
- Backup count: 5 files

---

## 13. Error Handling

### 13.1 Error Categories

| Category | Handling Strategy |
|----------|-------------------|
| Outlook COM failure | Retry 3 times with exponential backoff, then abort |
| Folder not found | Log error, exit gracefully |
| Invalid date format | Use defaults (last 7 days), log warning |
| No emails found | Normal outcome, log info |
| Excel file locked | Generate timestamped fallback filename |
| Cache corruption | Delete cache, start fresh, log warning |
| Regex compilation error | Fallback to safe default pattern, log error |

### 13.2 Graceful Degradation
- If template detection fails → use generic extraction
- If context filtering fails → include number (conservative approach)
- If Excel write fails → return numbers in memory, log path for manual save

---

## 14. Unknown Template Handling

### 14.1 Detection
If no template matches:
```python
template_id = detect_template(body)
if template_id == "generic":
    logger.warning(f"No template matched for email: {subject}")
    # Track for manual review
```

### 14.2 Generic Extraction
```python
def extract_generic(body: str) -> List[str]:
    # Apply core regex to entire body
    # Apply context filtering
    # Return results
```

### 14.3 Manual Review Queue
Store unknown template emails in `unknown_templates/` directory:
```
unknown_templates/
├── 2026-08-06_001.eml
├── 2026-08-06_002.eml
```

Include metadata file:
```
unknown_templates/
├── 2026-08-06_manifest.yaml
```

### 14.4 Template Addition Workflow
1. Engineer reviews unknown templates weekly
2. Identifies pattern in new format
3. Adds template definition to `templates.yaml`
4. Adds extraction function
5. Adds unit test
6. Re-runs processing on queued emails

---

## 15. Performance Considerations

### 15.1 Current Bottlenecks
| Component | Issue | Impact |
|-----------|-------|--------|
| Outlook COM iteration | Single-threaded, slow for 1000+ items | 30–60 seconds for large folders |
| Regex on full body | O(n) per email | Negligible for typical email sizes |
| Excel append | Reads entire file to check duplicates | Slow for large Excel files |

### 15.2 Optimizations
1. **Outlook COM:** Batch read with `GetFirst/GetNext`, limit to date range using `Items.Restrict`
2. **Regex:** Pre-compile patterns, cache compiled templates
3. **Excel:** Use `openpyxl` directly for append instead of pandas read+concat
4. **Parallelism:** Not applicable (COM is single-threaded apartment)

### 15.3 Targets
- 100 emails: < 10 seconds
- 1000 emails: < 60 seconds
- Excel append (10k rows): < 2 seconds

---

## 16. Scalability

### 16.1 Current Limits
- Single Outlook profile
- Single folder
- Single Excel output file
- Local execution only

### 16.2 Scaling Path
| Need | Solution |
|------|----------|
| Multiple folders | Configurable folder list in YAML |
| Multiple output files | Per-sender or per-template Excel routing |
| High volume (1000+ emails/day) | Increase poll interval, implement chunked processing |
| Multi-user | Export to shared network path (offline, no cloud) |
| Archive management | Monthly rollup: daily files → monthly summary |

### 16.3 Horizontal Scaling
Not applicable (offline, single-machine). Future: multiple Windows machines each processing a subset of senders.

---

## 17. Unit Testing Strategy

### 17.1 Test Framework
- `pytest` for test runner
- `pytest-mock` for mocking Outlook COM
- Fixtures in `tests/fixtures/`

### 17.2 Test Categories

#### 17.2.1 Outlook Reader Tests
```python
def test_connect_success(mock_outlook):
    reader = OutlookReader()
    assert reader.connect() == True

def test_folder_discovery(mock_outlook):
    reader = OutlookReader()
    folders = reader._find_credit_limit_folders()
    assert len(folders) > 0

def test_sender_filter(mock_outlook):
    reader = OutlookReader()
    emails = reader.read_emails(date_from, date_to, ignored_senders=["blocked@test.com"])
    assert all(e['sender_email'] != "blocked@test.com" for e in emails)
```

#### 17.2.2 Number Extractor Tests
```python
def test_format1_extraction():
    extractor = NumberExtractor()
    body = "MSISDN      New Credit Limit Amount\n\n8801805931595      0"
    result = extractor.extract_from_email({'body': body, ...})
    assert result[0]['msisdn'] == '8801805931595'

def test_format2_multiple():
    extractor = NumberExtractor()
    body = "8801895628852      0\n880180573668       0"
    result = extractor.extract_from_email({'body': body, ...})
    assert len(result) == 2

def test_format3_kv():
    extractor = NumberExtractor()
    body = "MSISDN : 8801895619003\nPresent Credit limit : 200 TK"
    result = extractor.extract_from_email({'body': body, ...})
    assert result[0]['msisdn'] == '8801895619003'

def test_signature_filtered():
    extractor = NumberExtractor()
    body = "Please remove 8801805773198.\n\nThanks\nMobile: 8801712345678"
    result = extractor.extract_from_email({'body': body, ...})
    assert len(result) == 1
    assert result[0]['msisdn'] == '8801805773198'

def test_alternative_filtered():
    extractor = NumberExtractor()
    body = "Request for 8801805773198.\nAlternative: 8801999999999"
    result = extractor.extract_from_email({'body': body, ...})
    assert len(result) == 1
```

#### 17.2.3 Excel Handler Tests
```python
def test_save_numbers():
    handler = ExcelHandler()
    data = [{'msisdn': '8801805931595', ...}]
    count, filename = handler.save_numbers(data)
    assert count == 1
    assert os.path.exists(filename)

def test_deduplication():
    handler = ExcelHandler()
    data = [
        {'msisdn': '8801805931595', ...},
        {'msisdn': '8801805931595', ...}  # duplicate
    ]
    count, _ = handler.save_numbers(data)
    assert count == 1

def test_append_mode():
    handler = ExcelHandler(filename='test.xlsx')
    handler.save_numbers([{'msisdn': '8801805931595', ...}])
    handler.save_numbers([{'msisdn': '8801805931596', ...}], append=True)
    # Verify both exist
```

#### 17.2.4 Cross Matcher Tests
```python
def test_cross_match_basic():
    result = cross_match(['8801805931595'], ['8801805931595'])
    assert result['match_percentage'] == 100.0

def test_cross_match_missing():
    result = cross_match(['8801805931595'], [])
    assert len(result['missing']) == 1
```

### 17.3 Coverage Targets
- `outlook_reader.py`: 80% (COM mocking limits coverage)
- `number_extractor.py`: 95% (core logic, fully testable)
- `excel_handler.py`: 90%
- `cross_matcher.py`: 100%
- Overall: 85%+

### 17.4 Test Data
Use YAML fixtures:
```yaml
# tests/fixtures/sample_emails.yaml
format1_table:
  - subject: "Credit Limit Request"
    body: |
      MSISDN      New Credit Limit Amount
      8801805931595      0
    expected: ["8801805931595"]

format3_kv:
  - subject: "Request"
    body: |
      MSISDN : 8801895619003
      Present Credit limit : 200 TK
    expected: ["8801895619003"]
```

---

## 18. Future Extensibility

### 18.1 Adding New Number Types
If the system needs to extract other numbers (e.g., National ID, Account Number):
1. Add new regex pattern in `models.py`
2. Add new context filter rules
3. Update Excel schema to support multiple columns
4. Add template-specific extraction for new type

### 18.2 Adding New Email Clients
If Outlook is replaced with another client:
1. Implement `EmailReader` interface in `outlook_reader.py`
2. Add new module (e.g., `gmail_reader.py`)
3. Update `background_service.py` to use configurable reader

### 18.3 Adding Webhooks/API
If real-time processing is needed:
1. Add `webhook_server.py` with FastAPI
2. Accept email payloads via POST
3. Process through same extraction pipeline
4. Return extracted MSISDNs in response

### 18.4 Configuration-Driven Design
Move all hardcoded values to YAML:
- `templates.yaml` — template definitions
- `ignored_senders.yaml` — blocklist
- `extraction_rules.yaml` — context filter keywords
- `validation_rules.yaml` — MSISDN patterns, operator codes

This allows non-developers to add templates or modify rules.

---

## 19. Edge Cases

### 19.1 Parsing Edge Cases

| Edge Case | Risk | Mitigation |
|-----------|------|------------|
| Email body is empty | No extraction | Log warning, skip email |
| Email body is HTML only | Regex misses numbers | Add HTML→text conversion |
| Number split across lines (`8801 8059 3159`) | Missed extraction | Remove spaces before regex |
| Numbers in tables with merged cells | Wrong column extraction | Detect table structure, look for MSISDN column header |
| Number in CC/BCC field | False extraction | Only scan Body/HTMLBody, not headers |
| Number in attachment filename | False extraction | Don't scan attachment names |
| Email with 100+ numbers | Memory/performance | Stream processing, batch Excel writes |
| Same number in 2 table rows | Duplicate | Deduplicate within email |
| Number with country code `+880` | Pattern miss | Extend regex to handle `+8801...` |
| Leading zeros in operator code (`8801000000000`) | Invalid MSISDN | Validate operator code range `[3-9]` |
| Number with dashes (`8801-8059-3159`) | Pattern miss | Strip dashes before regex |
| Email in non-English language | Template detection fails | Fallback to generic regex |
| Email with emoji in number field | Regex break | Exclude emoji from number pattern |
| Forwarded email with old request numbers | False positives | Strip forwarded section before extraction |
| Email with table but no MSISDN header | Template miss | Fallback to generic extraction |
| Number in image (screenshot) | Cannot extract | Log warning, flag for manual review |
| Email with MSISDN in subject only | May miss if body empty | Check subject as fallback |

### 19.2 Outlook Integration Edge Cases

| Edge Case | Risk | Mitigation |
|-----------|------|------------|
| Outlook not running | COM connection fails | Log error, suggest starting Outlook |
| Multiple Outlook profiles | Wrong profile selected | Allow profile selection in config |
| Large folder (10k+ items) | Slow iteration | Use `Items.Restrict` for date filtering |
| Item deleted during iteration | COM exception | Catch exception, skip item, continue |
| Timezone mismatch | Date filter rejects valid emails | Normalize all times to UTC |
| Network mailbox (Exchange cache mode) | Delayed item availability | Poll with overlap window |
| Item class is not MailItem (e.g., meeting request) | Wrong data extraction | Filter by Class=43 |
| Sender is Exchange distribution list | No email address | Handle gracefully, log warning |
| Folder path contains special characters | Path parsing fails | Use COM folder objects, not string paths |

### 19.3 Excel Edge Cases

| Edge Case | Risk | Mitigation |
|-----------|------|------------|
| Excel file open in another app | Write fails | Detect lock, use timestamped fallback |
| Disk full | Write fails | Catch IOError, log error |
| Corrupt Excel file | Read/append fails | Detect corrupt file, start new file |
| Very large Excel file (100k+ rows) | Slow append | Use chunked writes, consider database migration |
| Concurrent writes from multiple instances | Data corruption | File lock detection + process-level mutex |
| Unicode MSISDN (unlikely but possible) | Encoding issues | Use UTF-8 encoding explicitly |

### 19.4 Data Quality Edge Cases

| Edge Case | Risk | Mitigation |
|-----------|------|------------|
| Duplicate MSISDN in same email | Double counting | Deduplicate within email first |
| Same MSISDN across multiple emails | Double counting | Deduplicate across batch |
| MSISDN with typo (`880180593159` — 12 digits) | Invalid number | Length validation |
| MSISDN with extra digit (`88018059315951` — 14 digits) | Invalid number | Length validation |
| Number that looks like MSISDN but isn't (`8801000000000`) | False positive | Operator code validation |
| Email with no MSISDN but has credit limit text | Empty result | Log, not an error |

---

## 20. Implementation Roadmap

### Phase 1: Foundation (Week 1)
**Goal:** Establish project structure and core infrastructure.

- [ ] Initialize project with `pyproject.toml` and `requirements.txt`
- [ ] Create `src/`, `config/`, `services/`, `tests/` directories
- [ ] Implement `models.py` with data classes (`Email`, `MSISDN`, `ExtractionResult`)
- [ ] Set up logging infrastructure with rotation
- [ ] Create `config/templates.yaml` with 3 known templates
- [ ] Create `config/ignored_senders.yaml`
- [ ] Write base test suite with pytest fixtures
- [ ] Document environment setup (Python version, dependencies)

**Deliverable:** Project scaffolding, working test framework.

---

### Phase 2: Core Refactoring (Week 2)
**Goal:** Refactor existing modules into clean, testable architecture.

- [ ] Refactor `outlook_reader.py`:
  - Add HTML body support (`HTMLBody` → text)
  - Improve date filtering with `Items.Restrict`
  - Add retry logic for COM failures
- [ ] Refactor `number_extractor.py`:
  - Add template registry system
  - Implement template detection
  - Add generic fallback extractor
- [ ] Refactor `excel_handler.py`:
  - Add chunked append for large files
  - Improve lock detection
- [ ] Add `models.py` integration to all modules
- [ ] Achieve 80%+ test coverage on refactored modules

**Deliverable:** Refactored modules with 80% test coverage.

---

### Phase 3: Template Expansion (Week 3)
**Goal:** Support all 10–15 email formats.

- [ ] Collect remaining email formats from users
- [ ] Add template definitions to `templates.yaml`
- [ ] Implement extraction functions for each template
- [ ] Add unit tests for each template
- [ ] Create `unknown_templates/` directory and manifest system
- [ ] Implement unknown template queue

**Deliverable:** All templates supported, unknown template handling in place.

---

### Phase 4: Robustness & Validation (Week 4)
**Goal:** Add comprehensive validation and error handling.

- [ ] Implement MSISDN validation rules (length, prefix, operator code)
- [ ] Add HTML email cleaning
- [ ] Add space/dash stripping before regex
- [ ] Implement multi-layer deduplication
- [ ] Add structured error handling with retry logic
- [ ] Add health check endpoint (for monitoring)
- [ ] Add metrics collection (emails processed, numbers found, errors)

**Deliverable:** Production-ready robustness layer.

---

### Phase 5: Dashboard & UX (Week 5)
**Goal:** Polish Streamlit dashboard and CLI.

- [ ] Add template statistics to dashboard
- [ ] Add unknown template review UI
- [ ] Add export options (CSV, JSON in addition to Excel)
- [ ] Add batch history view
- [ ] Improve CLI output with progress bars
- [ ] Add `--dry-run` mode for testing

**Deliverable:** Polished user interfaces.

---

### Phase 6: Deployment & Monitoring (Week 6)
**Goal:** Production deployment setup.

- [ ] Create Windows installer (Inno Setup or MSI)
- [ ] Set up Windows Task Scheduler automation
- [ ] Add startup configuration wizard
- [ ] Create monitoring dashboard (log viewer, metrics)
- [ ] Write operations manual
- [ ] Conduct user acceptance testing

**Deliverable:** Production-ready deployment package.

---

## 21. Risk Register

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Outlook COM API changes | Low | High | Pin `pywin32` version, test on Outlook updates |
| New email formats not caught | Medium | Medium | Unknown template queue, weekly review |
| Excel file corruption | Low | High | Backup before write, lock detection |
| Large folder performance | Medium | Medium | Implement pagination, `Items.Restrict` |
| Cache file corruption | Low | Low | Validate JSON on load, rebuild if corrupt |

---

## 22. Open Questions

1. Should we support `+880` prefix in addition to `8801`/`01`?
2. Should daily Excel files be archived after N days?
3. Should the system support multiple output folders (per department)?
4. Should we implement email marking (read/unread) after processing?
5. Should the system send notifications on errors (local only)?

---

## 23. Approval Checklist

- [ ] Architecture reviewed by team
- [ ] Template list finalized with sample emails
- [ ] MSISDN validation rules confirmed
- [ ] Excel schema approved
- [ ] Logging requirements confirmed
- [ ] Error handling priorities agreed
- [ ] Test coverage targets accepted
- [ ] Deployment timeline approved

---

*Document prepared for architecture review. Do not implement until approved.*
