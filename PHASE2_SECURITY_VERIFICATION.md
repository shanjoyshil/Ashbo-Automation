# Phase 2 — Post-Implementation Security Verification Report

**Scope:** Read-only security verification of all rule-enforcement paths after Phase 1 implementation.
**Restrictions honored:** No source code, configuration, database records, rules, or files modified. No destructive tests run.
**Test status at time of verification:** 233 passed, 0 failed.

---

## Executive Summary

After the Phase 1 fixes, the report/CDR/preview business execution paths are fully secured:
- `/reports-engine/rules/preview` — requires saved active rule (400/404/403)
- `/reports-engine/cdr/generate` — requires valid saved `rule_id` (400/404/403); ad-hoc payloads rejected
- `/reports-engine/cdr/rules/preview` — requires valid saved `rule_id` (400/404/403)
- `/api/generate/<action_name>` and `/generate/<action_name>` — require saved active rule via `execute_rule` → `_ensure_active`

However, **the project does NOT fully satisfy "NO ACTIVE SAVED RULE = NO BUSINESS EXECUTION"** across all independent processing paths. Two credit-limit entry points (CLI `main.py` and background service `background_service.py`) process emails and generate Excel output without consulting saved credit-limit rules. Two payment formula test endpoints evaluate arbitrary formulas outside saved rules. These are detailed below.

---

## Finding 1 — Credit Limit CLI bypasses saved credit-limit rules (Critical)

| Field | Detail |
|-------|--------|
| **File / Function** | `main.py:93-201` `main()` |
| **Security risk** | Business execution (email read → MSISDN extraction → Excel export) runs without loading or consulting saved credit-limit rules (`credit_limit_rules.json` accept/ignore keywords). Any email in the Outlook "Credit Limit Requests" folder is processed regardless of saved keyword rules. |
| **Evidence** | `main.py:146-149` directly calls `cleaner.clean()` then `extract_msisdns_with_reason()` for every email. There is no call to `load_credit_limit_rules()` and no call to `is_credit_limit_email()`. Contrast with `processes/credit_limit/service.py:216` which does call `is_credit_limit_email()`. |
| **Severity** | Critical — core credit-limit business execution occurs outside any saved rule. |
| **Recommended fix** | Gate `main.py` processing on `is_credit_limit_email(text, subject)` (from `EmailCleaner`) using keywords loaded via `load_credit_limit_rules()`, matching the existing `CreditLimitProcess.process()` behavior in `processes/credit_limit/service.py`. |

---

## Finding 2 — Credit Limit Background Service bypasses saved credit-limit rules (Critical)

| Field | Detail |
|-------|--------|
| **File / Function** | `background_service.py:82-110` `process_new_emails()` |
| **Security risk** | The scheduled/background credit-limit processor reads all credit-limit emails, skips only roaming/unbilled and enhancement-report exclusions, then extracts MSISDNs and exports Excel for ALL remaining emails. Saved credit-limit keyword rules are never consulted. |
| **Evidence** | `background_service.py:97-110`: the loop only calls `is_roaming_unbilled_exclusion()` and `is_enhancement_report_exclusion()`. It never calls `is_credit_limit_email()` or `load_credit_limit_rules()`. |
| **Severity** | Critical — scheduled background business execution occurs outside any saved rule. |
| **Recommended fix** | Add an `is_credit_limit_email(cleaned_body, email.subject)` check (from `EmailCleaner`) inside `process_new_emails()` before `extract_msisdns_with_reason()`, using saved keywords from `load_credit_limit_rules()`. |

---

## Finding 3 — Payment formula test endpoint evaluates arbitrary formulas outside saved rules (Medium)

| Field | Detail |
|-------|--------|
| **File / Function** | `web/routes/payment.py:710` `api_test_conditional_rule` (`POST /payment/api/conditional-rules/test`) |
| **Security risk** | Accepts an arbitrary `rule` object (including formulas) from the request body and evaluates its formulas against a supplied context. This executes formula logic outside any saved/persisted rule. |
| **Evidence** | `web/routes/payment.py:710-747` reads `rule` from `request.get_json()`, builds a context, then calls `resolve_column_spec_value()` → `evaluate_excel_formula()` for `CUSTOM:` specs. No saved-rule lookup, no `rule_id`, no active check. |
| **Severity** | Medium — formula parser is a hand-written safe parser (no `eval()`/`exec()`/`compile()`), so no arbitrary code execution; however arbitrary formulas execute outside saved-rule semantics. |
| **Recommended fix** | Restrict this testing endpoint to only operate on saved rule IDs (look up the rule in `payment_rules.json` and require `is_active`), or document it as a Rules-Studio testing-only endpoint that must not be exposed to untrusted callers. |

---

## Finding 4 — Payment formula evaluate endpoint evaluates arbitrary formulas outside saved rules (Medium)

| Field | Detail |
|-------|--------|
| **File / Function** | `web/routes/payment.py:665` `api_evaluate_excel_formula` (`POST /payment/api/rules/evaluate`) |
| **Security risk** | Accepts arbitrary `formula` + `context` from the request body and evaluates them via `evaluate_excel_formula()`. No saved-rule association. |
| **Evidence** | `web/routes/payment.py:665-687` reads `formula` and `context` directly from the JSON body and passes them to `evaluate_excel_formula(formula, context, lookup_tables)`. |
| **Severity** | Medium — the parser in `processes/payment/breakdown_processor.py:362-528` (`_eval_excel_expr`) is a hand-written recursive-descent parser supporting only Excel operators/functions and variable references; it does NOT use `eval()`, `exec()`, `compile()`, or any dynamic Python execution. No arbitrary code execution vector. |
| **Recommended fix** | Document as a formula-testing utility (Rules Studio preview), not a production execution path. If production formula evaluation is required, route it through saved payment rules only. |

---

## Finding 5 — No per-user rule ownership / authorization validation (Medium)

| Field | Detail |
|-------|--------|
| **File / Function** | `web/app.py` (CSRF + local-only access); all route modules (no ownership checks) |
| **Security risk** | There is no per-user rule ownership, permission, or session-based authorization. Rules are stored as global/shared JSON (`report_rules.json`, `cdr_rules.json`, `payment_rules.json`, `credit_limit_rules.json`) with no `user_id`/`owner` field. Any caller with access to the local portal can read, modify, preview, or generate from any rule. |
| **Evidence** | `web/app.py` enforces CSRF, same-origin, and local-only access (`PORTAL_ALLOW_REMOTE`), but no authentication/session or rule-ownership checks exist in any route. `get_rule(rule_id)` looks up by ID only with no caller identity. |
| **Severity** | Medium — theoretical risk; the application is a single-user local desktop portal (per `web/app.py` docstring), so multi-tenant isolation is not a designed requirement. |
| **Recommended fix** | If multi-user access is ever introduced, add `owner`/`user_id` to rules and enforce ownership checks in `get_rule()`/route handlers. No change needed for the current single-user local model. |

---

## Finding 6 — IR Status workspace uses its own config model, not core saved rules (Low/Theoretical)

| Field | Detail |
|-------|--------|
| **File / Function** | `web/routes/ir_status.py` (`IRStatusService`), `processes/ir_status/service.py` |
| **Security risk** | The IR Status workspace performs data transformation (field mapping, current-balance merge, Excel download) using its own persisted config (`ir_status` config JSON), not the core Rule Engine's saved active rules. It is a separate feature area with its own configuration model. |
| **Evidence** | `ir_status.py` endpoints (`/ir-status/upload-current-balance`, `/ir-status/save-config`, `/ir-status/download-excel`) delegate to `IRStatusService` which reads/writes its own config files. No `rule_id`, no `_ensure_active`, no saved-rule check. |
| **Severity** | Low — this is a distinct feature (IR Status field-mapping/lookup tool), not a bypass of report/CDR rule enforcement. It does not execute report/CDR rules. |
| **Recommended fix** | No code change required unless the product decides IR Status should also route through the core Rule Engine. Documented as a separate processing domain with its own config model. |

---

## Finding 7 — Source inspection is read-only metadata (Safe — no finding)

| Field | Detail |
|-------|--------|
| **File / Function** | `core/rule_engine.py:1592` `inspect_source_columns()`, `core/source_files.py` `inspect_source_*` |
| **Security risk** | None — read-only column/profile/sample inspection of uploaded files. Explicitly permitted by the safety rules ("safe read-only operations such as ... source metadata inspection ... may remain available"). |
| **Severity** | Safe — no business execution. |

---

## Finding 8 — Database/MSISDN lookups are read-only (Safe — no finding)

| Field | Detail |
|-------|--------|
| **File / Function** | `web/routes/database.py` `/api/lookup-msisdn(s)`, `ir_status.py` `/ir-status/api/lookup-msisdn(s)` |
| **Security risk** | None — read-only live search against the central database. No rule execution, no data transformation, no report generation. |
| **Severity** | Safe — no business execution. |

---

## Verification of Rule Integrity (post-Phase 1 fixes)

| Check | Result | Evidence |
|-------|--------|----------|
| Disabled rules cannot execute (report/CDR) | ✅ Fixed | `reports_engine.py:481-485` (preview), `reports_engine.py:2015-2019` (CDR generate), `rule_engine.py:1394` `_ensure_active` inside `execute_rule` |
| Runtime payloads cannot override saved rule definitions | ✅ Fixed | `reports_engine.py:470-503` preview uses saved `rule` only; `reports_engine.py:2020-2030` CDR generate rejects `_CDR_SEMANTIC_FIELDS` overrides; `execute_rule` uses `dict(rule)` (saved definition) |
| Missing/invalid rule IDs fail closed | ✅ Fixed | `reports_engine.py:472-480` (preview: 400 missing, 404 not found); `reports_engine.py:2005-2014` (CDR generate: 400 missing, 404 not found) |
| `_ensure_active` reused centrally | ✅ Fixed | `rule_engine.py:1357-1362` `_ensure_active`, called by `execute_rule` (1394) and `preview_rule` (1576) |

---

## Verification of Background Services

| Entry point | Rule validation | Status |
|-------------|----------------|--------|
| `background_service.py` `process_new_emails()` | None — processes emails without saved credit-limit rules | **BYPASS** (Finding 2) |
| `web/routes/credit_limit.py` `/credit-limit` POST | ✅ Via `CreditLimitProcess.process()` → `is_credit_limit_email()` | Secured |
| `main.py` CLI `main()` | None — processes all credit-limit folder emails | **BYPASS** (Finding 1) |

---

## Verification of Authorization

| Area | Finding |
|------|---------|
| Authentication/session | None (single-user local desktop portal per `web/app.py`) |
| CSRF protection | ✅ `web/app.py` `csrf_protect` on state-changing routes |
| Same-origin / local-only | ✅ `web/app.py` `PORTAL_ALLOW_REMOTE`, referer/origin checks |
| Rule ownership / per-user permissions | ❌ None — rules are global/shared JSON with no owner field (Finding 5) |
| Direct API bypass | ❌ `/payment/api/rules/evaluate` and `/payment/api/conditional-rules/test` accept arbitrary payloads (Findings 3-4) |

---

## Verification of API Coverage — All Business Processing Endpoints

| Endpoint | Secures via saved active rule? | Status |
|----------|-------------------------------|--------|
| `POST /reports-engine/rules/preview` | ✅ (400/404/403) | Fixed |
| `POST /reports-engine/cdr/generate` | ✅ (400/404/403, ad-hoc rejected) | Fixed |
| `POST /reports-engine/cdr/rules/preview` | ✅ (400/404/403) | Fixed |
| `GET/POST /api/generate/<action_name>` | ✅ via `execute_rule`→`_ensure_active` + explicit active check | Secured |
| `GET /generate/<action_name>` | ✅ via `execute_rule`→`_ensure_active` (PermissionError caught) | Secured |
| `POST /payment/api/rules/evaluate` | ❌ arbitrary formula+context | Finding 4 |
| `POST /payment/api/conditional-rules/test` | ❌ arbitrary rule+formulas | Finding 3 |
| `POST /credit-limit` | ✅ via `CreditLimitProcess.process()` | Secured |
| `background_service.py process_new_emails()` | ❌ no saved rule check | Finding 2 |
| `main.py` CLI | ❌ no saved rule check | Finding 1 |
| `POST /ir-status/upload-current-balance` | Separate config model (IR Status) | Finding 6 (Low) |
| `GET /ir-status/lookup-msisdn(s)` | Read-only DB lookup | Safe (Finding 8) |

---

## Conclusion

### Does the project satisfy "NO ACTIVE SAVED RULE = NO BUSINESS EXECUTION"?

**Partially satisfied — NOT fully.**

**Confirmed vulnerabilities (require code changes):**
1. `main.py` `main()` — credit-limit CLI executes outside saved credit-limit rules (Critical)
2. `background_service.py` `process_new_emails()` — scheduled credit-limit processing executes outside saved credit-limit rules (Critical)

**Theoretical / lower-risk findings (documented, not vulnerabilities in the single-user local model):**
3. `web/routes/payment.py` `api_evaluate_excel_formula` — arbitrary formula evaluation outside saved rules (Medium; safe parser, no code execution)
4. `web/routes/payment.py` `api_test_conditional_rule` — arbitrary rule formula testing outside saved rules (Medium; safe parser, no code execution)
5. No per-user rule ownership/authorization (Medium; theoretical for single-user local portal)
6. IR Status workspace uses its own config model, not core saved rules (Low; separate feature domain)

**Secured by Phase 1 fixes (no further action needed):**
- Report rule preview, CDR generate/preview, report generation (`/api/generate`, `/generate`) all require saved active rules and reject runtime overrides.

### Recommendation
Close Findings 1 and 2 (credit-limit CLI and background service) by gating them on `is_credit_limit_email()` / `load_credit_limit_rules()` to match the existing `CreditLimitProcess.process()` behavior. Findings 3-6 are documented risks appropriate to the current single-user local desktop portal architecture and do not introduce arbitrary code execution (the formula parser is `eval()`-free).
