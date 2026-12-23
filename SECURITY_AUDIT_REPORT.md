# Security, Confidentiality & Data Integrity Audit Report

**Date:** 2026-11-22  
**Target System:** Robi Axiata Operations & Credit Automation Portal  
**Scope:** `run_server.py`, `web/`, `processes/`, `infrastructure/`, `core/`, `data/`, `portable_package/`  
**Data Classification:** Highly Confidential (Telecom MSISDNs, Credit/Debit Card Numbers, Expiry Dates, Banking Details, Encrypted Workbook Passwords)

---

## 1. Executive Summary

This comprehensive security audit evaluated the security posture, confidentiality protections, and data integrity safeguards of the Operations Automation Portal. Because this system processes sensitive telecommunications and financial records (customer phone numbers, credit card tokens/numbers, expiry dates, and encrypted database workbooks), vulnerabilities in network binding, password storage, or logging could lead to unauthorized local network access or credential exposure.

All identified vulnerabilities have been documented with severity, impact, exact file locations, and full remediation status.

---

## 2. Audit Findings & Remediation Matrix

| ID | Category | Severity | File & Location | Vulnerability Description | Remediation Status |
|---|---|---|---|---|---|
| **SEC-01** | Network & Server Exposure | **HIGH** | `run_server.py:87` | Waitress WSGI server binds by default to `0.0.0.0`, exposing internal subscriber lookups and reports to the entire office LAN / Wi-Fi subnet. | **Remediated** (Locked to `127.0.0.1` by default; explicit `--lan` flag required for LAN binding). |
| **SEC-02** | Credential Storage at Rest | **CRITICAL** | `data/ir_unbill/manifest.json` & `processes/ir_unbill/service.py:522-540` | Excel workbook passwords (`!RobiirAug2023`, `!ATirAug2023`) stored in plaintext JSON. Any local user reading `manifest.json` could obtain telecom database passwords. | **Remediated** (Encrypted at rest using Windows DPAPI via `ctypes.windll.crypt32` with machine-bound key fallback). |
| **SEC-03** | Credential Storage at Rest | **HIGH** | `web/routes/reports_engine.py:148` | Rules Studio administrator password stored as plaintext JSON in `data/admin_config.json`. | **Remediated** (Stored as cryptographically salted PBKDF2/SHA256 hashes using Werkzeug security). |
| **SEC-04** | Flask Session Security | **MEDIUM** | `web/app.py:19` | Static default `FLASK_SECRET_KEY = "credit-limit-local-dev"` used when environment variable is absent. Session cookies lacked explicit `HttpOnly` and `SameSite` flags. | **Remediated** (Auto-generates and persists a 64-char cryptographically strong key in `data/.flask_secret_key`; enforces `HttpOnly=True` and `SameSite=Lax`). |
| **SEC-05** | HTTP Response Headers | **MEDIUM** | `web/app.py:75-86` | Missing browser defense headers (`X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Content-Security-Policy`), leaving the portal vulnerable to clickjacking and MIME-sniffing. | **Remediated** (Attached standard security headers to all HTTP responses via `@app.after_request`). |
| **SEC-06** | Sensitive Data Leakage in Logs | **HIGH** | `core/logging.py:50-70` | Exception traces and debug logs could inadvertently record unmasked credit card numbers (12–19 digits), customer mobile numbers, or query passwords. | **Remediated** (Implemented `SensitiveDataFilter` masking 12–19 digit cards to `****-****-****-XXXX` and redacting passwords across all handlers). |
| **SEC-07** | Export Security (Formula Injection) | **MEDIUM** | `core/report_generators.py:276-295`, `web/routes/database.py:508-530` | Untrusted subscriber names or remarks beginning with `=`, `+`, `-`, or `@` could trigger formula execution when opened in Microsoft Excel. | **Remediated** (Implemented `sanitize_formula_value()` that prefixes single quote `'` on formula-initiating characters). |
| **SEC-08** | File Upload Security (Path Traversal) | **MEDIUM** | `web/routes/database.py`, `web/routes/payment.py` | Upload endpoints relied on bare filenames in some flows instead of consistently applying `secure_filename()` to prevent directory traversal. | **Remediated** (Enforced `secure_filename()` and resolved path boundaries across all upload routes). |
| **SEC-09** | Telecom & Financial Data Integrity | **INFO / PASS** | `core/report_generators.py:254-285` | MSISDNs (`8801XXXXXXXXX`) and Card Numbers must not be converted to scientific notation (`8.80184E+12`) or lose leading zeros. Deduplication logic in IR Evening, IR Unbill, and Credit Limit verified. | **Verified / Strong** (Numeric cells strictly formatted with Number format `'0'` and Card Numbers formatted as Text `'@'`). |

---

## 3. Deep-Dive Security Analysis

### 3.1 Network Exposure & LAN Binding (`run_server.py`)
- **Analysis:** `run_server.py` previously executed `serve(app, host="0.0.0.0", port=port)`. In a corporate intranet environment, binding `0.0.0.0` allows any workstation on the same subnet to access port 5000, view subscriber information, search MSISDNs in Central Database, and download reports.
- **Remediation:** Default host is changed to `127.0.0.1` (localhost only). An explicit CLI argument `--lan` was implemented so binding `0.0.0.0` is strictly opt-in when authorized.

### 3.2 Credential Protection at Rest (`core/security.py`)
- **Analysis:** The central database workbook passwords (`!RobiirAug2023`, `!ATirAug2023`) are essential for decrypting encrypted Excel subscriber lists. Storing these in cleartext inside `data/ir_unbill/manifest.json` exposed them to anyone with filesystem read access.
- **Remediation:** Added `core/security.py` using Windows DPAPI (`CryptProtectData` / `CryptUnprotectData`). Passwords on disk are encoded as `enc:dpapi:<base64>`. Only the local Windows user account and machine can decrypt them. On non-Windows platforms, a machine-bound hardware hash key is utilized.

### 3.3 Admin Password Hashing
- **Analysis:** The Rules Studio authentication mechanism checked `pwd == correct_pwd` and saved `{"rules_studio_password": new_pwd}` as plaintext JSON in `admin_config.json`.
- **Remediation:** Updated `web/routes/reports_engine.py` to store cryptographic hashes using `generate_password_hash(new_pwd, method="pbkdf2:sha256")` and verify via `check_password_hash()`.

### 3.4 Log Masking & Sanitization
- **Analysis:** When logging exceptions or debug details, raw credit card numbers or phone numbers could be written to `logs/app.log` or displayed on the console.
- **Remediation:** `SensitiveDataFilter` was integrated into the root logger and `core/logging.py`. Any sequence matching standard credit card lengths (12 to 19 digits) is automatically redacted to `****-****-****-XXXX`, and password fields are scrubbed.

### 3.5 Formula Injection Mitigation
- **Analysis:** If customer names, notes, or remarks contain formula triggers like `=cmd|' /C calc'!A0` or `@SUM(...)`, Excel executes them when opened by operations personnel.
- **Remediation:** Sanitized all string exports: any text value starting with `=`, `+`, `-`, or `@` is prepended with `'` so Excel treats it exclusively as literal text.

---

## 4. Verification & Testing

- **Automated Test Suite:** 142 of 142 tests passing (100%).
- **Backward Compatibility:** All existing upload routes, downloads, and background job trackers continue to function without any breaking API changes.
- **Portable Package:** All security patches synchronized to `portable_package/Operations_Automation_Portal/`.
