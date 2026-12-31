"""Automatic activity footprint tracking for rule/config/template/delete mutations.

Captures state-changing actions that do not already call ``record_activity()``
directly in their route handlers, so every rule edit, reset, toggle, template
change, Current Balance upload/delete, and file/slot deletion leaves an
auditable record in ``report_history`` (synced to the Admin Panel).

Uses existing allowed ``activity_type`` values ('Upload') so no Supabase
database schema migration is required.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional, Tuple

from flask import Request, Response, session

from core.report_history import record_activity

logger = logging.getLogger(__name__)

# (regex pattern on request.path, category, lowercase label prefix)
# Only covers mutation endpoints that do NOT already call record_activity().
_TRACKED_MUTATIONS: Tuple[Tuple[re.Pattern[str], str, str], ...] = (
    # IR Status: Current Balance upload/delete, rules/mapping, toggles, templates
    (re.compile(r"^/ir-status/(?:api/)?(?:upload-current-balance|current-balance/upload)$"), "IR", "ir_status_cb_upload"),
    (re.compile(r"^/ir-status/(?:api/)?(?:delete-current-balance|current-balance/delete)$"), "IR", "ir_status_cb_delete"),
    (re.compile(r"^/ir-status/(?:api/)?(?:config|save-config|field-mapping|save-field-mapping)$"), "IR", "rule_save_ir_status"),
    (re.compile(r"^/ir-status/(?:api/)?(?:config/reset|reset-config)$"), "IR", "rule_reset_ir_status"),
    (re.compile(r"^/ir-status/(?:api/)?(?:fields/toggle|toggle-field)$"), "IR", "rule_toggle_ir_status"),
    (re.compile(r"^/ir-status/(?:api/)?(?:template/upload|upload-template)$"), "IR", "template_upload_ir_status"),
    (re.compile(r"^/ir-status/(?:api/)?(?:template/delete|delete-template)$"), "IR", "template_delete_ir_status"),
    # Rules Studio & CDR Rules
    (re.compile(r"^/rules/save$"), "IR", "rule_save_studio"),
    (re.compile(r"^/rules/toggle/([^/]+)$"), "IR", "rule_toggle_studio"),
    (re.compile(r"^/rules/delete/([^/]+)$"), "IR", "rule_delete_studio"),
    (re.compile(r"^/rules/duplicate/([^/]+)$"), "IR", "rule_duplicate_studio"),
    (re.compile(r"^/rules/reset-defaults$"), "IR", "rule_reset_studio"),
    (re.compile(r"^/cdr/rules/save$"), "IR", "rule_save_cdr"),
    (re.compile(r"^/cdr/rules/delete/([^/]+)$"), "IR", "rule_delete_cdr"),
    (re.compile(r"^/cdr/delete/([^/]+)$"), "IR", "file_delete_cdr"),
    # IR Evening & Credit Limit Rules
    (re.compile(r"^/ir-evening/api/rules$"), "IR", "rule_save_ir_evening"),
    (re.compile(r"^/ir-evening/api/rules/reset$"), "IR", "rule_reset_ir_evening"),
    (re.compile(r"^/credit-limit/api/rules$"), "IR", "rule_save_credit_limit"),
    (re.compile(r"^/credit-limit/api/rules/reset$"), "IR", "rule_reset_credit_limit"),
    # Source Files deletions & slot changes
    (re.compile(r"^/source-files/delete/([^/]+)(?:/([^/]+))?$"), "IR", "file_delete_source"),
    (re.compile(r"^/source-files/delete-all$"), "IR", "file_delete_all_sources"),
    (re.compile(r"^/source-files/create-slot$"), "IR", "slot_create_source"),
    (re.compile(r"^/source-files/delete-slot/([^/]+)$"), "IR", "slot_delete_source"),
    # Payment Rules Studio, versions, templates, slot deletions
    (re.compile(r"^/payment/api/rules/save$"), "Payment", "rule_save_payment"),
    (re.compile(r"^/payment/api/rules/reset$"), "Payment", "rule_reset_payment"),
    (re.compile(r"^/payment/api/rules/import$"), "Payment", "rule_import_payment"),
    (re.compile(r"^/payment/api/rules/versions/([^/]+)/restore$"), "Payment", "rule_restore_payment"),
    (re.compile(r"^/payment/api/rules/versions/([^/]+)/delete$"), "Payment", "rule_version_delete_payment"),
    (re.compile(r"^/payment/api/conditional-rules/save$"), "Payment", "cond_rule_save_payment"),
    (re.compile(r"^/payment/api/conditional-rules/([^/]+)/toggle$"), "Payment", "cond_rule_toggle_payment"),
    (re.compile(r"^/payment/api/conditional-rules/([^/]+)/delete$"), "Payment", "cond_rule_delete_payment"),
    (re.compile(r"^/payment/api/operations/add$"), "Payment", "operation_add_payment"),
    (re.compile(r"^/payment/api/operations/delete$"), "Payment", "operation_delete_payment"),
    (re.compile(r"^/payment/report/api/rules$"), "Payment", "report_rule_save_payment"),
    (re.compile(r"^/payment/report/api/rules/reset$"), "Payment", "report_rule_reset_payment"),
    (re.compile(r"^/payment/templates/upload/([^/]+)$"), "Payment", "template_upload_payment"),
    (re.compile(r"^/payment/delete/([^/]+)$"), "Payment", "file_delete_payment"),
)


def _extract_uploaded_filename(req: Request) -> str:
    try:
        for file_obj in req.files.values():
            if file_obj and getattr(file_obj, "filename", None):
                return Path(str(file_obj.filename)).name.lower()
    except Exception:
        pass
    return ""


def _extract_error_summary(resp: Response) -> Optional[str]:
    if resp.status_code < 400:
        return None
    try:
        if resp.is_json:
            payload = resp.get_json(silent=True)
            if isinstance(payload, dict):
                err = payload.get("error") or payload.get("message")
                if err:
                    return str(err)[:200]
    except Exception:
        pass
    return f"HTTP {resp.status_code}"


def record_mutation_footprint(req: Request, resp: Response) -> None:
    """Best-effort audit record for tracked POST/PUT/PATCH/DELETE mutations."""
    if req.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    # Skip unauthenticated/blocked requests (e.g. 401/403 from auth/CSRF gates)
    if resp.status_code in (401, 403):
        return

    path = req.path or ""
    for pattern, category, prefix in _TRACKED_MUTATIONS:
        match = pattern.match(path)
        if not match:
            continue

        suffix = _extract_uploaded_filename(req)
        if not suffix and match.groups():
            parts = [str(g).strip().lower() for g in match.groups() if g]
            if parts:
                suffix = "_".join(parts)

        label = f"{prefix}__{suffix}" if suffix else prefix
        error_summary = _extract_error_summary(resp)
        try:
            record_activity(
                session,
                activity_type="Upload",
                category=category,
                input_filename=label,
                error_summary=error_summary,
            )
        except Exception:
            logger.debug("Activity footprint skipped for %s", path, exc_info=False)
        return
