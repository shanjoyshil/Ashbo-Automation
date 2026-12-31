# Phase 1 — Rule-Bypass Audit Report

## Principle enforced
NO ACTIVE SAVED RULE = NO BUSINESS EXECUTION.
Safe read-only operations (authentication, health checks, source metadata inspection, rule management) remain available.

## Identified bypasses

| # | File | Function / API | Current behavior | Enforcement status | Impact | Minimal fix |
|---|------|----------------|------------------|--------------------|--------|-------------|
| 1 | `core/rule_engine.py:1550` | `RuleEngineManager.preview_rule` | Accepts arbitrary `rule_data` dict directly; no `_ensure_active`, no saved-rule lookup. Executes unsaved rule definitions against source files. | **BYPASS** — no active saved rule required | Arbitrary filter/transform execution via manager; reachable through HTTP preview endpoint | Require saved active rule_id; execute saved definition only; reject unsaved `rule_data` |
| 2 | `web/routes/reports_engine.py:462` | `POST /reports-engine/rules/preview` | Passes request body `data` (unsaved rule_data) straight to `rule_manager.preview_rule`. No `rule_id`, no active check. | **BYPASS** — direct API can execute unsaved rules | Direct API bypass of saved-rule semantics | Require `rule_id`/`id` resolving to an existing active rule; use saved rule definition |
| 3 | `web/routes/reports_engine.py:1954` | `POST /reports-engine/cdr/generate` | When `rule_id` is absent, validates and executes an ad-hoc unsaved rule payload (incl. arbitrary Excel formulas in `custom_columns`). | **BYPASS** — CDR report generated outside any saved rule | Ad-hoc CDR generation + arbitrary formula execution | Require valid saved `rule_id`; reject missing/nonexistent/disabled rule; reject runtime semantic overrides |
| 4 | `web/routes/reports_engine.py:1902` | `POST /reports-engine/cdr/rules/preview` | Validates and executes an ad-hoc unsaved CDR rule payload (incl. formulas). No saved-rule check. | **BYPASS** — preview executes unsaved CDR rules/formulas | Arbitrary formula/filter preview outside saved rule | Require saved active `rule_id`; execute saved CDR rule only |
| 5 | `main.py:171-172` | Credit Limit CLI main() | `unique_msisdns = total_rows` (counts total rows, not distinct MSISDNs). | **Incorrect count** (not a bypass) | Wrong unique MSISDN count in credit-limit report | Count distinct MSISDN values |
| 6 | `processes/credit_limit/service.py`, `web/routes/credit_limit.py`, `main.py`, `background_service.py` | Credit Limit Email Pipeline | Uses saved `credit_limit_rules.json` accept/ignore keywords via `is_credit_limit_email`. Already gated on saved rules; `load_credit_limit_rules()` falls back to hardcoded defaults only when file is absent. | **Already enforced** (saved keyword rules) | No code bypass, but uses a separate rule store (not core Rule Engine) — by architectural necessity (Outlook emails vs source-file dataframes) | Document; no code change (would rewrite architecture / break 27 tests) |
| 7 | `web/routes/payment.py` `/api/rules/evaluate`, `/api/conditional-rules/test` | Payment formula evaluation | Evaluates arbitrary `formula` + `context` from request via safe `evaluate_excel_formula` parser (no `eval()`). | **Rule-management/testing** — existing tests depend on it | Arbitrary formula evaluation, but within the payment rules studio (rule testing) | Leave unchanged (covered by existing tests; formula parser is safe, no `eval()`) |
| 8 | `web/routes/database.py` `/api/lookup-msisdn(s)` | Central DB MSISDN lookup | Read-only live search against central database. | **Read-only** — not business execution | None | None |
| 9 | `core/source_files.py` `inspect_source_*` | Source metadata inspection | Read-only column/profile/sample inspection of uploaded files. | **Read-only** — permitted | None | None |

## Notes
- Existing `execute_rule`, `generate_table_data`, `/api/generate`, `/api/table`, `/api/batch-generate`, `/generate/<action_name>` already route through `_ensure_active` and require a saved active rule. Not bypasses.
- `evaluate_excel_formula` (in `processes/payment/breakdown_processor.py`) is a hand-written safe parser (no `eval()`); formula execution inside saved payment/CDR rules is legitimate.
- Six confirmed bypass areas from the task map to items 1–5 above. Credit limit (item 6) is already gated on its saved keyword rules.
