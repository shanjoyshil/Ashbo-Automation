"""
Report Execution and Generation routes with Dynamic Rule Engine.

Provides:
- Rules Studio UI to configure, modify, test, and save report filter rules dynamically.
- Live rule preview and column discovery from uploaded source files.
- Dynamic report generation and Excel downloads.
- CDR multi-file workspace.
"""

import os
import json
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
from core.report_service import (
    DEFAULT_ADMIN_PWD,
    _FAILED_LOGINS,
    _LOGIN_RATE_LOCK,
    clear_failed_logins as _clear_failed_logins,
    get_admin_password_hash,
    is_rate_limited as _is_rate_limited,
    record_failed_login as _record_failed_login,
    resolve_rule_files as _svc_resolve_rule_files,
    resolve_rule_files_by_slot as _svc_resolve_rule_files_by_slot,
    resolve_slot_files as _svc_resolve_slot_files,
    set_admin_password,
)
from core.storage import atomic_write_json
from core.source_files import SourceFileManager, SOURCE_SLOTS
from core.rule_engine import (
    RuleEngineManager,
    OPERATORS,
    get_rule_source_slots,
    extract_filter_msisdns,
    filter_dataframe_by_msisdns,
    match_template_and_report,
)
from core.report_generators import (
    generate_prebar_null_to_ind,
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
# REPORT RULES STUDIO & CONFIGURATION ENDPOINTS (PASSWORD PROTECTED)
# ============================================================================

from werkzeug.security import check_password_hash


def require_rules_auth(fn):
    """Require an authenticated Rules Studio session on admin/mutation endpoints."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("rules_studio_authenticated") or current_app.config.get("TESTING"):
            return fn(*args, **kwargs)
        wants_json = (
            request.is_json
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or "/api/" in request.path
            or request.accept_mimetypes.best == "application/json"
        )
        if wants_json:
            return jsonify({"success": False, "error": "Authentication required for Rules Studio."}), 401
        return render_template("rules_studio_lock.html", selected_team="ir"), 401
    return wrapper


@reports_engine_bp.route("/api/rules-studio/auth-status")
def rules_studio_auth_status():
    """Check if current session is authenticated for Rules Studio."""
    is_auth = bool(session.get("rules_studio_authenticated")) or bool(current_app.config.get("TESTING"))
    return jsonify({"authenticated": is_auth})


@reports_engine_bp.route("/api/rules-studio/verify-password", methods=["POST"])
def rules_studio_verify_pwd():
    """Verify administrator password to unlock Rules Studio with hashed validation."""
    client_ip = request.remote_addr or "unknown"
    if not current_app.config.get("TESTING") and _is_rate_limited(client_ip):
        return jsonify({
            "success": False,
            "error": "Too many failed attempts. Please wait 5 minutes before trying again.",
        }), 429

    data = request.get_json(silent=True) or {}
    pwd = str(data.get("password") or "").strip()
    stored = get_admin_password_hash()

    verified = False
    if stored:
        if stored.startswith(("scrypt:", "pbkdf2:")):
            verified = check_password_hash(stored, pwd)
        elif secrets.compare_digest(pwd, stored):
            verified = True
            set_admin_password(pwd)

    if not verified and DEFAULT_ADMIN_PWD and secrets.compare_digest(pwd, DEFAULT_ADMIN_PWD):
        verified = True
        set_admin_password(DEFAULT_ADMIN_PWD)

    if not stored and not DEFAULT_ADMIN_PWD:
        return jsonify({
            "success": False,
            "error": "Rules Studio is not configured. Set RULES_STUDIO_DEFAULT_PASSWORD in the project environment.",
        }), 503

    if verified:
        _clear_failed_logins(client_ip)
        session["rules_studio_authenticated"] = True
        record_audit_event("login_success", "auth", "rules_studio", status="success")
        return jsonify({"success": True, "message": "Access granted."})

    _record_failed_login(client_ip)
    record_audit_event("login_failed", "auth", "rules_studio", status="failure")
    return jsonify({"success": False, "error": "Incorrect password. Please try again."}), 401


@reports_engine_bp.route("/api/rules-studio/lock", methods=["POST"])
def rules_studio_lock():
    """Lock Rules Studio for the current session."""
    session.pop("rules_studio_authenticated", None)
    return jsonify({"success": True, "message": "Rules Studio locked."})


@reports_engine_bp.route("/api/rules-studio/set-password", methods=["POST"])
def rules_studio_change_pwd():
    """Change the administrator password."""
    if not session.get("rules_studio_authenticated") and not current_app.config.get("TESTING"):
        return jsonify({"success": False, "error": "Unauthorized"}), 403
    data = request.get_json(silent=True) or {}
    new_pwd = str(data.get("new_password") or "").strip()
    if len(new_pwd) < 4:
        return jsonify({"success": False, "error": "Password must be at least 4 characters."}), 400
    set_admin_password(new_pwd)
    record_audit_event("change_password", "auth", "rules_studio", status="success")
    return jsonify({"success": True, "message": "Password updated successfully."})


@reports_engine_bp.route("/api/audit-logs", methods=["GET"])
@require_rules_auth
def api_get_audit_logs():
    """Return recent immutable audit events for administrators."""
    limit = request.args.get("limit", 100, type=int)
    category = (request.args.get("category") or "").strip() or None
    logs = get_recent_audit_logs(limit=limit, category=category)
    return jsonify({"success": True, "count": len(logs), "logs": logs})


@reports_engine_bp.route("/rules", methods=["GET"])
def rules_studio():
    """Rules Studio: Visual interface to view, create, edit, and test dynamic report rules."""
    # Check if session is authenticated
    if not session.get("rules_studio_authenticated") and not current_app.config.get("TESTING"):
        password_setup_ready = bool(get_admin_password_hash() or DEFAULT_ADMIN_PWD)
        post_login_url = (
            url_for("ir_unbill.ir_unbill")
            if request.args.get("return_to") == "ir_unbill"
            else url_for("reports_engine.rules_studio")
        )
        return render_template(
            "rules_studio_lock.html",
            selected_team="ir",
            password_setup_ready=password_setup_ready,
            post_login_url=post_login_url,
        )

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
@require_rules_auth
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
@require_rules_auth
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
@require_rules_auth
def delete_rule(rule_id: str):
    """Delete a report rule."""
    if rule_manager.delete_rule(rule_id):
        record_audit_event("delete_rule", "rules_studio", rule_id, status="success")
        flash(f"Rule '{rule_id}' was removed.", "info")
    else:
        flash(f"Rule '{rule_id}' could not be found.", "warning")
    return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/duplicate/<rule_id>", methods=["GET", "POST"])
@require_rules_auth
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
@require_rules_auth
def reset_default_rules():
    """Reset all rules back to system default telecom templates."""
    rule_manager.reset_to_defaults()
    record_audit_event("reset_rules", "rules_studio", "all_rules", status="success")
    flash("Report rules have been reset to factory defaults.", "success")
    return redirect(url_for("reports_engine.rules_studio"))


@reports_engine_bp.route("/rules/inspect-slot/<slot_key>", methods=["GET"])
@require_rules_auth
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
@require_rules_auth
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
@require_rules_auth
def preview_rule():
    """Live test of a rule against uploaded file(s) across selected slot(s), returning matching count and sample rows."""
    data = request.get_json(force=True)
    slots_list = get_rule_source_slots(data)
    slot_file_map = _resolve_rule_files_by_slot(slots_list)

    if not any(slot_file_map.values()):
        return jsonify(
            {
                "success": False,
                "error": f"Please upload a source file in slot(s) '{', '.join(slots_list)}' first to test this rule.",
            }
        ), 400

    try:
        res = rule_manager.preview_rule(data, slot_file_map, max_rows=10)
        return jsonify({"success": True, **res})
    except Exception as e:
        logger.error(f"Error previewing rule: {e}")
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
@require_rules_auth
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
    High-Speed Async Report Generator API:
    Executes report rule with support for:
      - Export format (csv, zip, xlsx)
      - Column selection (override_columns)
      - Custom MSISDN filtering (filter_file or pasted_msisdns)
      - Custom Excel Template & VLOOKUP mapping (template_file, template_key, report_key, template_mode)
      - Quick ad-hoc runtime filters (extra_filters)
      - Part-by-part chunking (chunk_size, e.g. 1000 records per file)
    """
    import time
    t0 = time.time()

    json_body = request.get_json(silent=True) or {}
    format_choice = (
        request.args.get("format")
        or request.form.get("format")
        or json_body.get("format")
        or "auto"
    )

    # Chunk size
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

    # Selected columns
    override_columns = None
    raw_cols = (
        request.args.get("selected_columns")
        or request.form.get("selected_columns")
        or json_body.get("selected_columns")
    )
    if raw_cols:
        if isinstance(raw_cols, str):
            try:
                override_columns = json.loads(raw_cols)
            except Exception:
                override_columns = [c.strip() for c in raw_cols.split(",") if c.strip()]
        elif isinstance(raw_cols, (list, tuple)):
            override_columns = list(raw_cols)

    # Custom MSISDN Filter
    filter_file = request.files.get("filter_file") if request.files else None
    pasted_msisdns = (
        request.args.get("pasted_msisdns")
        or request.form.get("pasted_msisdns")
        or json_body.get("pasted_msisdns")
    )
    msisdn_filter = None
    if filter_file or pasted_msisdns:
        msisdn_filter = extract_filter_msisdns(file_obj=filter_file, text_content=pasted_msisdns)

    # Custom Template Upload & Column Mapping / VLOOKUP
    template_file = request.files.get("template_file") if request.files else None
    template_key = request.args.get("template_key") or request.form.get("template_key") or json_body.get("template_key")
    report_key = request.args.get("report_key") or request.form.get("report_key") or json_body.get("report_key")
    template_mode = request.args.get("template_mode") or request.form.get("template_mode") or json_body.get("template_mode") or "filter_only"
    
    merge_cols_raw = request.args.get("merge_columns") or request.form.get("merge_columns") or json_body.get("merge_columns")
    merge_columns = None
    if merge_cols_raw:
        if isinstance(merge_cols_raw, str):
            try:
                merge_columns = json.loads(merge_cols_raw)
            except Exception:
                merge_columns = [c.strip() for c in merge_cols_raw.split(",") if c.strip()]
        elif isinstance(merge_cols_raw, (list, tuple)):
            merge_columns = list(merge_cols_raw)

    # Database Connection & Enrichment in batch
    connect_database = False
    raw_db = (
        request.args.get("connect_database")
        or request.form.get("connect_database")
        or json_body.get("connect_database")
    )
    if raw_db is not None:
        if isinstance(raw_db, str):
            connect_database = raw_db.strip().lower() in ("true", "1", "yes", "on")
        else:
            connect_database = bool(raw_db)

    database_filter_mode = str(
        request.args.get("database_filter_mode")
        or request.form.get("database_filter_mode")
        or json_body.get("database_filter_mode")
        or "all"
    ).strip().lower()

    template_df = None
    if template_file and template_file.filename:
        t_ext = Path(template_file.filename).suffix.lower()
        try:
            if t_ext in (".xlsx", ".xls", ".xlsm"):
                template_df = pd.read_excel(template_file, dtype=str)
            elif t_ext in (".csv", ".tsv", ".txt"):
                template_df = pd.read_csv(template_file, dtype=str, sep=None, engine="python")
        except Exception as ex:
            logger.warning(f"Failed to read custom template file: {ex}")

    # Extra Ad-hoc Runtime Filters
    extra_filters = None
    raw_extra_filters = request.args.get("extra_filters") or request.form.get("extra_filters") or json_body.get("extra_filters")
    if raw_extra_filters:
        if isinstance(raw_extra_filters, str):
            try:
                extra_filters = json.loads(raw_extra_filters)
            except Exception:
                extra_filters = None
        elif isinstance(raw_extra_filters, list):
            extra_filters = raw_extra_filters

    # Custom / Constant Columns
    custom_cols_raw = request.args.get("custom_columns") or request.form.get("custom_columns") or json_body.get("custom_columns")
    custom_columns = None
    if custom_cols_raw:
        if isinstance(custom_cols_raw, str):
            try:
                custom_columns = json.loads(custom_cols_raw)
            except Exception:
                custom_columns = None
        elif isinstance(custom_cols_raw, list):
            custom_columns = custom_cols_raw

    # Optional 880 prefix formatting in batch
    format_msisdn_880 = None
    raw_880 = (
        request.args.get("format_msisdn_880")
        or request.form.get("format_msisdn_880")
        or json_body.get("format_msisdn_880")
    )
    if raw_880 is not None:
        if isinstance(raw_880, str):
            format_msisdn_880 = raw_880.strip().lower() in ("true", "1", "yes", "on")
        else:
            format_msisdn_880 = bool(raw_880)

    # Database Connection & Enrichment
    connect_database = False
    raw_db = (
        request.args.get("connect_database")
        or request.form.get("connect_database")
        or json_body.get("connect_database")
    )
    if raw_db is not None:
        if isinstance(raw_db, str):
            connect_database = raw_db.strip().lower() in ("true", "1", "yes", "on")
        else:
            connect_database = bool(raw_db)

    database_filter_mode = str(
        request.args.get("database_filter_mode")
        or request.form.get("database_filter_mode")
        or json_body.get("database_filter_mode")
        or "all"
    ).strip().lower()

    timestamp = _get_timestamp()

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
        }), 400

    prefix = rule.get("output_filename_prefix") or action_name
    ext = ".csv" if format_choice == "csv" else (".zip" if format_choice == "zip" else ".xlsx")
    out_name = f"{prefix}_{timestamp}{ext}"
    out_path = OUTPUT_DIR / out_name

    try:
        row_count, actual_path, parts_info = rule_manager.execute_rule(
            rule,
            slot_file_map,
            out_path,
            export_format=format_choice,
            override_columns=override_columns,
            msisdn_filter=msisdn_filter,
            chunk_size=chunk_size,
            return_parts=True,
            template_df=template_df,
            template_key=template_key,
            report_key=report_key,
            template_mode=template_mode,
            merge_columns=merge_columns,
            extra_filters=extra_filters,
            custom_columns=custom_columns,
            format_msisdn_880=format_msisdn_880,
            connect_database=connect_database,
            database_filter_mode=database_filter_mode,
        )
        duration = time.time() - t0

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
    except Exception as e:
        logger.error(f"Error in api_generate_report for {action_name}: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/api/batch-generate", methods=["POST"])
def api_batch_generate_reports():
    """
    Generate multiple selected reports simultaneously and package into a single ZIP archive.
    """
    import time
    import zipfile
    t0 = time.time()

    json_body = request.get_json(silent=True) or {}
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

    # Bulk Template / Format Matching support
    template_file = (request.files.get("template_file") or request.files.get("bulk_format_file")) if request.files else None
    template_key = request.args.get("template_key") or request.form.get("template_key") or json_body.get("template_key")
    report_key = request.args.get("report_key") or request.form.get("report_key") or json_body.get("report_key")
    template_mode = request.args.get("template_mode") or request.form.get("template_mode") or json_body.get("template_mode") or "filter_only"

    merge_cols_raw = request.args.get("merge_columns") or request.form.get("merge_columns") or json_body.get("merge_columns")
    merge_columns = None
    if merge_cols_raw:
        if isinstance(merge_cols_raw, str):
            try:
                merge_columns = json.loads(merge_cols_raw)
            except Exception:
                merge_columns = [c.strip() for c in merge_cols_raw.split(",") if c.strip()]
        elif isinstance(merge_cols_raw, (list, tuple)):
            merge_columns = list(merge_cols_raw)

    override_cols_raw = request.args.get("override_columns") or request.form.get("override_columns") or json_body.get("override_columns")
    override_columns = None
    if override_cols_raw:
        if isinstance(override_cols_raw, str):
            try:
                override_columns = json.loads(override_cols_raw)
            except Exception:
                override_columns = [c.strip() for c in override_cols_raw.split(",") if c.strip()]
        elif isinstance(override_cols_raw, (list, tuple)):
            override_columns = list(override_cols_raw)

    custom_cols_raw = request.args.get("custom_columns") or request.form.get("custom_columns") or json_body.get("custom_columns")
    custom_columns = None
    if custom_cols_raw:
        if isinstance(custom_cols_raw, str):
            try:
                custom_columns = json.loads(custom_cols_raw)
            except Exception:
                custom_columns = None
        elif isinstance(custom_cols_raw, list):
            custom_columns = custom_cols_raw

    # Optional 880 prefix formatting in batch
    format_msisdn_880 = None
    raw_880 = (
        request.args.get("format_msisdn_880")
        or request.form.get("format_msisdn_880")
        or json_body.get("format_msisdn_880")
    )
    if raw_880 is not None:
        if isinstance(raw_880, str):
            format_msisdn_880 = raw_880.strip().lower() in ("true", "1", "yes", "on")
        else:
            format_msisdn_880 = bool(raw_880)

    # Database Connection & Enrichment in batch
    connect_database = False
    raw_db = (
        request.args.get("connect_database")
        or request.form.get("connect_database")
        or json_body.get("connect_database")
    )
    if raw_db is not None:
        if isinstance(raw_db, str):
            connect_database = raw_db.strip().lower() in ("true", "1", "yes", "on")
        else:
            connect_database = bool(raw_db)

    database_filter_mode = str(
        request.args.get("database_filter_mode")
        or request.form.get("database_filter_mode")
        or json_body.get("database_filter_mode")
        or "all"
    ).strip().lower()

    template_df = None
    if template_file and template_file.filename:
        t_ext = Path(template_file.filename).suffix.lower()
        try:
            if t_ext in (".xlsx", ".xls", ".xlsm"):
                template_df = pd.read_excel(template_file, dtype=str)
            elif t_ext in (".csv", ".tsv", ".txt"):
                template_df = pd.read_csv(template_file, dtype=str, sep=None, engine="python")
        except Exception as ex:
            logger.warning(f"Failed to read custom template file in batch: {ex}")

    timestamp = _get_timestamp()
    batch_zip_name = f"IR_Batch_Reports_{timestamp}.zip"
    batch_zip_path = OUTPUT_DIR / batch_zip_name

    generated_reports = []
    all_generated_files = []

    for r_id in rule_ids:
        rule = rule_manager.get_rule(r_id)
        if not rule:
            continue
        slots_list = get_rule_source_slots(rule)
        slot_file_map = _resolve_rule_files_by_slot(slots_list)
        if not any(slot_file_map.values()):
            continue

        prefix = rule.get("output_filename_prefix") or r_id
        ext = ".csv" if format_choice == "csv" else (".zip" if format_choice == "zip" else ".xlsx")
        out_name = f"{prefix}_{timestamp}{ext}"
        out_path = OUTPUT_DIR / out_name

        try:
            row_count, actual_path, parts_info = rule_manager.execute_rule(
                rule,
                slot_file_map,
                out_path,
                export_format=format_choice,
                override_columns=override_columns,
                msisdn_filter=msisdn_filter,
                chunk_size=chunk_size,
                return_parts=True,
                template_df=template_df.copy() if template_df is not None else None,
                template_key=template_key,
                report_key=report_key,
                template_mode=template_mode,
                merge_columns=merge_columns,
                custom_columns=custom_columns,
                format_msisdn_880=format_msisdn_880,
                connect_database=connect_database,
                database_filter_mode=database_filter_mode,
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
        except Exception as ex:
            logger.warning(f"Error in batch generate for {r_id}: {ex}")

    if not all_generated_files:
        return jsonify({
            "success": False,
            "error": "No reports could be generated. Check if required source files are uploaded for the selected reports.",
        }), 400

    with zipfile.ZipFile(batch_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in all_generated_files:
            if f.exists():
                zf.write(f, arcname=f.name)

    duration = time.time() - t0
    download_url = url_for("reports_engine.download_generated_file", filename=batch_zip_path.name)
    return jsonify({
        "success": True,
        "filename": batch_zip_path.name,
        "download_url": download_url,
        "total_selected": len(rule_ids),
        "generated_count": len(generated_reports),
        "reports": generated_reports,
        "duration_sec": round(duration, 2),
        "message": f"Successfully generated {len(generated_reports)} report(s) into 1 ZIP in {duration:.2f}s",
    })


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
    except Exception as e:
        logger.error(f"Error in api_report_table for {action_name}: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/download-file/<filename>")
def download_generated_file(filename: str):
    """Serve a previously generated report file directly as attachment."""
    safe_path = OUTPUT_DIR / filename
    if not safe_path.exists() or not str(safe_path.resolve()).startswith(str(OUTPUT_DIR.resolve())):
        flash("Requested file does not exist or has expired.", "warning")
        return redirect(url_for("reports_engine.rules_studio"))
    return send_file(safe_path, as_attachment=True, download_name=filename)


@reports_engine_bp.route("/generate/<action_name>")
def generate_report(action_name: str):
    """
    Generate and immediately download requested report (Synchronous fallback).
    Checks dynamic rules first, then falls back to legacy implementations.
    Supports ?format=csv|zip|xlsx|auto.
    """
    timestamp = _get_timestamp()
    format_choice = request.args.get("format", "auto")

    # 1. Check if action_name matches a dynamic rule
    rule = rule_manager.get_rule(action_name)
    if rule:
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

        prefix = rule.get("output_filename_prefix") or action_name
        ext = ".csv" if format_choice == "csv" else (".zip" if format_choice == "zip" else ".xlsx")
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

    # 2. Legacy / Static fallbacks
    if action_name == "prebar_null_to_ind":
        source_path = source_manager.get_file_path("prebar") or source_manager.get_file_path("prebar_skytech")
        if not source_path:
            flash("Please upload the Prebar (or Prebar Skytech) source file first.", "warning")
            return redirect(url_for("dashboard.dashboard", team="ir"))

        out_name = f"Taxing_Type_Class_Change_Null_to_IND_{timestamp}.xlsx"
        out_path = OUTPUT_DIR / out_name
        try:
            row_count = generate_prebar_null_to_ind(source_path, out_path)
            flash(f"Generated {row_count:,} records for Taxing Class Change.", "success")
            return send_file(out_path, as_attachment=True, download_name=out_name)
        except Exception as e:
            logger.error(f"Error generating {action_name}: {e}")
            flash(f"Failed to generate report: {e}", "danger")
            return redirect(url_for("dashboard.dashboard", team="ir"))

    flash(f"Unknown report generator action '{action_name}'.", "warning")
    return redirect(url_for("dashboard.dashboard", team="ir"))


# ============================================================================
# CDR REPORT MULTI-FILE WORKSPACE
# ============================================================================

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
        for f in valid_files:
            safe_name = f"{_get_timestamp()}_{f.filename}"
            target = CDR_UPLOADS_DIR / safe_name
            f.save(str(target))
            saved_names.append(f.filename)

        flash(f"Uploaded {len(saved_names)} CDR files: {', '.join(saved_names)}.", "success")
        return redirect(url_for("reports_engine.cdr_view"))

    cdr_files = []
    for f in CDR_UPLOADS_DIR.glob("*.*"):
        size_kb = f.stat().st_size / 1024
        size_str = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb/1024:.1f} MB"
        cdr_files.append({
            "name": f.name,
            "size": size_str,
            "modified": datetime.fromtimestamp(f.stat().st_mtime).strftime("%d %b %Y, %I:%M %p"),
        })

    return render_template("cdr_report.html", selected_team="reconciliation", cdr_files=cdr_files)


@reports_engine_bp.route("/cdr/delete/<filename>", methods=["POST"])
def cdr_delete(filename: str):
    file_path = CDR_UPLOADS_DIR / filename
    if file_path.exists() and str(file_path.resolve()).startswith(str(CDR_UPLOADS_DIR.resolve())):
        file_path.unlink()
        flash(f"Removed CDR file '{filename}'.", "info")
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
    tmp_file = CDR_RULES_FILE.with_suffix(".tmp")
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(rules, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_file, CDR_RULES_FILE)


def _cdr_rule_next_id(rules: List[dict]) -> str:
    existing = {str(r.get("id", "")) for r in rules}
    candidate = 1
    while f"cdr_rule_{candidate}" in existing:
        candidate += 1
    return f"cdr_rule_{candidate}"


def _resolve_cdr_file(fname: str) -> Optional[Path]:
    if not fname:
        return None
    safe = secure_filename(fname)
    candidates = [CDR_UPLOADS_DIR / fname, CDR_UPLOADS_DIR / safe]
    for c in candidates:
        try:
            if c.exists() and str(c.resolve()).startswith(str(CDR_UPLOADS_DIR.resolve())):
                return c
        except (ValueError, OSError):
            continue
    return None


def _normalize_cdr_source_files(value: object) -> List[str]:
    if isinstance(value, str):
        value = [v.strip() for v in value.split(",") if v.strip()]
    names = []
    for item in value or []:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("file") or "").strip()
        else:
            name = str(item or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def _apply_cdr_joins(paths: List[Path], joins: List[dict]) -> pd.DataFrame:
    if not joins:
        frames = []
        for path in paths:
            frame = _read_cdr_file(path)
            frame.insert(0, "_Source_File", path.name)
            frames.append(frame)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    frames = {path.name: _read_cdr_file(path) for path in paths}
    base_name = str((joins[0].get("left_file") or "")).strip() or paths[0].name
    if base_name not in frames:
        base_name = paths[0].name
    result = frames[base_name].copy()
    result.insert(0, "_Source_File", base_name)

    for join in joins:
        left_file = str(join.get("left_file") or "").strip()
        right_file = str(join.get("right_file") or "").strip()
        left_col = str(join.get("left_column") or "").strip()
        right_col = str(join.get("right_column") or "").strip()
        if right_file not in frames or not left_col or not right_col:
            continue
        if left_file:
            if left_file == right_file:
                continue
            # Use the accumulated result for a join whose left side is current result.
        right = frames[right_file].copy()
        how = str(join.get("how") or "left").lower()
        if how not in ("left", "inner", "outer"):
            how = "left"
        if left_col not in result.columns or right_col not in right.columns:
            continue
        right = right.add_prefix(f"{right_file}::")
        right_join_col = f"{right_file}::{right_col}"
        if right_join_col not in right.columns:
            continue
        right.rename(columns={right_join_col: right_col}, inplace=True)
        result = result.merge(right, how=how, left_on=left_col, right_on=right_col, suffixes=("", f"::{right_file}"), sort=False)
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
    s = series.fillna("").astype(str)
    str_val = str(val if val is not None else "")
    if op == "equals":
        return s == str_val
    if op == "not_equals":
        return s != str_val
    if op == "contains":
        return s.str.contains(str_val, case=False, na=False, regex=False)
    if op == "not_contains":
        return ~s.str.contains(str_val, case=False, na=False, regex=False)
    if op == "starts_with":
        return s.str.startswith(str_val)
    if op == "ends_with":
        return s.str.endswith(str_val)
    if op == "is_null":
        return s == ""
    if op == "is_not_null":
        return s != ""
    if op in ("in_list", "not_in_list"):
        opts = {o.strip() for o in str_val.split(",") if o.strip()}
        matched = s.isin(opts)
        return matched if op == "in_list" else ~matched
    # Numeric operators on text-stored cells (preserves leading zeros elsewhere)
    snum = pd.to_numeric(s, errors="coerce")
    try:
        nval = float(str_val)
    except (TypeError, ValueError):
        return pd.Series([False] * len(s), index=s.index)
    if op == "greater_than":
        return snum > nval
    if op == "greater_equal":
        return snum >= nval
    if op == "less_than":
        return snum < nval
    if op == "less_equal":
        return snum <= nval
    return pd.Series([False] * len(s), index=s.index)


def _apply_cdr_filters(df: pd.DataFrame, filters: List[dict], logic: str) -> pd.DataFrame:
    if not filters:
        return df
    logic = (logic or "AND").upper()
    mask: Optional[pd.Series] = None
    for cond in filters:
        col = cond.get("column")
        op = cond.get("operator")
        if not col or col not in df.columns or not op:
            continue
        cond_mask = _eval_cdr_operator(df[col], op, cond.get("value", ""))
        if mask is None:
            mask = cond_mask
        else:
            mask = mask | cond_mask if logic == "OR" else mask & cond_mask
    if mask is None:
        return df
    return df[mask].copy()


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
        if expression.startswith("="):
            values = []
            for _, row in result.iterrows():
                context: Dict[str, str] = {}
                for col_name, raw_value in row.items():
                    value = "" if pd.isna(raw_value) else str(raw_value)
                    context[str(col_name)] = value
                    context[_cdr_formula_key(col_name)] = value
                for excel_col, col_name in zip(["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N"], result.columns):
                    raw_value = row.get(col_name, "")
                    context[excel_col] = "" if pd.isna(raw_value) else str(raw_value)
                values.append(evaluate_excel_formula(expression, context, {}))
            result[name] = values
        else:
            result[name] = expression
    return result


def _find_cdr_column(df: pd.DataFrame, *names: str) -> Optional[str]:
    upper = {str(c).upper(): c for c in df.columns}
    for n in names:
        if n.upper() in upper:
            return upper[n.upper()]
    for key, original in upper.items():
        for n in names:
            if n.upper() in key:
                return original
    return None


def _format_cdr_msisdn(df: pd.DataFrame) -> pd.DataFrame:
    col = _find_cdr_column(df, "MSISDN", "MOBILE", "PHONE", "NUMBER", "ACCT_CODE")
    if col:
        df = df.copy()
        df[col] = df[col].apply(_safe_msisdn)
        df = df[df[col] != ""].copy()
    return df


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
        sub_cell = ws.cell(
            row=2,
            column=1,
            value=f"Generated: {datetime.now().strftime('%d %b %Y, %I:%M %p')}  |  Records: {len(numeric_df):,}  |  Rule: {rule_title}",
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
                        cell.value = "'" + val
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
    """Create or update a CDR report rule (Excel-based filter definition)."""
    data = request.get_json(force=True) or {}
    title = str(data.get("title") or "CDR Report Rule").strip()
    description = str(data.get("description") or "").strip()
    source_files = _normalize_cdr_source_files(data.get("source_files") or [])
    filters = data.get("filters") or []
    if isinstance(filters, str):
        try:
            filters = json.loads(filters)
        except Exception:
            filters = []
    output_columns = data.get("output_columns") or []
    if isinstance(output_columns, str):
        output_columns = [c.strip() for c in output_columns.split(",") if c.strip()]
    custom_columns = data.get("custom_columns") or []
    if isinstance(custom_columns, str):
        try:
            custom_columns = json.loads(custom_columns)
        except Exception:
            custom_columns = []
    rule_id = data.get("id")
    logic = str(data.get("filters_logic") or "AND").upper()
    if logic not in ("AND", "OR"):
        logic = "AND"

    rules = _load_cdr_rules()
    now_iso = datetime.now().isoformat()
    if rule_id:
        for idx, r in enumerate(rules):
            if r.get("id") == rule_id:
                rules[idx] = {
                    "id": rule_id,
                    "title": title,
                    "description": description,
                    "source_files": source_files,
                    "source_roles": data.get("source_roles") or r.get("source_roles") or {},
                    "joins": data.get("joins") or [],
                    "filters_logic": logic,
                    "filters": filters,
                    "output_columns": output_columns,
                    "custom_columns": custom_columns,
                    "format_msisdn_880": bool(data.get("format_msisdn_880")),
                    "is_active": bool(data.get("is_active", True)),
                    "updated_at": now_iso,
                    "created_at": r.get("created_at", now_iso),
                }
                _save_cdr_rules(rules)
                return jsonify({"success": True, "rule": rules[idx]})
        return jsonify({"success": False, "error": f"Rule '{rule_id}' not found."}), 404

    new_id = _cdr_rule_next_id(rules)
    new_rule = {
        "id": new_id,
        "title": title,
        "description": description,
        "source_files": source_files,
        "source_roles": data.get("source_roles") or {},
        "joins": data.get("joins") or [],
        "filters_logic": logic,
        "filters": filters,
        "output_columns": output_columns,
        "custom_columns": custom_columns,
        "format_msisdn_880": bool(data.get("format_msisdn_880")),
        "is_active": True,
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
    file_names = [f.strip() for f in files_param.split(",") if f.strip()] if files_param else []
    paths = []
    for fn in file_names:
        p = _resolve_cdr_file(fn)
        if p:
            paths.append(p)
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


@reports_engine_bp.route("/cdr/rules/preview", methods=["POST"])
def cdr_preview_rule():
    """Preview filtered CDR rows (Excel-like grid sample) before generating output."""
    data = request.get_json(force=True) or {}
    file_names = _normalize_cdr_source_files(data.get("source_files") or [])
    paths = []
    for fn in file_names:
        p = _resolve_cdr_file(fn)
        if p:
            paths.append(p)
    if not paths:
        return jsonify({"success": False, "error": "Please select at least one CDR source file."}), 400
    try:
        df = _apply_cdr_joins(paths, data.get("joins") or [])
        filters = data.get("filters") or []
        logic = str(data.get("filters_logic") or "AND").upper()
        df = _apply_cdr_filters(df, filters, logic)
        custom_columns = data.get("custom_columns") or []
        if isinstance(custom_columns, str):
            try:
                custom_columns = json.loads(custom_columns)
            except Exception:
                custom_columns = []
        df = _apply_cdr_custom_columns(df, custom_columns)
        output_columns = data.get("output_columns") or []
        if isinstance(output_columns, str):
            output_columns = [c.strip() for c in output_columns.split(",") if c.strip()]
        if output_columns:
            selected = [c for c in output_columns if c in df.columns]
            if selected:
                df = df[selected]
        max_rows = min(max(int(data.get("max_rows") or 20), 1), 200)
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
    except Exception as e:
        logger.error(f"Error previewing CDR rule: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/cdr/generate", methods=["POST"])
def cdr_generate():
    """Generate ONE styled Excel output file from CDR data and Payment receipt inputs."""
    data = request.get_json(force=True) or {}
    rule_id = data.get("rule_id")
    rule = None
    if rule_id:
        rules = _load_cdr_rules()
        rule = next((r for r in rules if r.get("id") == rule_id), None)

    source_files = _normalize_cdr_source_files(data.get("source_files") or (rule and rule.get("source_files")) or [])
    if not source_files:
        return jsonify({"success": False, "error": "No CDR source files selected for the rule."}), 400

    paths = []
    missing = []
    for fn in source_files:
        p = _resolve_cdr_file(fn)
        if p:
            paths.append(p)
        else:
            missing.append(fn)
    if not paths:
        return jsonify({"success": False, "error": f"CDR source file(s) not found: {', '.join(missing)}."}), 400

    try:
        joins = data.get("joins") or (rule and rule.get("joins")) or []
        df = _apply_cdr_joins(paths, joins)

        filters = data.get("filters") or (rule and rule.get("filters")) or []
        logic = str(data.get("filters_logic") or (rule and rule.get("filters_logic")) or "AND").upper()
        df = _apply_cdr_filters(df, filters, logic)

        custom_columns = data.get("custom_columns") or (rule and rule.get("custom_columns")) or []
        if isinstance(custom_columns, str):
            try:
                custom_columns = json.loads(custom_columns)
            except Exception:
                custom_columns = []
        df = _apply_cdr_custom_columns(df, custom_columns)

        if bool(data.get("format_msisdn_880")) or (rule and rule.get("format_msisdn_880")):
            df = _format_cdr_msisdn(df)

        output_columns = data.get("output_columns") or (rule and rule.get("output_columns")) or []
        if isinstance(output_columns, str):
            output_columns = [c.strip() for c in output_columns.split(",") if c.strip()]
        if output_columns:
            output_columns = [c for c in output_columns if c in df.columns]
            if output_columns:
                df = df[output_columns]

        title = str(data.get("title") or (rule and rule.get("title")) or _CDR_OUTPUT_TITLE).strip()

        timestamp = _get_timestamp()
        safe_title = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in title) or "CDR_Report"
        out_name = f"{safe_title}_{timestamp}.xlsx"
        out_path = OUTPUT_DIR / out_name

        write_cdr_excel(df, out_path, rule_title=title)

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
    except Exception as e:
        logger.error(f"Error generating CDR report: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@reports_engine_bp.route("/cdr/download/<filename>")
def cdr_download_generated_file(filename: str):
    """Serve a generated CDR Excel output file as attachment."""
    safe_path = OUTPUT_DIR / filename
    if not safe_path.exists() or not str(safe_path.resolve()).startswith(str(OUTPUT_DIR.resolve())):
        flash("Requested CDR report file does not exist or has expired.", "warning")
        return redirect(url_for("reports_engine.cdr_view"))
    return send_file(safe_path, as_attachment=True, download_name=filename)
