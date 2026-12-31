"""
Report Execution and Generation routes with Dynamic Rule Engine.

Provides:
- Rules Studio UI to configure, modify, test, and save report filter rules dynamically.
- Live rule preview and column discovery from uploaded source files.
- Dynamic report generation and Excel downloads.
- CDR multi-file workspace.
"""

import os
import re
import json
import math
import time
import threading
import logging
import secrets
from functools import wraps
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
import pandas as pd
from processes.payment.breakdown_processor import evaluate_excel_formula
from flask import (
    Blueprint,
    request,
    redirect,
    url_for,
    flash,
    send_file,
    render_template,
    jsonify,
    session,
    current_app,
)
from werkzeug.utils import secure_filename
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from core.audit import get_recent_audit_logs, record_audit_event
from core.config import DATA_DIR
from core.report_history import (
    record_activity,
    STATUS_SUCCESS,
    STATUS_FAILED,
)
from core.report_service import (
    resolve_rule_files as _svc_resolve_rule_files,
    resolve_rule_files_by_slot as _svc_resolve_rule_files_by_slot,
    resolve_slot_files as _svc_resolve_slot_files,
)
from core.storage import atomic_write_json
from core.source_files import SourceFileManager, SOURCE_SLOTS
from core.rule_engine import (
    RuleEngineManager,
    OPERATORS,
    canonical_operator,
    VALUE_REQUIRED_OPERATORS,
    NUMERIC_OPERATORS,
    get_rule_source_slots,
    extract_filter_msisdns,
    filter_dataframe_by_msisdns,
    match_template_and_report,
)
from core.security import sanitize_formula_value
from core.report_generators import (
    generate_prebar_null_account,
    generate_prebar_individual_billcycle,
    generate_enhancement_daily_activation_ind,
    generate_enhancement_corporate_ind,
    generate_welcome_call_corporate,
    generate_dunning_audit,
    _load_dataframe,
    prepare_numeric_dataframe,
    format_display_value,
    _safe_msisdn,
)

reports_engine_bp = Blueprint("reports_engine", __name__, url_prefix="/reports-engine")
logger = logging.getLogger(__name__)

source_manager = SourceFileManager()
rule_manager = RuleEngineManager()

OUTPUT_DIR = DATA_DIR / "generated_reports"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CDR_UPLOADS_DIR = DATA_DIR / "cdr_files"
CDR_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


def _get_timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _activity_category(action_name: str) -> Optional[str]:
    """Map a rule/action name to an activity category.

    Known CDR and Credit Limit actions map to Payment. Unknown actions return
    None instead of defaulting to IR, so an unverified category is never
    silently recorded as IR.
    """
    if action_name in ("cdr", "credit_limit"):
        return "Payment"
    return None


def _activity_type_from_endpoint(endpoint_name: str) -> str:
    """Map a Flask endpoint name to an activity type."""
    if "generate" in endpoint_name.lower():
        return "Generate"
    if "download" in endpoint_name.lower():
        return "Download"
    if "upload" in endpoint_name.lower():
        return "Upload"
    return "Generate"


_RULE_OVERRIDE_FIELDS = (
    "selected_columns",
    "override_columns",
    "custom_columns",
    "format_msisdn_880",
    "connect_database",
    "database_filter_mode",
    "extra_filters",
)


def _rule_override_error(json_body: dict) -> Optional[str]:
    """Return an error message when a request tries to override saved rule semantics at runtime."""
    body = json_body or {}
    supplied = [
        field for field in _RULE_OVERRIDE_FIELDS
        if field in request.args or field in request.form or field in body
    ]
    if supplied:
        return (
            "Runtime overrides of saved rule settings are not allowed ("
            + ", ".join(supplied)
            + "). Configure columns, custom columns, 880 formatting, database linking and "
            "filters in Rules Studio, save the rule, then download it."
        )
    return None


def _safe_output_path(filename: str, allowed_exts=(".xlsx", ".xls", ".csv", ".zip")) -> Optional[Path]:
    """Resolve a downloaded filename strictly inside OUTPUT_DIR (no traversal)."""
    raw = str(filename or "")
    clean = secure_filename(raw)
    if not clean or clean != raw:
        return None
    if Path(clean).suffix.lower() not in tuple(e.lower() for e in allowed_exts):
        return None
    try:
        base = OUTPUT_DIR.resolve()
        base.mkdir(parents=True, exist_ok=True)
        candidate = (base / clean).resolve()
        if not candidate.is_relative_to(base) or candidate.parent != base:
            return None
        return candidate
    except (OSError, ValueError):
        return None


def _safe_output_prefix(rule: dict, fallback: str) -> str:
    prefix = secure_filename(str(rule.get("output_filename_prefix") or fallback)) or secure_filename(fallback) or "report"
    return prefix[:80]


_ALLOWED_TEMPLATE_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".csv", ".tsv", ".txt"}
_ALLOWED_TEMPLATE_MODES = {"filter_only", "vlookup_merge", "matched_only"}


def _read_uploaded_template(template_file) -> Optional[pd.DataFrame]:
    """Read an uploaded template file safely; returns None when no file was sent."""
    if not template_file or not template_file.filename:
        return None
    t_ext = Path(template_file.filename).suffix.lower()
    if t_ext not in _ALLOWED_TEMPLATE_EXTENSIONS:
        raise ValueError("Unsupported template file format. Supported: .xlsx, .xls, .csv, .txt")
    try:
        if t_ext in (".xlsx", ".xls", ".xlsm"):
            return pd.read_excel(template_file, dtype=str)
        return pd.read_csv(template_file, dtype=str, sep=None, engine="python")
    except Exception as ex:
        logger.warning(f"Failed to read custom template file: {ex}")
        raise ValueError(f"Could not read template file: {ex}")


def _parse_json_list(raw) -> Optional[List[str]]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(c).strip() for c in parsed if str(c).strip()]
            if isinstance(parsed, str):
                return [c.strip() for c in parsed.split(",") if c.strip()]
        except Exception:
            return [c.strip() for c in raw.split(",") if c.strip()]
        return None
    if isinstance(raw, (list, tuple)):
        return [str(c).strip() for c in raw if str(c).strip()]
    return None

def _resolve_slot_files(slot_key: str) -> List[Path]:
    return _svc_resolve_slot_files(source_manager, slot_key)


def _resolve_slot_file(slot_key: str) -> Optional[Path]:
    paths = _resolve_slot_files(slot_key)
    return paths[0] if paths else None


def _parse_slots_arg(slot_key: str) -> List[str]:
    """Combine primary slot_key with optional ?slots=slot1,slot2 query parameter."""
    slots_param = request.args.get("slots", "").strip()
    if slots_param:
        return get_rule_source_slots({"source_slots": slots_param, "source_slot": slot_key})
    return get_rule_source_slots({"source_slot": slot_key})


def _resolve_rule_files(rule_or_slots) -> List[Path]:
    return _svc_resolve_rule_files(source_manager, rule_or_slots)


def _resolve_rule_files_by_slot(rule_or_slots) -> Dict[str, List[Path]]:
    return _svc_resolve_rule_files_by_slot(source_manager, rule_or_slots)


# ============================================================================
# REPORT RULES STUDIO & CONFIGURATION ENDPOINTS
# Protected by the central local-only + same-origin guards in web/app.py.
# ============================================================================


@reports_engine_bp.route("/api/audit-logs", methods=["GET"])
def api_get_audit_logs():
    """Return recent immutable audit events for administrators."""
    limit = request.args.get("limit", 100, type=int)
    category = (request.args.get("category") or "").strip() or None
    logs = get_recent_audit_logs(limit=limit, category=category)
    return jsonify({"success": True, "count": len(logs), "logs": logs})


@reports_engine_bp.route("/rules", methods=["GET"])
def rules_studio():
    """Rules Studio: Visual interface to view, create, edit, and test dynamic report rules."""
    rules = rule_manager.load_rules()
    slots = source_manager.get_slots()
    uploaded_keys = {
        s["key"] for s in slots if s.get("is_uploaded")
    }

    # Annotate rules with normalized source_slots and whether any source slot has an uploaded file
    for r in rules:
        slots_list = get_rule_source_slots(r)
        r["source_slots"] = slots_list
        r["source_slot"] = slots_list[0]
        r["has_source_file"] = any(
            sk in uploaded_keys
            or (sk == "prebar" and "prebar_skytech" in uploaded_keys)
            or (sk == "prebar_skytech" and "prebar" in uploaded_keys)
            for sk in slots_list
        )

    categories = sorted(list({r.get("category", "Custom") for r in rules}))
    active_rules_count = sum(1 for r in rules if r.get("is_active", True))
    disabled_rules_count = len(rules) - active_rules_count

    return render_template(
        "rules_studio.html",
        selected_team="ir",
        rules=rules,
        categories=categories,
        source_slots=SOURCE_SLOTS,
        operators=OPERATORS,
        uploaded_keys=uploaded_keys,
        active_rules_count=active_rules_count,
        disabled_rules_count=disabled_rules_count,
    )


@reports_engine_bp.route("/rules/save", methods=["POST"])
def save_rule():
    """Create or update a report rule."""
    if request.is_json:
        data = request.get_json()
    else:
        # Form submission
        data = {
            "id": request.form.get("id"),
            "title": request.form.get("title"),
            "description": request.form.get("description"),
            "category": request.form.get("category"),
            "source_slot": request.form.get("source_slot"),
            "source_slots": (
                json.loads(request.form.get("source_slots_json"))
                if request.form.get("source_slots_json")
                else (request.form.getlist("source_slots") or None)
            ),
            "output_filename_prefix": request.form.get("output_filename_prefix"),
            "filters_logic": request.form.get("filters_logic", "AND"),
            "output_columns_mode": request.form.get("output_columns_mode", "all"),
            "format_msisdn_880": request.form.get("format_msisdn_880") in ("true", "1", "on"),
            "is_active": request.form.get("is_active", "true") in ("true", "1", "on"),
            "badge": request.form.get("badge", "Custom Rule"),
            "icon": request.form.get("icon", "fa-file-lines"),
            "frequency": request.form.get("frequency", "On Demand"),
        }

        # Parse filters json or form fields
        filters_json = request.form.get("filters_json")
        if filters_json:
            try:
                data["filters"] = json.loads(filters_json)
            except Exception:
                data["filters"] = []
        else:
            data["filters"] = []

        # Parse custom columns json
        custom_cols_json = request.form.get("custom_columns_json")
        if custom_cols_json:
            try:
                data["custom_columns"] = json.loads(custom_cols_json)
            except Exception:
                data["custom_columns"] = []
        else:
            data["custom_columns"] = []

        # Parse selected columns
        selected_cols = request.form.get("selected_columns", "")
        if selected_cols:
            data["selected_columns"] = [
                c.strip() for c in selected_cols.split(",") if c.strip()
            ]

    try:
        saved = rule_manager.upsert_rule(data)
        if request.is_json:
            return jsonify({"success": True, "rule": saved})
        flash(f"Rule '{saved.get('title')}' successfully saved!", "success")
        return redirect(url_for("reports_engine.rules_studio"))
    except Exception as e:
        logger.error(f"Error saving rule: {e}")
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Failed to save rule: {e}", "danger")
        return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/toggle/<rule_id>", methods=["POST"])
def toggle_rule_status(rule_id: str):
    """Enable or disable a report rule (disabled rules are hidden from Upload & Download)."""
    rule = rule_manager.get_rule(rule_id)
    if not rule:
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404
        flash(f"Rule '{rule_id}' could not be found.", "warning")
        return redirect(url_for("reports_engine.rules_studio"))

    payload = request.get_json(silent=True)
    if payload is not None and "is_active" in payload:
        new_state = bool(payload["is_active"])
    else:
        new_state = not bool(rule.get("is_active", True))

    rule["is_active"] = new_state
    saved = rule_manager.upsert_rule(rule)

    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({
            "success": True,
            "rule_id": rule_id,
            "is_active": saved.get("is_active", new_state),
            "rule": saved,
        })

    state_label = "enabled" if new_state else "disabled"
    flash(f"Rule '{saved.get('title')}' {state_label}.", "info")
    return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/delete/<rule_id>", methods=["POST"])
def delete_rule(rule_id: str):
    """Delete a report rule."""
    if rule_manager.delete_rule(rule_id):
        record_audit_event("delete_rule", "rules_studio", rule_id, status="success")
        flash(f"Rule '{rule_id}' was removed.", "info")
    else:
        flash(f"Rule '{rule_id}' could not be found.", "warning")
    return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/duplicate/<rule_id>", methods=["GET", "POST"])
def duplicate_rule_endpoint(rule_id: str):
    """Clone an existing report rule to allow non-technical users to quickly branch variants."""
    try:
        new_rule = rule_manager.duplicate_rule(rule_id)
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({
                "success": True,
                "rule": new_rule,
                "message": f"Rule duplicated successfully as '{new_rule.get('title')}'",
            })
        flash(f"Rule duplicated successfully as '{new_rule.get('title')}'.", "success")
        return redirect(url_for("reports_engine.rules_studio", edit=new_rule["id"]))
    except Exception as e:
        logger.error(f"Error duplicating rule {rule_id}: {e}")
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Failed to duplicate rule: {e}", "danger")
        return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/reset-defaults", methods=["POST"])
def reset_default_rules():
    """Reset all rules back to system default telecom templates."""
    rule_manager.reset_to_defaults()
    record_audit_event("reset_rules", "rules_studio", "all_rules", status="success")
    flash("Report rules have been reset to factory defaults.", "success")
    return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/inspect-slot/<slot_key>", methods=["GET"])
def inspect_slot_data(slot_key: str):
    """
    Data-Driven Rule Inspector:
    Inspect uploaded file(s) across one or more slots (?slots=slot1,slot2), returning
    column profiles, sample distinct values, null counts, raw data rows, and per-slot status.
    """
    slot_list = _parse_slots_arg(slot_key)
    slot_map = _resolve_rule_files_by_slot(slot_list)
    slot_statuses = [{"slot": sk, "has_file": bool(slot_map.get(sk))} for sk in slot_list]
    missing_slots = [s["slot"] for s in slot_statuses if not s["has_file"]]
    source_paths = _resolve_rule_files(slot_list)

    if not source_paths:
        return jsonify(
            {
                "success": False,
                "slot": slot_list[0],
                "slots": slot_list,
                "slot_statuses": slot_statuses,
                "missing_slots": missing_slots,
                "message": f"No source file uploaded in slot(s) '{', '.join(slot_list)}' yet. Upload a file to inspect its columns and add rules.",
            }
        ), 404

    try:
        data = rule_manager.inspect_source_file_details(source_paths)
        return jsonify({
            "success": True,
            "slot": slot_list[0],
            "slots": slot_list,
            "slot_statuses": slot_statuses,
            "missing_slots": missing_slots,
            **data,
        })
    except Exception as e:
        logger.error(f"Error inspecting slot(s) {slot_list}: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/rules/columns/<slot_key>", methods=["GET"])
def get_slot_columns(slot_key: str):
    """Inspect and return available columns from uploaded file(s) across selected slot(s)."""
    slot_list = _parse_slots_arg(slot_key)
    source_paths = _resolve_rule_files(slot_list)
    if not source_paths:
        return jsonify(
            {
                "success": False,
                "message": f"No source file uploaded in slot(s) '{', '.join(slot_list)}' yet.",
                "columns": [],
            }
        )

    try:
        cols = rule_manager.inspect_source_columns(source_paths)
        return jsonify({"success": True, "slot": slot_list[0], "slots": slot_list, "columns": cols})
    except Exception as e:
        return jsonify({"success": False, "error": str(e), "columns": []}), 500


@reports_engine_bp.route("/rules/preview", methods=["POST"])
def preview_rule():
    """Preview a saved, active report rule against uploaded source file(s).

    Unsaved rule_data payloads are rejected. The caller must supply a
    ``rule_id`` (or ``id``) that resolves to an existing active rule; the saved
    rule definition is authoritative and runtime payloads cannot override it.
    """
    data = request.get_json(force=True) or {}
    rule_id = str(data.get("rule_id") or data.get("id") or "").strip()
    if not rule_id:
        return jsonify({
            "success": False,
            "error": "A saved rule_id is required to preview a rule. Save the rule in Rules Studio first.",
        }), 400

    rule = rule_manager.get_rule(rule_id)
    if not rule:
        return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404
    if not bool(rule.get("is_active", True)):
        return jsonify({
            "success": False,
            "error": f"Rule '{rule.get('title', rule_id)}' is disabled. Enable it in Rules Studio before previewing.",
        }), 403

    slots_list = get_rule_source_slots(rule)
    slot_file_map = _resolve_rule_files_by_slot(slots_list)

    if not any(slot_file_map.values()):
        return jsonify({
            "success": False,
            "slot": slots_list[0] if slots_list else "",
            "slots": slots_list,
            "error": f"Please upload a source file in slot(s) '{', '.join(slots_list)}' first to test this rule.",
        }), 400

    try:
        res = rule_manager.preview_rule(rule, slot_file_map, max_rows=10)
        return jsonify({"success": True, **res})
    except Exception as e:
        logger.error(f"Error previewing rule {rule_id}: {e}")
        return jsonify({"success": False, "error": str(e)}), 400


# ============================================================================
# REPORT GENERATION & DOWNLOAD ENDPOINTS
# ============================================================================

@reports_engine_bp.route("/api/rule-columns/<action_name>", methods=["GET"])
def api_rule_columns(action_name: str):
    """
    Get available schema columns and configured selected columns for a report rule.
    Used by the download dialog for 'Select specific columns only' picker.
    """
    rule = rule_manager.get_rule(action_name)
    if not rule:
        return jsonify({"success": False, "error": f"Rule '{action_name}' not found."}), 404

    slots_list = get_rule_source_slots(rule)
    slot_file_map = _resolve_rule_files_by_slot(slots_list)
    source_paths = [p for plist in slot_file_map.values() for p in plist]

    if not source_paths:
        return jsonify({
            "success": False,
            "error": f"Source file for slot(s) '{', '.join(slots_list)}' is not uploaded yet.",
            "columns": [],
            "selected_columns": [],
        }), 200

    try:
        cols = rule_manager.inspect_source_columns(source_paths)
        # Include custom columns if any
        custom_cols = [c.get("name") for c in rule.get("custom_columns", []) if c.get("name")]
        for cc in custom_cols:
            if cc not in cols:
                cols.append(cc)

        rule_selected = rule.get("selected_columns") or []
        if isinstance(rule_selected, str):
            rule_selected = [c.strip() for c in rule_selected.split(",") if c.strip()]

        return jsonify({
            "success": True,
            "rule_id": action_name,
            "rule_title": rule.get("title"),
            "columns": cols,
            "output_columns_mode": rule.get("output_columns_mode", "all"),
            "selected_columns": rule_selected,
        })
    except Exception as e:
        logger.error(f"Error inspecting columns for rule {action_name}: {e}")
        return jsonify({"success": False, "error": str(e), "columns": []}), 500


@reports_engine_bp.route("/api/template-inspect", methods=["POST"])
def api_template_inspect():
    """
    Inspect an uploaded custom Excel/CSV template and return its schema columns,
    auto-detected key column (e.g. MSISDN/Account), and preview rows for column mapping.
    """
    file = request.files.get("template_file") or request.files.get("bulk_format_file") or request.files.get("file")
    if not file or not file.filename:
        return jsonify({"success": False, "error": "No template file uploaded."}), 400

    ext = Path(file.filename).suffix.lower()
    try:
        if ext in (".xlsx", ".xls", ".xlsm"):
            df = pd.read_excel(file, nrows=50, dtype=str)
        elif ext in (".csv", ".tsv", ".txt"):
            df = pd.read_csv(file, nrows=50, dtype=str, sep=None, engine="python")
        else:
            return jsonify({"success": False, "error": "Supported template formats: .xlsx, .xls, .csv, .txt"}), 400

        cols = [str(c) for c in df.columns]
        detected_key = None
        for c in cols:
            if any(k in str(c).upper() for k in ["MSISDN", "MOBILE", "PHONE", "ACCOUNT", "NUMBER"]):
                detected_key = c
                break
        if not detected_key and cols:
            detected_key = cols[0]

        sample_rows = df.head(5).fillna("").to_dict(orient="records")
        return jsonify({
            "success": True,
            "filename": file.filename,
            "columns": cols,
            "detected_key": detected_key,
            "sample_rows": sample_rows,
        })
    except Exception as e:
        logger.error(f"Error inspecting template: {e}")
        return jsonify({"success": False, "error": str(e)}), 400


@reports_engine_bp.route("/api/generate/<action_name>", methods=["GET", "POST"])
def api_generate_report(action_name: str):
    """
    High-Speed Report Generator API.

    The saved rule is authoritative. Runtime callers may only pick execution
    options:
      - Export format (csv, zip, xlsx)
      - Custom MSISDN shortlist (filter_file or pasted_msisdns)
      - Custom Excel Template & VLOOKUP mapping (template_file, template_key,
        report_key, template_mode, merge_columns)
      - Part-by-part chunking (chunk_size)
    Attempts to override saved rule semantics (columns, custom columns, 880
    formatting, database linking, ad-hoc filters) are rejected with HTTP 400.
    Disabled rules are rejected with HTTP 403.
    """
    import time
    t0 = time.time()

    json_body = request.get_json(silent=True) or {}
    override_error = _rule_override_error(json_body)
    if override_error:
        return jsonify({"success": False, "error": override_error}), 400

    format_choice = (
        request.args.get("format")
        or request.form.get("format")
        or json_body.get("format")
        or "auto"
    )

    # Chunk size (execution option)
    chunk_size = None
    raw_chunk = (
        request.args.get("chunk_size")
        or request.form.get("chunk_size")
        or json_body.get("chunk_size")
    )
    if raw_chunk:
        try:
            val = int(raw_chunk)
            if val > 0:
                chunk_size = val
        except (ValueError, TypeError):
            chunk_size = None

    # Custom MSISDN shortlist (execution option)
    filter_file = request.files.get("filter_file") if request.files else None
    pasted_msisdns = (
        request.args.get("pasted_msisdns")
        or request.form.get("pasted_msisdns")
        or json_body.get("pasted_msisdns")
    )
    msisdn_filter = None
    if filter_file or pasted_msisdns:
        msisdn_filter = extract_filter_msisdns(file_obj=filter_file, text_content=pasted_msisdns)

    # Custom Template Upload & Column Mapping / VLOOKUP (execution option)
    template_file = request.files.get("template_file") if request.files else None
    template_key = request.args.get("template_key") or request.form.get("template_key") or json_body.get("template_key")
    report_key = request.args.get("report_key") or request.form.get("report_key") or json_body.get("report_key")
    template_mode = str(
        request.args.get("template_mode") or request.form.get("template_mode") or json_body.get("template_mode") or "filter_only"
    ).strip().lower()
    if template_mode not in _ALLOWED_TEMPLATE_MODES:
        return jsonify({
            "success": False,
            "error": f"Unsupported template_mode '{template_mode}'. Allowed: {', '.join(sorted(_ALLOWED_TEMPLATE_MODES))}.",
        }), 400
    merge_columns = _parse_json_list(
        request.args.get("merge_columns") or request.form.get("merge_columns") or json_body.get("merge_columns")
    )

    try:
        template_df = _read_uploaded_template(template_file)
    except ValueError as ex:
        return jsonify({"success": False, "error": str(ex)}), 400

    timestamp = _get_timestamp()

    rule = rule_manager.get_rule(action_name)
    if not rule:
        return jsonify({"success": False, "error": f"Rule '{action_name}' not found."}), 404
    if not bool(rule.get("is_active", True)):
        return jsonify({
            "success": False,
            "error": f"Rule '{rule.get('title', action_name)}' is disabled. Enable it in Rules Studio before downloading.",
        }), 403

    slots_list = get_rule_source_slots(rule)
    slot_file_map = _resolve_rule_files_by_slot(slots_list)
    source_paths = [p for plist in slot_file_map.values() for p in plist]

    if not source_paths:
        return jsonify({
            "success": False,
            "error": f"Source file for slot(s) '{', '.join(slots_list)}' is not uploaded yet.",
        }), 400

    prefix = _safe_output_prefix(rule, action_name)
    fmt_norm = str(format_choice or "auto").strip().lower()
    ext = ".csv" if fmt_norm == "csv" else (".zip" if fmt_norm == "zip" else ".xlsx")
    out_name = f"{prefix}_{timestamp}{ext}"
    out_path = OUTPUT_DIR / out_name

    # Record report history STARTED event
    category = _activity_category(action_name)
    activity_id = None
    if category:
        activity_id = record_activity(
            session,
            activity_type="Generate",
            category=category,
            input_filename=None,
        )

    try:
        row_count, actual_path, parts_info = rule_manager.execute_rule(
            rule,
            slot_file_map,
            out_path,
            export_format=format_choice,
            msisdn_filter=msisdn_filter,
            chunk_size=chunk_size,
            return_parts=True,
            template_df=template_df,
            template_key=template_key,
            report_key=report_key,
            template_mode=template_mode,
            merge_columns=merge_columns,
        )
        duration = time.time() - t0

        # Record report history SUCCESS event
        if category and activity_id:
            record_activity(
                session,
                activity_type="Generate",
                category=category,
                input_filename=None,
                duration_ms=int(duration * 1000),
                activity_id=activity_id,
            )

        for p in parts_info:
            p["download_url"] = url_for("reports_engine.download_generated_file", filename=p["filename"])

        download_url = url_for("reports_engine.download_generated_file", filename=actual_path.name)
        is_chunked = len(parts_info) > 1

        return jsonify({
            "success": True,
            "rule_id": action_name,
            "rule_title": rule.get("title"),
            "row_count": row_count,
            "filename": actual_path.name,
            "download_url": download_url,
            "format": actual_path.suffix.lstrip(".").lower(),
            "duration_sec": round(duration, 2),
            "is_chunked": is_chunked,
            "chunk_size": chunk_size if is_chunked else None,
            "parts_count": len(parts_info),
            "parts": parts_info,
            "message": f"Generated {row_count:,} records in {duration:.2f}s" + (f" ({len(parts_info)} parts)" if is_chunked else ""),
        })
    except PermissionError as e:
        if category and activity_id:
            record_activity(
                session,
                activity_type="Generate",
                category=category,
                input_filename=None,
                error_summary=str(e),
                activity_id=activity_id,
            )
        return jsonify({"success": False, "error": str(e)}), 403
    except ValueError as e:
        if category and activity_id:
            record_activity(
                session,
                activity_type="Generate",
                category=category,
                input_filename=None,
                error_summary=str(e),
                activity_id=activity_id,
            )
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logger.error(f"Error in api_generate_report for {action_name}: {e}")
        if category and activity_id:
            record_activity(
                session,
                activity_type="Generate",
                category=category,
                input_filename=None,
                error_summary=str(e),
                activity_id=activity_id,
            )
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/api/batch-generate", methods=["POST"])
def api_batch_generate_reports():
    """
    Generate multiple selected ACTIVE reports simultaneously and package into a single ZIP archive.

    Saved rules are authoritative: runtime overrides of rule semantics are
    rejected. Runtime execution options (format, chunking, MSISDN shortlist,
    template matching) are supported. Disabled rules are skipped.
    """
    import time
    import zipfile
    t0 = time.time()

    json_body = request.get_json(silent=True) or {}
    override_error = _rule_override_error(json_body)
    if override_error:
        return jsonify({"success": False, "error": override_error}), 400

    rule_ids = json_body.get("rule_ids") or request.form.get("rule_ids")
    if isinstance(rule_ids, str):
        try:
            rule_ids = json.loads(rule_ids)
        except Exception:
            rule_ids = [r.strip() for r in rule_ids.split(",") if r.strip()]

    if not rule_ids or not isinstance(rule_ids, (list, tuple)):
        return jsonify({"success": False, "error": "No reports selected for batch download."}), 400

    format_choice = json_body.get("format") or request.form.get("format") or "csv"

    chunk_size = None
    raw_chunk = json_body.get("chunk_size") or request.form.get("chunk_size")
    if raw_chunk:
        try:
            val = int(raw_chunk)
            if val > 0:
                chunk_size = val
        except (ValueError, TypeError):
            chunk_size = None

    pasted_msisdns = json_body.get("pasted_msisdns") or request.form.get("pasted_msisdns")
    filter_file = request.files.get("filter_file") if request.files else None
    msisdn_filter = None
    if filter_file or pasted_msisdns:
        msisdn_filter = extract_filter_msisdns(file_obj=filter_file, text_content=pasted_msisdns)

    # Bulk Template / Format Matching support (execution option)
    template_file = (request.files.get("template_file") or request.files.get("bulk_format_file")) if request.files else None
    template_key = request.args.get("template_key") or request.form.get("template_key") or json_body.get("template_key")
    report_key = request.args.get("report_key") or request.form.get("report_key") or json_body.get("report_key")
    template_mode = str(
        request.args.get("template_mode") or request.form.get("template_mode") or json_body.get("template_mode") or "filter_only"
    ).strip().lower()
    if template_mode not in _ALLOWED_TEMPLATE_MODES:
        return jsonify({
            "success": False,
            "error": f"Unsupported template_mode '{template_mode}'. Allowed: {', '.join(sorted(_ALLOWED_TEMPLATE_MODES))}.",
        }), 400
    merge_columns = _parse_json_list(
        request.args.get("merge_columns") or request.form.get("merge_columns") or json_body.get("merge_columns")
    )
    try:
        template_df = _read_uploaded_template(template_file)
    except ValueError as ex:
        return jsonify({"success": False, "error": str(ex)}), 400

    timestamp = _get_timestamp()
    batch_zip_name = f"IR_Batch_Reports_{timestamp}.zip"
    batch_zip_path = OUTPUT_DIR / batch_zip_name

    generated_reports = []
    skipped_disabled = []
    failed_reports = []
    all_generated_files = []

    for r_id in rule_ids:
        rule = rule_manager.get_rule(str(r_id))
        if not rule:
            failed_reports.append(f"{r_id}: rule not found")
            continue
        if not bool(rule.get("is_active", True)):
            skipped_disabled.append(str(rule.get("title") or r_id))
            continue
        slots_list = get_rule_source_slots(rule)
        slot_file_map = _resolve_rule_files_by_slot(slots_list)
        if not any(slot_file_map.values()):
            failed_reports.append(f"{rule.get('title') or r_id}: source file not uploaded")
            continue

        prefix = _safe_output_prefix(rule, str(r_id))
        ext = ".csv" if format_choice == "csv" else (".zip" if format_choice == "zip" else ".xlsx")
        out_name = f"{prefix}_{timestamp}_{len(generated_reports) + 1}{ext}"
        out_path = OUTPUT_DIR / out_name

        try:
            row_count, actual_path, parts_info = rule_manager.execute_rule(
                rule,
                slot_file_map,
                out_path,
                export_format=format_choice,
                msisdn_filter=msisdn_filter,
                chunk_size=chunk_size,
                return_parts=True,
                template_df=template_df.copy() if template_df is not None else None,
                template_key=template_key,
                report_key=report_key,
                template_mode=template_mode,
                merge_columns=merge_columns,
            )
            if len(parts_info) > 1:
                for p in parts_info:
                    all_generated_files.append(OUTPUT_DIR / p["filename"])
            else:
                all_generated_files.append(actual_path)

            generated_reports.append({
                "rule_id": r_id,
                "title": rule.get("title"),
                "row_count": row_count,
                "parts_count": len(parts_info),
                "filename": actual_path.name,
            })
        except PermissionError:
            skipped_disabled.append(str(rule.get("title") or r_id))
        except Exception as ex:
            logger.warning(f"Error in batch generate for {r_id}: {ex}")
            failed_reports.append(f"{rule.get('title') or r_id}: {ex}")

    if not all_generated_files:
        if skipped_disabled and not failed_reports:
            msg = (
                "Selected report(s) are disabled: "
                + ", ".join(skipped_disabled)
                + ". Enable them in Rules Studio before generating."
            )
        else:
            msg = "No reports could be generated. Check that source files are uploaded and the selected rules are enabled."
            if skipped_disabled:
                msg += " Disabled: " + ", ".join(skipped_disabled) + "."
            if failed_reports:
                msg += " Issues: " + "; ".join(failed_reports[:5]) + "."
        return jsonify({"success": False, "error": msg}), 400

    with zipfile.ZipFile(batch_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in all_generated_files:
            if f.exists():
                zf.write(f, arcname=f.name)

    duration = time.time() - t0
    download_url = url_for("reports_engine.download_generated_file", filename=batch_zip_path.name)
    response = {
        "success": True,
        "filename": batch_zip_path.name,
        "download_url": download_url,
        "total_selected": len(rule_ids),
        "generated_count": len(generated_reports),
        "reports": generated_reports,
        "duration_sec": round(duration, 2),
        "message": f"Successfully generated {len(generated_reports)} report(s) into 1 ZIP in {duration:.2f}s",
    }
    if skipped_disabled:
        response["skipped_disabled"] = skipped_disabled
        response["message"] += f" Skipped disabled: {', '.join(skipped_disabled)}."
    return jsonify(response)


@reports_engine_bp.route("/api/table/<action_name>", methods=["GET"])
def api_report_table(action_name: str):
    """
    Generate filtered report data as structured rows for instant boxed table preview
    and 1-click copy into Outlook Mail / Excel.
    """
    import time
    t0 = time.time()
    max_rows = min(max(request.args.get("max_rows", type=int) or 2000, 1), 5000)

    rule = rule_manager.get_rule(action_name)
    if not rule:
        return jsonify({"success": False, "error": f"Rule '{action_name}' not found."}), 404

    slots_list = get_rule_source_slots(rule)
    slot_file_map = _resolve_rule_files_by_slot(slots_list)
    if not any(slot_file_map.values()):
        return jsonify({
            "success": False,
            "error": f"Source file for slot(s) '{', '.join(slots_list)}' is not uploaded yet.",
        }), 400

    if not bool(rule.get("is_active", True)):
        return jsonify({
            "success": False,
            "error": f"Rule '{rule.get('title', action_name)}' is disabled. Enable it in Rules Studio before running it.",
        }), 403

    try:
        table_data = rule_manager.generate_table_data(rule, slot_file_map, max_rows=max_rows)
        duration = time.time() - t0
        return jsonify({
            "success": True,
            "rule_id": action_name,
            "rule_title": rule.get("title"),
            "duration_sec": round(duration, 2),
            **table_data,
        })
    except PermissionError as e:
        return jsonify({"success": False, "error": str(e)}), 403
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logger.error(f"Error in api_report_table for {action_name}: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/download-file/<filename>")
def download_generated_file(filename: str):
    """Serve a previously generated report file directly as attachment (path-safe)."""
    safe_path = _safe_output_path(filename, (".xlsx", ".xls", ".csv", ".zip"))
    if not safe_path or not safe_path.is_file():
        flash("Requested file does not exist or has expired.", "warning")
        return redirect(url_for("reports_engine.rules_studio"))
    return send_file(safe_path, as_attachment=True, download_name=safe_path.name)


@reports_engine_bp.route("/generate/<action_name>")
def generate_report(action_name: str):
    """
    Generate and immediately download requested report (Synchronous fallback).
    All reports are produced from saved dynamic rules; no legacy hardcoded
    report implementations are used. Supports ?format=csv|zip|xlsx|auto.
    """
    timestamp = _get_timestamp()
    format_choice = request.args.get("format", "auto")

    rule = rule_manager.get_rule(action_name)
    if not rule:
        flash(f"Unknown report generator action '{action_name}'.", "warning")
        return redirect(url_for("dashboard.dashboard", team="ir"))

    slots_list = get_rule_source_slots(rule)
    slot_file_map = _resolve_rule_files_by_slot(slots_list)

    if not any(slot_file_map.values()):
        flash(
            f"Please upload the source file for slot(s) '{', '.join(slots_list)}' first.",
            "warning",
        )
        referrer = request.referrer or ""
        if "rules" in referrer:
            return redirect(url_for("reports_engine.rules_studio"))
        return redirect(url_for("dashboard.dashboard", team="ir"))

    prefix = _safe_output_prefix(rule, action_name)
    fmt_norm = str(format_choice or "auto").strip().lower()
    ext = ".csv" if fmt_norm == "csv" else (".zip" if fmt_norm == "zip" else ".xlsx")
    out_name = f"{prefix}_{timestamp}{ext}"
    out_path = OUTPUT_DIR / out_name

    try:
        row_count, actual_path = rule_manager.execute_rule(
            rule, slot_file_map, out_path, export_format=format_choice
        )
        flash(
            f"Generated {row_count:,} records for '{rule.get('title')}'.",
            "success",
        )
        return send_file(actual_path, as_attachment=True, download_name=actual_path.name)
    except Exception as e:
        logger.error(f"Error executing rule {action_name}: {e}")
        flash(f"Failed to generate report: {e}", "danger")
        referrer = request.referrer or ""
        if "rules" in referrer:
            return redirect(url_for("reports_engine.rules_studio"))
        return redirect(url_for("dashboard.dashboard", team="ir"))


# ============================================================================
# CDR REPORT MULTI-FILE WORKSPACE
# ============================================================================

_ALLOWED_CDR_EXTENSIONS = {".csv", ".xlsx", ".xls", ".zip"}
_CDR_SEMANTIC_FIELDS = (
    "source_files",
    "source_roles",
    "joins",
    "filters",
    "filters_logic",
    "output_columns",
    "custom_columns",
    "format_msisdn_880",
    "title",
)


def _truthy(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


@reports_engine_bp.route("/cdr", methods=["GET", "POST"])
def cdr_view():
    """CDR Report Workspace: Upload CDR data and Payment receipt files, correlate, and export."""
    if request.method == "POST":
        uploaded_files = request.files.getlist("cdr_files")
        valid_files = [f for f in uploaded_files if f.filename]

        if not valid_files:
            flash("Please select at least 1-4 CDR files (.csv, .xlsx, or .zip).", "warning")
            return redirect(url_for("reports_engine.cdr_view"))

        saved_names = []
        rejected = []
        for f in valid_files:
            orig_name = Path(str(f.filename)).name
            safe_orig = secure_filename(orig_name)
            ext = Path(safe_orig).suffix.lower()
            if not safe_orig or ext not in _ALLOWED_CDR_EXTENSIONS:
                rejected.append(orig_name or "(unnamed)")
                continue
            safe_name = f"{_get_timestamp()}_{secrets.token_hex(4)}_{safe_orig}"
            try:
                base = CDR_UPLOADS_DIR.resolve()
                base.mkdir(parents=True, exist_ok=True)
                target = (base / safe_name).resolve()
                if not target.is_relative_to(base) or target.parent != base:
                    rejected.append(orig_name)
                    continue
            except (OSError, ValueError):
                rejected.append(orig_name)
                continue
            f.save(str(target))
            saved_names.append(safe_orig)

        if saved_names:
            flash(f"Uploaded {len(saved_names)} CDR file(s): {', '.join(saved_names)}.", "success")
        if rejected:
            flash(
                "Skipped invalid or unsupported file(s): "
                + ", ".join(rejected)
                + ". Allowed formats: .csv, .xlsx, .xls, .zip.",
                "warning",
            )
        if not saved_names and not rejected:
            flash("No CDR files were uploaded.", "warning")
        return redirect(url_for("reports_engine.cdr_view"))

    cdr_files = []
    if CDR_UPLOADS_DIR.exists():
        for f in sorted(CDR_UPLOADS_DIR.iterdir()):
            if not f.is_file() or f.suffix.lower() not in _ALLOWED_CDR_EXTENSIONS:
                continue
            stat = f.stat()
            size_kb = stat.st_size / 1024
            size_str = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb/1024:.1f} MB"
            cdr_files.append({
                "name": f.name,
                "size": size_str,
                "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%d %b %Y, %I:%M %p"),
            })

    return render_template("cdr_report.html", selected_team="reconciliation", cdr_files=cdr_files)


@reports_engine_bp.route("/cdr/delete/<filename>", methods=["POST"])
def cdr_delete(filename: str):
    file_path = _resolve_cdr_file(filename)
    if file_path is not None:
        try:
            file_path.unlink()
            flash(f"Removed CDR file '{file_path.name}'.", "info")
        except OSError as e:
            flash(f"Could not remove CDR file: {e}", "danger")
    else:
        flash("CDR file not found.", "warning")
    return redirect(url_for("reports_engine.cdr_view"))


# ============================================================================
# CDR EXCEL-BASED RULES SECTION
# CDR data + Payment receipt files -> single styled Excel output with Excel-like rules
# ============================================================================

CDR_RULES_FILE = DATA_DIR / "cdr_rules.json"
CDR_RULES_FILE.parent.mkdir(parents=True, exist_ok=True)

_CDR_OUTPUT_TITLE = "CDR Correlation & Audit Report"
_CDR_OUTPUT_SHEET = "CDR Report"


def _load_cdr_rules() -> List[dict]:
    if not CDR_RULES_FILE.exists():
        return []
    try:
        with open(CDR_RULES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, IOError):
        return []


def _save_cdr_rules(rules: List[dict]) -> None:
    CDR_RULES_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(CDR_RULES_FILE, rules, indent=2, ensure_ascii=False)


def _cdr_rule_next_id(rules: List[dict]) -> str:
    existing = {str(r.get("id", "")) for r in rules}
    candidate = 1
    while f"cdr_rule_{candidate}" in existing:
        candidate += 1
    return f"cdr_rule_{candidate}"


def _resolve_cdr_file(fname: str) -> Optional[Path]:
    """Resolve an uploaded CDR filename strictly inside CDR_UPLOADS_DIR."""
    if not fname:
        return None
    raw = Path(str(fname)).name
    if not raw or raw != str(fname).strip():
        # Reject any path separators or traversal segments outright.
        raw_check = str(fname)
        if "/" in raw_check or "\\" in raw_check or ".." in raw_check:
            return None
    if raw in ("", ".", ".."):
        return None
    try:
        base = CDR_UPLOADS_DIR.resolve()
    except (OSError, ValueError):
        return None
    candidates = [raw]
    safe = secure_filename(raw)
    if safe and safe != raw:
        candidates.append(safe)
    for name in candidates:
        try:
            resolved = (base / name).resolve()
            if (
                resolved.parent == base
                and resolved.is_file()
                and resolved.suffix.lower() in _ALLOWED_CDR_EXTENSIONS
            ):
                return resolved
        except (ValueError, OSError):
            continue
    return None


def _normalize_cdr_source_files(value: object) -> List[str]:
    if isinstance(value, str):
        value = [v.strip() for v in value.split(",") if v.strip()]
    names: List[str] = []
    if not isinstance(value, (list, tuple)):
        return names
    for item in value:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("file") or "").strip()
        else:
            name = str(item or "").strip()
        if not name:
            continue
        if "/" in name or "\\" in name or ".." in name:
            raise ValueError(f"Invalid CDR file reference '{name}'.")
        if name not in names:
            names.append(name)
    return names


def _cdr_parse_list(value, field_name: str) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            raise ValueError(f"{field_name} must be a JSON list.")
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list.")
    return value


def _normalize_cdr_logic(value) -> str:
    logic = str(value or "AND").strip().upper()
    if logic not in ("AND", "OR"):
        raise ValueError("filters_logic must be 'AND' or 'OR'.")
    return logic


def _normalize_cdr_filters(raw_filters, logic: str) -> List[dict]:
    raw = _cdr_parse_list(raw_filters, "filters")
    if len(raw) > 50:
        raise ValueError("Too many CDR filter conditions (maximum 50).")
    out: List[dict] = []
    for f in raw:
        if not isinstance(f, dict):
            raise ValueError("Each CDR filter condition must be an object.")
        col = str(f.get("column") or "").strip()
        if not col:
            raise ValueError("Every CDR filter condition requires a column name.")
        op = canonical_operator(f.get("operator") or "equals")
        val = "" if f.get("value") is None else str(f.get("value")).strip()
        if op in VALUE_REQUIRED_OPERATORS and val == "":
            raise ValueError(f"Filter operator '{op}' on column '{col}' requires a non-empty value.")
        if op in NUMERIC_OPERATORS:
            try:
                num = float(val)
            except (TypeError, ValueError):
                raise ValueError(
                    f"Filter operator '{op}' on column '{col}' requires a numeric value, got '{val}'."
                )
            if not math.isfinite(num):
                raise ValueError(f"Filter value for column '{col}' must be a finite number.")
        if len(val) > 500:
            raise ValueError(f"Filter value for column '{col}' is too long.")
        conj = str(f.get("conjunction") or logic).strip().upper()
        if conj not in ("AND", "OR"):
            raise ValueError("Filter conjunction must be 'AND' or 'OR'.")
        out.append({
            "column": col[:200],
            "operator": op,
            "value": val,
            "conjunction": conj,
        })
    return out


def _normalize_cdr_joins(raw_joins, source_files: List[str]) -> List[dict]:
    raw = _cdr_parse_list(raw_joins, "joins")
    if len(raw) > 10:
        raise ValueError("Too many joins (maximum 10).")
    out: List[dict] = []
    base_file = ""
    for j in raw:
        if not isinstance(j, dict):
            raise ValueError("Each join definition must be an object.")
        left_file = str(j.get("left_file") or "").strip()
        right_file = str(j.get("right_file") or "").strip()
        left_col = str(j.get("left_column") or "").strip()
        right_col = str(j.get("right_column") or "").strip()
        how = str(j.get("how") or "left").strip().lower()
        if how not in ("left", "inner", "outer"):
            raise ValueError("Join type must be one of: left, inner, outer.")
        if not right_file or not left_col or not right_col:
            raise ValueError("Each join requires right_file, left_column and right_column.")
        if source_files:
            if right_file not in source_files:
                raise ValueError(f"Join right_file '{right_file}' is not one of the selected source files.")
            if left_file and left_file not in source_files:
                raise ValueError(f"Join left_file '{left_file}' is not one of the selected source files.")
        if left_file and left_file == right_file:
            raise ValueError(f"Join cannot use '{right_file}' on both sides.")
        if not base_file:
            base_file = left_file or (source_files[0] if source_files else "")
        out.append({
            "left_file": left_file,
            "left_column": left_col[:200],
            "how": how,
            "right_file": right_file,
            "right_column": right_col[:200],
        })

    # Validate join order / cycles: each right file can only be joined once, and
    # a join's left side must already be part of the accumulated result.
    available = {base_file} if base_file else set()
    for j in out:
        left = j["left_file"] or base_file
        right = j["right_file"]
        if base_file and left not in available:
            raise ValueError(
                f"Join left file '{left}' is not available yet. Joins must build on the base file or a previously joined file."
            )
        if right in available:
            raise ValueError(f"Join on '{right}' would create a cycle or duplicate join.")
        available.add(right)
    return out


def _normalize_cdr_custom_columns(raw_custom) -> List[dict]:
    raw = _cdr_parse_list(raw_custom, "custom_columns")
    if len(raw) > 50:
        raise ValueError("Too many custom columns (maximum 50).")
    out: List[dict] = []
    for cc in raw:
        if not isinstance(cc, dict):
            raise ValueError("Each custom column must be an object.")
        name = str(cc.get("name") or "").strip()
        if not name:
            raise ValueError("Each custom column requires a name.")
        raw_expr = cc.get("formula") if "formula" in cc else cc.get("value")
        if isinstance(raw_expr, (dict, list)):
            raise ValueError(f"Custom column '{name}' formula/value must be text.")
        expression = "" if raw_expr is None else str(raw_expr).strip()
        if not expression:
            raise ValueError(f"Custom column '{name}' requires a formula or value.")
        if len(expression) > 2000:
            raise ValueError(f"Custom column '{name}' formula/value is too long.")
        out.append({"name": name[:200], "formula": expression})
    return out


def _normalize_cdr_output_columns(raw_output) -> List[str]:
    if isinstance(raw_output, str):
        raw_output = [c.strip() for c in raw_output.split(",") if c.strip()]
    raw = _cdr_parse_list(raw_output, "output_columns")
    out: List[str] = []
    for c in raw:
        name = str(c or "").strip()
        if name and name not in out:
            out.append(name[:200])
    if len(out) > 100:
        raise ValueError("Too many output columns (maximum 100).")
    return out


def _validate_cdr_payload(data: dict, *, require_sources: bool = True) -> dict:
    """Validate and normalize a CDR rule/request payload; raises ValueError on invalid input."""
    if not isinstance(data, dict):
        raise ValueError("Request payload must be a JSON object.")
    sources = _normalize_cdr_source_files(data.get("source_files") or [])
    if require_sources and not sources:
        raise ValueError("Select at least one CDR source file.")
    logic = _normalize_cdr_logic(data.get("filters_logic"))
    filters = _normalize_cdr_filters(data.get("filters"), logic)
    joins = _normalize_cdr_joins(data.get("joins"), sources)
    custom_columns = _normalize_cdr_custom_columns(data.get("custom_columns"))
    output_columns = _normalize_cdr_output_columns(data.get("output_columns"))
    raw_roles = data.get("source_roles") or {}
    source_roles: Dict[str, str] = {}
    if isinstance(raw_roles, dict):
        for k, v in raw_roles.items():
            ks = str(k or "").strip()
            if ks:
                source_roles[ks[:200]] = str(v or "").strip()[:100]
    title = str(data.get("title") or "CDR Report Rule").strip()[:200] or "CDR Report Rule"
    description = str(data.get("description") or "").strip()[:1000]
    return {
        "title": title,
        "description": description,
        "source_files": sources,
        "source_roles": source_roles,
        "joins": joins,
        "filters_logic": logic,
        "filters": filters,
        "output_columns": output_columns,
        "custom_columns": custom_columns,
        "format_msisdn_880": _truthy(data.get("format_msisdn_880"), False),
    }


def _apply_cdr_joins(paths: List[Path], joins: List[dict]) -> pd.DataFrame:
    if not paths:
        raise ValueError("No CDR source files were provided.")
    if not joins:
        frames = []
        for path in paths:
            frame = _read_cdr_file(path)
            frame.insert(0, "_Source_File", path.name)
            frames.append(frame)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    frames = {path.name: _read_cdr_file(path) for path in paths}
    base_name = str(joins[0].get("left_file") or "").strip() or paths[0].name
    if base_name not in frames:
        raise ValueError(f"Join base file '{base_name}' was not found among the CDR source files.")
    result = frames[base_name].copy()
    result.insert(0, "_Source_File", base_name)
    joined_files = {base_name}

    for join in joins:
        left_file = str(join.get("left_file") or "").strip()
        right_file = str(join.get("right_file") or "").strip()
        left_col = str(join.get("left_column") or "").strip()
        right_col = str(join.get("right_column") or "").strip()
        if not right_file or right_file not in frames:
            raise ValueError(f"Join right_file '{right_file}' was not found among the CDR source files.")
        if left_file and left_file not in frames:
            raise ValueError(f"Join left_file '{left_file}' was not found among the CDR source files.")
        if right_file in joined_files or right_file == base_name:
            raise ValueError(f"Join on '{right_file}' would create a cycle or duplicate join.")
        if left_file and left_file != base_name and left_file not in joined_files:
            raise ValueError(
                f"Join left_file '{left_file}' is not part of the accumulated result yet."
            )
        if not left_col or left_col not in result.columns:
            raise ValueError(
                f"Join left column '{left_col}' was not found in the accumulated CDR result. "
                f"Available columns: {', '.join(str(c) for c in list(result.columns)[:30])}."
            )
        right = frames[right_file].copy()
        if right_col not in right.columns:
            raise ValueError(
                f"Join right column '{right_col}' was not found in '{right_file}'. "
                f"Available columns: {', '.join(str(c) for c in list(right.columns)[:30])}."
            )
        how = str(join.get("how") or "left").strip().lower()
        if how not in ("left", "inner", "outer"):
            raise ValueError("Join type must be one of: left, inner, outer.")
        right = right.add_prefix(f"{right_file}::")
        right_join_col = f"{right_file}::{right_col}"
        right.rename(columns={right_join_col: right_col}, inplace=True)
        result = result.merge(
            right,
            how=how,
            left_on=left_col,
            right_on=right_col,
            suffixes=("", f"::{right_file}"),
            sort=False,
        )
        joined_files.add(right_file)
    return result


def _read_cdr_file(file_path: Path) -> pd.DataFrame:
    ext = file_path.suffix.lower()
    if ext == ".zip":
        df = _load_dataframe(file_path)
    elif ext == ".csv":
        try:
            df = pd.read_csv(file_path, dtype=str, low_memory=False)
        except UnicodeDecodeError:
            df = pd.read_csv(file_path, dtype=str, low_memory=False, encoding="latin1")
    elif ext in (".xlsx", ".xls"):
        df = pd.read_excel(file_path, dtype=str)
    else:
        raise ValueError(f"Unsupported CDR file format: {ext}")
    return df.fillna("").astype(str)


def _eval_cdr_operator(series: pd.Series, op: str, val: str) -> pd.Series:
    op = canonical_operator(op)
    s = series.fillna("").astype(str).str.strip()
    valid = s != ""
    str_val = "" if val is None else str(val).strip()

    if op == "equals":
        return (s == str_val) & valid
    if op == "not_equals":
        return (s != str_val) & valid
    if op == "contains":
        return s.str.contains(str_val, case=False, na=False, regex=False) & valid
    if op == "not_contains":
        return (~s.str.contains(str_val, case=False, na=False, regex=False)) & valid
    if op == "starts_with":
        return s.str.startswith(str_val, na=False) & valid
    if op == "ends_with":
        return s.str.endswith(str_val, na=False) & valid
    if op == "not_ends_with":
        return (~s.str.endswith(str_val, na=False)) & valid
    if op == "is_null":
        return ~valid
    if op == "is_not_null":
        return valid
    if op in ("in_list", "not_in_list"):
        opts = {o.strip() for o in str_val.split(",") if o.strip()}
        matched = s.isin(opts) & valid
        return (~matched & valid) if op == "not_in_list" else matched

    minfo = pd.to_numeric(s, errors="coerce")
    try:
        nval = float(str_val)
    except (TypeError, ValueError):
        raise ValueError(f"Filter operator '{op}' requires a numeric value, got '{str_val}'.")
    if not math.isfinite(nval):
        raise ValueError(f"Filter operator '{op}' requires a finite numeric value.")
    not_nan = minfo.notna()
    if op == "greater_than":
        return (minfo > nval) & not_nan
    if op == "greater_equal":
        return (minfo >= nval) & not_nan
    if op == "less_than":
        return (minfo < nval) & not_nan
    if op == "less_equal":
        return (minfo <= nval) & not_nan
    raise ValueError(f"Unsupported filter operator '{op}'.")


def _apply_cdr_filters(df: pd.DataFrame, filters: List[dict], logic: str) -> pd.DataFrame:
    if not filters:
        return df
    logic = _normalize_cdr_logic(logic)
    masks: List[pd.Series] = []
    conns: List[str] = []
    for idx, cond in enumerate(filters):
        if not isinstance(cond, dict):
            raise ValueError("Each CDR filter condition must be an object.")
        col = str(cond.get("column") or "").strip()
        if not col or col not in df.columns:
            raise ValueError(
                f"Filter column '{col or '(empty)'}' was not found in the CDR data. "
                f"Available columns: {', '.join(str(c) for c in list(df.columns)[:30])}."
            )
        op = canonical_operator(cond.get("operator") or "equals")
        val = "" if cond.get("value") is None else str(cond.get("value")).strip()
        if op in VALUE_REQUIRED_OPERATORS and val == "":
            raise ValueError(f"Filter operator '{op}' on column '{col}' requires a non-empty value.")
        if idx == 0:
            conns.append("AND")
        else:
            conj = str(cond.get("conjunction") or logic).strip().upper()
            if conj not in ("AND", "OR"):
                raise ValueError("Filter conjunction must be 'AND' or 'OR'.")
            conns.append(conj)
        masks.append(_eval_cdr_operator(df[col], op, val).fillna(False))

    # Standard boolean precedence: AND binds tighter than OR.
    blocks: List[pd.Series] = []
    current = masks[0]
    for i in range(1, len(masks)):
        if conns[i] == "AND":
            current = current & masks[i]
        else:
            blocks.append(current)
            current = masks[i]
    blocks.append(current)

    final_mask = blocks[0]
    for b in blocks[1:]:
        final_mask = final_mask | b
    return df[final_mask.fillna(False)].copy()


def _cdr_formula_key(name: object) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in str(name or "").strip().upper()).strip("_")


def _apply_cdr_custom_columns(df: pd.DataFrame, custom_columns: List[dict]) -> pd.DataFrame:
    """Apply fixed values or Excel-style formulas to CDR output rows."""
    result = df.copy()
    for custom in custom_columns or []:
        if not isinstance(custom, dict):
            continue
        name = str(custom.get("name") or "").strip()
        expression = str(custom.get("formula") if "formula" in custom else custom.get("value") or "").strip()
        if not name:
            continue
        if not expression:
            continue
        if expression.startswith("="):
            values = []
            for _, row in result.iterrows():
                context: Dict[str, str] = {}
                for col_name, raw_value in row.items():
                    value = "" if pd.isna(raw_value) else str(raw_value)
                    context[str(col_name)] = value
                    context[_cdr_formula_key(col_name)] = value
                for excel_col, col_name in zip(
                    ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N"],
                    result.columns,
                ):
                    raw_value = row.get(col_name, "")
                    context[excel_col] = "" if pd.isna(raw_value) else str(raw_value)
                values.append(evaluate_excel_formula(expression, context, {}))
            result[name] = values
        else:
            result[name] = expression
    return result


_CDR_MSISDN_EXACT = (
    "MSISDN",
    "MSISDN_NO",
    "MOBILE_NO",
    "MOBILE",
    "PHONE_NO",
    "PHONE",
    "SUBSCRIBER_NO",
    "SUBSCRIBER_NUMBER",
    "MOBILE_NUMBER",
    "PHONE_NUMBER",
    "MSISDN_NUMBER",
)


def _looks_like_msisdn(value: object) -> bool:
    digits = re.sub(r"[^\d]", "", str(value or "").strip())
    if len(digits) == 13 and digits.startswith("8801"):
        return True
    if len(digits) == 11 and digits.startswith("01"):
        return True
    if len(digits) == 10 and digits.startswith("1"):
        return True
    return False


def _detect_cdr_msisdn_column(df: pd.DataFrame) -> Optional[str]:
    upper = {str(c).strip().upper(): c for c in df.columns}
    for name in _CDR_MSISDN_EXACT:
        if name in upper:
            return upper[name]
    candidates = []
    for key, original in upper.items():
        norm = re.sub(r"[^A-Z0-9]", "", key)
        if any(tok in norm for tok in ("MSISDN", "MOBILE", "PHONE", "SUBSCRIBER")):
            candidates.append(original)
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        def _score(col: str) -> float:
            vals = df[col].dropna().astype(str).head(500)
            if vals.empty:
                return 0.0
            return sum(1 for v in vals if _looks_like_msisdn(v)) / len(vals)

        scores = {c: _score(c) for c in candidates}
        ranked = sorted(candidates, key=lambda c: (scores[c], -list(df.columns).index(c)), reverse=True)
        if scores[ranked[0]] > scores[ranked[1]]:
            return ranked[0]
        raise ValueError(
            "Multiple phone-like columns were found ("
            + ", ".join(ranked)
            + "). Rename the MSISDN column to 'MSISDN' to apply 880 formatting unambiguously."
        )
    return None


def _format_cdr_msisdn(df: pd.DataFrame) -> pd.DataFrame:
    col = _detect_cdr_msisdn_column(df)
    if not col:
        raise ValueError(
            "No MSISDN column was found for 880 formatting. Rename the phone number column to "
            "'MSISDN' (or disable 880 formatting for this rule) and try again."
        )
    df = df.copy()
    df[col] = df[col].apply(_safe_msisdn)
    return df[df[col] != ""].copy()


def write_cdr_excel(df: pd.DataFrame, output_path: Path, rule_title: str = _CDR_OUTPUT_TITLE) -> Path:
    """Write a single, real Excel file (.xlsx) with styled header, title block,
    frozen pane, numeric-safe MSISDN cells, and auto-sized columns."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    numeric_df = prepare_numeric_dataframe(df.copy())

    with pd.ExcelWriter(str(output_path), engine="openpyxl") as writer:
        numeric_df.to_excel(writer, sheet_name=_CDR_OUTPUT_SHEET, index=False, startrow=2)
        ws = writer.sheets[_CDR_OUTPUT_SHEET]

        # Title block (row 1)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(numeric_df.columns))
        title_cell = ws.cell(row=1, column=1, value=_CDR_OUTPUT_TITLE)
        title_cell.font = Font(name="Calibri", size=14, bold=True, color="1F3864")
        title_cell.alignment = Alignment(horizontal="left", vertical="center")

        # Subtitle / metadata (row 2)
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(numeric_df.columns))
        safe_rule_title = sanitize_formula_value(str(rule_title or ""))
        sub_cell = ws.cell(
            row=2,
            column=1,
            value=f"Generated: {datetime.now().strftime('%d %b %Y, %I:%M %p')}  |  Records: {len(numeric_df):,}  |  Rule: {safe_rule_title}",
        )
        sub_cell.font = Font(name="Calibri", size=9, italic=True, color="595959")
        sub_cell.alignment = Alignment(horizontal="left", vertical="center")

        # Header row is now row 3
        header_row = 3
        thin = Side(style="thin", color="BFBFBF")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        header_fill = PatternFill("solid", fgColor="1F3864")
        header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        data_font = Font(name="Calibri", size=10)
        alt_fill = PatternFill("solid", fgColor="F2F2F2")

        col_count = len(numeric_df.columns)
        for col_idx in range(1, col_count + 1):
            cell = ws.cell(row=header_row, column=col_idx)
            if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "-", "@")):
                cell.value = sanitize_formula_value(cell.value)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border

        max_row = ws.max_row or header_row
        for row in ws.iter_rows(min_row=header_row + 1, max_row=max_row, min_col=1, max_col=col_count):
            for cell in row:
                cell.border = border
                cell.font = data_font
                val = cell.value
                if isinstance(val, int) and not isinstance(val, bool):
                    cell.number_format = "0"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif isinstance(val, float):
                    cell.number_format = "General"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                    if isinstance(val, str) and val.startswith(("=", "+", "-", "@")):
                        cell.value = sanitize_formula_value(val)
            # Alternate row shading for readability (Excel-like)
            if (row[0].row - header_row) % 2 == 0:
                for cell in row:
                    if cell.fill.fill_type is None or cell.fill.fgColor.rgb in (None, "00000000"):
                        cell.fill = alt_fill

        # Freeze panes below header
        ws.freeze_panes = f"A{header_row + 1}"

        # Auto column widths
        sample_df = numeric_df.head(300)
        for col_idx, col_name in enumerate(numeric_df.columns, start=1):
            s = sample_df[col_name].dropna().map(lambda v: str(format_display_value(v)[0]))
            max_val_len = int(s.str.len().max()) if not s.empty else 0
            col_width = min(max(max(max_val_len, len(str(col_name))) + 2, 10), 60)
            ws.column_dimensions[get_column_letter(col_idx)].width = col_width

        ws.sheet_view.showGridLines = True

    return output_path


# ---------------------------------------------------------------------------
# CDR Rules API endpoints
# ---------------------------------------------------------------------------

@reports_engine_bp.route("/cdr/rules", methods=["GET"])
def cdr_list_rules():
    """List saved CDR report rules."""
    rules = _load_cdr_rules()
    # Normalize for UI
    for r in rules:
        r.setdefault("source_files", [])
        r.setdefault("source_roles", {})
        r.setdefault("joins", [])
        r.setdefault("filters", [])
        r.setdefault("filters_logic", "AND")
        r.setdefault("output_columns", [])
        r.setdefault("custom_columns", [])
        r.setdefault("format_msisdn_880", False)
        r.setdefault("is_active", True)
    return jsonify({"success": True, "rules": rules, "count": len(rules)})


@reports_engine_bp.route("/cdr/rules/save", methods=["POST"])
def cdr_save_rule():
    """Create or update a CDR report rule (validated, Excel-based filter definition)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400

    try:
        normalized = _validate_cdr_payload(data, require_sources=True)
        missing_sources = [fn for fn in normalized["source_files"] if _resolve_cdr_file(fn) is None]
        if missing_sources:
            raise ValueError(
                "CDR source file(s) not found: " + ", ".join(missing_sources) + ". Upload them before saving the rule."
            )
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400

    rules = _load_cdr_rules()
    now_iso = datetime.now().isoformat()
    rule_id = data.get("id")

    if rule_id:
        for idx, existing in enumerate(rules):
            if existing.get("id") == rule_id:
                updated = {
                    "id": rule_id,
                    "title": normalized["title"],
                    "description": normalized["description"],
                    "source_files": normalized["source_files"],
                    "source_roles": normalized["source_roles"] or existing.get("source_roles") or {},
                    "joins": normalized["joins"],
                    "filters_logic": normalized["filters_logic"],
                    "filters": normalized["filters"],
                    "output_columns": normalized["output_columns"],
                    "custom_columns": normalized["custom_columns"],
                    "format_msisdn_880": normalized["format_msisdn_880"],
                    "is_active": _truthy(data.get("is_active"), bool(existing.get("is_active", True))),
                    "updated_at": now_iso,
                    "created_at": existing.get("created_at", now_iso),
                }
                rules[idx] = updated
                _save_cdr_rules(rules)
                return jsonify({"success": True, "rule": updated})
        return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404

    new_id = _cdr_rule_next_id(rules)
    new_rule = {
        "id": new_id,
        "title": normalized["title"],
        "description": normalized["description"],
        "source_files": normalized["source_files"],
        "source_roles": normalized["source_roles"],
        "joins": normalized["joins"],
        "filters_logic": normalized["filters_logic"],
        "filters": normalized["filters"],
        "output_columns": normalized["output_columns"],
        "custom_columns": normalized["custom_columns"],
        "format_msisdn_880": normalized["format_msisdn_880"],
        "is_active": _truthy(data.get("is_active"), True),
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    rules.append(new_rule)
    _save_cdr_rules(rules)
    return jsonify({"success": True, "rule": new_rule})


@reports_engine_bp.route("/cdr/rules/<rule_id>", methods=["GET"])
def cdr_get_rule(rule_id: str):
    rules = _load_cdr_rules()
    rule = next((r for r in rules if r.get("id") == rule_id), None)
    if not rule:
        return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404
    return jsonify({"success": True, "rule": rule})


@reports_engine_bp.route("/cdr/rules/delete/<rule_id>", methods=["POST"])
def cdr_delete_rule(rule_id: str):
    rules = _load_cdr_rules()
    filtered = [r for r in rules if r.get("id") != rule_id]
    if len(filtered) == len(rules):
        return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404
    _save_cdr_rules(filtered)
    record_audit_event("delete_rule", "cdr_rules", rule_id, status="success")
    return jsonify({"success": True, "message": f"Rule '{rule_id}' deleted."})


@reports_engine_bp.route("/cdr/rules/columns", methods=["GET"])
def cdr_rule_columns():
    """Return combined columns across selected CDR source files for rule building."""
    files_param = request.args.get("files", "").strip()
    try:
        file_names = _normalize_cdr_source_files(
            [f.strip() for f in files_param.split(",") if f.strip()] if files_param else []
        )
    except ValueError as e:
        return jsonify({"success": False, "error": str(e), "columns": []}), 400
    paths = []
    missing = []
    for fn in file_names:
        p = _resolve_cdr_file(fn)
        if p:
            paths.append(p)
        else:
            missing.append(fn)
    if missing:
        return jsonify({
            "success": False,
            "error": "CDR source file(s) not found: " + ", ".join(missing),
            "columns": [],
        }), 400
    if not paths:
        return jsonify({"success": False, "error": "No valid CDR source files selected.", "columns": []}), 400
    try:
        dfs = [_read_cdr_file(p) for p in paths]
        combined = pd.concat(dfs, ignore_index=True) if len(dfs) > 1 else dfs[0]
        columns = [str(c) for c in combined.columns]
        return jsonify({"success": True, "columns": columns, "files": [p.name for p in paths]})
    except Exception as e:
        logger.error(f"Error reading CDR columns: {e}")
        return jsonify({"success": False, "error": str(e), "columns": []}), 500


def _resolve_cdr_paths(source_files: List[str]):
    paths, missing = [], []
    for fn in source_files:
        p = _resolve_cdr_file(fn)
        if p:
            paths.append(p)
        else:
            missing.append(fn)
    return paths, missing


@reports_engine_bp.route("/cdr/rules/preview", methods=["POST"])
def cdr_preview_rule():
    """Preview a saved, active CDR rule (Excel-like grid sample) before generating output.

    Unsaved rule payloads are rejected. A valid saved ``rule_id`` is required;
    the saved rule definition is authoritative.
    """
    data = request.get_json(silent=True) or {}
    rule_id = str(data.get("rule_id") or data.get("id") or "").strip()
    if not rule_id:
        return jsonify({
            "success": False,
            "error": "A saved rule_id is required to preview a CDR rule. Save the rule first.",
        }), 400
    rules = _load_cdr_rules()
    rule = next((r for r in rules if r.get("id") == rule_id), None)
    if not rule:
        return jsonify({"success": False, "error": f"CDR rule '{rule_id}' not found."}), 404
    if not bool(rule.get("is_active", True)):
        return jsonify({
            "success": False,
            "error": f"CDR rule '{rule.get('title', rule_id)}' is disabled. Enable it before previewing.",
        }), 403
    try:
        normalized = _validate_cdr_payload(rule, require_sources=True)
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400

    paths, missing = _resolve_cdr_paths(normalized["source_files"])
    if missing:
        return jsonify({
            "success": False,
            "error": "CDR source file(s) not found: " + ", ".join(missing),
        }), 400
    try:
        df = _apply_cdr_joins(paths, normalized["joins"])
        df = _apply_cdr_filters(df, normalized["filters"], normalized["filters_logic"])
        df = _apply_cdr_custom_columns(df, normalized["custom_columns"])
        if normalized["format_msisdn_880"]:
            df = _format_cdr_msisdn(df)
        if normalized["output_columns"]:
            missing_cols = [c for c in normalized["output_columns"] if c not in df.columns]
            if missing_cols:
                raise ValueError(
                    "Output column(s) not found in the CDR result: " + ", ".join(missing_cols)
                )
            df = df[normalized["output_columns"]]
        raw_max = data.get("max_rows") if isinstance(data, dict) else None
        try:
            max_rows = int(raw_max or 20)
        except (TypeError, ValueError):
            max_rows = 20
        max_rows = min(max(max_rows, 1), 200)
        subset = df.head(max_rows)
        columns = [str(c) for c in subset.columns]
        rows = subset.fillna("").astype(str).to_dict(orient="records")
        return jsonify({
            "success": True,
            "total_rows": int(len(df)),
            "returned_rows": len(rows),
            "columns": columns,
            "rows": rows,
            "files": [p.name for p in paths],
        })
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logger.error(f"Error previewing CDR rule {rule_id}: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/cdr/generate", methods=["POST"])
def cdr_generate():
    """Generate ONE styled Excel output file from CDR data and Payment receipt inputs.

    A valid saved ``rule_id`` is required. Ad-hoc (unsaved) rule payloads are
    rejected; the saved rule is authoritative and runtime payload overrides are
    refused. Disabled rules are refused.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400
    rule_id = data.get("rule_id")
    if not rule_id:
        return jsonify({
            "success": False,
            "error": "A saved rule_id is required to generate a CDR report. Save the rule first.",
        }), 400
    rules = _load_cdr_rules()
    rule = next((r for r in rules if r.get("id") == rule_id), None)
    if not rule:
        return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404
    if not bool(rule.get("is_active", True)):
        return jsonify({
            "success": False,
            "error": f"CDR rule '{rule.get('title', rule_id)}' is disabled. Enable it before generating.",
        }), 403
    supplied = [
        field for field in _CDR_SEMANTIC_FIELDS
        if field in data and data.get(field) not in (None, "", [], {})
    ]
    if supplied:
        return jsonify({
            "success": False,
            "error": "Runtime overrides of saved CDR rule settings are not allowed ("
            + ", ".join(supplied)
            + "). Edit and save the rule, then generate using rule_id only.",
        }), 400
    try:
        normalized = _validate_cdr_payload(rule, require_sources=True)
    except ValueError as e:
        return jsonify({"success": False, "error": f"Saved CDR rule is invalid: {e}"}), 400
    title = str(rule.get("title") or _CDR_OUTPUT_TITLE)

    paths, missing = _resolve_cdr_paths(normalized["source_files"])
    if missing:
        return jsonify({
            "success": False,
            "error": "CDR source file(s) not found: " + ", ".join(missing),
        }), 400

    try:
        df = _apply_cdr_joins(paths, normalized["joins"])
        df = _apply_cdr_filters(df, normalized["filters"], normalized["filters_logic"])
        df = _apply_cdr_custom_columns(df, normalized["custom_columns"])
        if normalized["format_msisdn_880"]:
            df = _format_cdr_msisdn(df)
        if normalized["output_columns"]:
            missing_cols = [c for c in normalized["output_columns"] if c not in df.columns]
            if missing_cols:
                raise ValueError(
                    "Output column(s) not found in the CDR result: " + ", ".join(missing_cols)
                )
            df = df[normalized["output_columns"]]

        timestamp = _get_timestamp()
        safe_title = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in title)[:80].strip("_") or "CDR_Report"
        out_name = f"{safe_title}_{timestamp}.xlsx"
        out_path = OUTPUT_DIR / out_name

        # Record report history STARTED event
        cdr_activity_id = record_activity(
            session,
            activity_type="Generate",
            category="Payment",
            input_filename=None,
        )

        write_cdr_excel(df, out_path, rule_title=title)

        # Record report history SUCCESS event
        record_activity(
            session,
            activity_type="Generate",
            category="Payment",
            input_filename=None,
            duration_ms=int(duration * 1000),
            activity_id=cdr_activity_id,
        )

        download_url = url_for("reports_engine.cdr_download_generated_file", filename=out_name)
        return jsonify({
            "success": True,
            "rule_id": rule_id,
            "filename": out_name,
            "download_url": download_url,
            "row_count": int(len(df)),
            "input_files": [p.name for p in paths],
            "message": f"Generated {len(df):,} records into 1 Excel file from {len(paths)} CDR input file(s).",
        })
    except PermissionError as e:
        record_activity(
            session,
            activity_type="Generate",
            category="Payment",
            input_filename=None,
            error_summary=str(e),
            activity_id=cdr_activity_id,
        )
        return jsonify({"success": False, "error": str(e)}), 403
    except ValueError as e:
        record_activity(
            session,
            activity_type="Generate",
            category="Payment",
            input_filename=None,
            error_summary=str(e),
            activity_id=cdr_activity_id,
        )
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logger.error(f"Error generating CDR report: {e}")
        record_activity(
            session,
            activity_type="Generate",
            category="Payment",
            input_filename=None,
            error_summary=str(e),
            activity_id=cdr_activity_id,
        )
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/cdr/download/<filename>")
def cdr_download_generated_file(filename: str):
    """Serve a generated CDR Excel output file as attachment (path-safe)."""
    safe_path = _safe_output_path(filename, (".xlsx",))
    if not safe_path or not safe_path.is_file():
        flash("Requested CDR report file does not exist or has expired.", "warning")
        return redirect(url_for("reports_engine.cdr_view"))
    return send_file(safe_path, as_attachment=True, download_name=safe_path.name)
