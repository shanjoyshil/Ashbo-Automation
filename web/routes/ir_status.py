"""Web routes for the standalone IR Status workspace."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from processes.ir_status.service import IRStatusService, FIELD_DEFINITIONS
from processes.ir_unbill.service import DATABASE_DIR
from core.report_history import (
    record_activity,
    STATUS_SUCCESS,
    STATUS_FAILED,
)

logger = logging.getLogger(__name__)
ir_status_bp = Blueprint("ir_status", __name__)


def _wants_json() -> bool:
    if "/api/" in request.path:
        return True
    if request.is_json:
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = request.headers.get("Accept", "")
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def _get_upload_file(extra_keys=()):
    keys = (
        "file",
        "current_balance",
        "current_balance_file",
        "report",
        "template",
        "template_file",
        *extra_keys,
    )
    for key in keys:
        if key in request.files:
            candidate = request.files.get(key)
            if candidate and candidate.filename:
                return candidate
    return None


def _extract_config_payload() -> Any:
    if request.is_json:
        return request.get_json(silent=True) or {}
    form = request.form
    for key in ("payload", "config", "mapping", "fields"):
        raw = form.get(key)
        if raw:
            try:
                return json.loads(raw)
            except Exception:
                # A single fields JSON object may not parse; fall through to form fields.
                pass
    fields: List[Dict[str, Any]] = []
    for definition in FIELD_DEFINITIONS:
        key = definition["key"]
        source = (
            form.get(f"source_{key}")
            or form.get(f"source[{key}]")
            or form.get(f"source-{key}")
        )
        column = (
            form.get(f"column_{key}")
            or form.get(f"column[{key}]")
            or form.get(f"column-{key}")
        )
        if source is not None or column is not None:
            fields.append(
                {
                    "key": key,
                    "source": source,
                    "column": column if column is not None else "",
                }
            )
    return {"fields": fields}


@ir_status_bp.route("/ir-status", methods=["GET"])
def ir_status():
    """Standalone IR Status Generator with Current Balance upload & field mapping."""
    service = IRStatusService()
    config_payload = service.get_config_payload()
    cb_meta = service.get_current_balance_meta()

    db_meta = {}
    try:
        from processes.ir_unbill.service import IRUnbillService

        manifest = IRUnbillService().get_manifest()
        db_meta = manifest.get("database") or {}
    except Exception as exc:
        logger.warning("Could not read Central Database metadata: %s", exc)

    return render_template(
        "ir_status.html",
        selected_team="ir",
        config_payload=config_payload,
        fields=config_payload.get("fields", []),
        output_columns=config_payload.get("output_columns", []),
        template_info=config_payload.get("template") or {},
        cb_meta=cb_meta,
        db_meta=db_meta,
        has_database=(DATABASE_DIR / "Database.xlsx").exists() or bool(db_meta),
        active_tab="ir-status",
    )


@ir_status_bp.route("/ir-status/rules", methods=["GET"])
def ir_status_rules():
    """Rules page: field on/off toggles, source/column mapping, and download template."""
    service = IRStatusService()
    config_payload = service.get_config_payload()
    return render_template(
        "ir_status_rules.html",
        selected_team="ir",
        config_payload=config_payload,
        fields=config_payload.get("fields", []),
        database_columns=config_payload.get("database_columns", []),
        current_balance_columns=config_payload.get("current_balance_columns", []),
        template_info=config_payload.get("template") or {},
        output_columns=config_payload.get("output_columns", []),
        active_tab="ir-status",
    )


# ---------------------------------------------------------------------------
# Current Balance report upload / delete
# ---------------------------------------------------------------------------
@ir_status_bp.route("/ir-status/upload-current-balance", methods=["POST"])
@ir_status_bp.route("/ir-status/current-balance/upload", methods=["POST"])
@ir_status_bp.route("/ir-status/api/upload-current-balance", methods=["POST"])
@ir_status_bp.route("/ir-status/api/current-balance/upload", methods=["POST"])
def upload_current_balance():
    """Upload and parse the Current Balance report for IR Status."""
    wants_json = _wants_json()
    file_obj = _get_upload_file()
    if file_obj is None:
        msg = "No Current Balance report file selected."
        if wants_json:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("ir_status.ir_status"))

    password = (
        request.form.get("password")
        or request.headers.get("X-Excel-Password")
        or None
    )
    service = IRStatusService()
    try:
        meta = service.upload_current_balance(file_obj, password=password)
        msg = (
            f"Current Balance report '{meta['original_filename']}' uploaded successfully "
            f"({meta['unique_count']:,} unique MSISDNs)."
        )
        config_payload = service.get_config_payload()
        if wants_json:
            return jsonify(
                {
                    "success": True,
                    "message": msg,
                    "meta": meta,
                    "config": config_payload,
                    "current_balance_columns": config_payload.get("current_balance_columns", []),
                }
            ), 200
        flash(msg, "success")
    except Exception as exc:
        logger.error("Error uploading Current Balance report: %s", exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")

    return redirect(url_for("ir_status.ir_status"))


@ir_status_bp.route("/ir-status/delete-current-balance", methods=["POST"])
@ir_status_bp.route("/ir-status/current-balance/delete", methods=["POST"])
@ir_status_bp.route("/ir-status/api/delete-current-balance", methods=["POST"])
@ir_status_bp.route("/ir-status/api/current-balance/delete", methods=["POST"])
def delete_current_balance():
    """Remove the uploaded Current Balance report."""
    wants_json = _wants_json()
    service = IRStatusService()
    try:
        removed = service.delete_current_balance()
        msg = "Current Balance report removed." if removed else "No Current Balance report was uploaded."
        if wants_json:
            return jsonify(
                {
                    "success": True,
                    "removed": removed,
                    "message": msg,
                    "config": service.get_config_payload(),
                }
            ), 200
        flash(msg, "info")
    except Exception as exc:
        logger.error("Error deleting Current Balance report: %s", exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("ir_status.ir_status"))


@ir_status_bp.route("/ir-status/current-balance/download", methods=["GET"])
@ir_status_bp.route("/ir-status/api/current-balance/download", methods=["GET"])
def download_current_balance():
    """Download the currently uploaded Current Balance report."""
    service = IRStatusService()
    meta = service.get_current_balance_meta()
    if not meta or not meta.get("stored_filename"):
        flash("No Current Balance report uploaded yet.", "warning")
        return redirect(url_for("ir_status.ir_status"))
    stored = service._cb_dir() / Path(str(meta["stored_filename"])).name
    if not stored.exists():
        flash("Stored Current Balance report file is missing.", "warning")
        return redirect(url_for("ir_status.ir_status"))
    return send_file(
        str(stored),
        as_attachment=True,
        download_name=meta.get("original_filename") or stored.name,
    )


# ---------------------------------------------------------------------------
# Field mapping / Rules-Studio-style configuration
# ---------------------------------------------------------------------------
@ir_status_bp.route("/ir-status/config", methods=["GET"])
@ir_status_bp.route("/ir-status/api/config", methods=["GET"])
@ir_status_bp.route("/ir-status/api/field-mapping", methods=["GET"])
@ir_status_bp.route("/ir-status/field-mapping", methods=["GET"])
def get_config():
    """Return current field-source/column mapping plus inspectable columns."""
    service = IRStatusService()
    return jsonify(service.get_config_payload())


@ir_status_bp.route("/ir-status/config", methods=["POST"])
@ir_status_bp.route("/ir-status/api/config", methods=["POST"])
@ir_status_bp.route("/ir-status/save-config", methods=["POST"])
@ir_status_bp.route("/ir-status/api/save-config", methods=["POST"])
@ir_status_bp.route("/ir-status/field-mapping", methods=["POST"])
@ir_status_bp.route("/ir-status/api/field-mapping", methods=["POST"])
@ir_status_bp.route("/ir-status/api/save-field-mapping", methods=["POST"])
def save_config():
    """Persist field-source/column mapping for IR Status."""
    wants_json = _wants_json()
    payload = _extract_config_payload()
    service = IRStatusService()
    try:
        saved = service.save_config(payload)
        msg = "IR Status field mapping saved."
        if wants_json:
            return jsonify({"success": True, "message": msg, **saved}), 200
        flash(msg, "success")
    except Exception as exc:
        logger.error("Error saving IR Status field mapping: %s", exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("ir_status.ir_status"))


@ir_status_bp.route("/ir-status/config/reset", methods=["POST"])
@ir_status_bp.route("/ir-status/api/config/reset", methods=["POST"])
@ir_status_bp.route("/ir-status/reset-config", methods=["POST"])
@ir_status_bp.route("/ir-status/api/reset-config", methods=["POST"])
def reset_config():
    """Reset field mapping to default sources/columns."""
    wants_json = _wants_json()
    service = IRStatusService()
    try:
        saved = service.reset_config()
        msg = "IR Status field mapping reset to defaults."
        if wants_json:
            return jsonify({"success": True, "message": msg, **saved}), 200
        flash(msg, "success")
    except Exception as exc:
        logger.error("Error resetting IR Status field mapping: %s", exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("ir_status.ir_status"))


@ir_status_bp.route("/ir-status/columns", methods=["GET"])
@ir_status_bp.route("/ir-status/api/columns", methods=["GET"])
def get_columns():
    """Return available Database and Current Balance columns."""
    service = IRStatusService()
    return jsonify(
        {
            "success": True,
            "database_columns": service.get_database_columns(),
            "current_balance_columns": service.get_current_balance_columns(),
            "current_balance_meta": service.get_current_balance_meta(),
            "template": service.get_template_info(),
            "output_columns": service.get_output_columns(),
        }
    )


# ---------------------------------------------------------------------------
# Field enable/disable toggles (persisted immediately)
# ---------------------------------------------------------------------------
@ir_status_bp.route("/ir-status/api/fields/toggle", methods=["POST"])
@ir_status_bp.route("/ir-status/fields/toggle", methods=["POST"])
@ir_status_bp.route("/ir-status/api/toggle-field", methods=["POST"])
def toggle_field():
    """Turn one IR Status output field on or off with one click."""
    wants_json = _wants_json()
    data = request.get_json(silent=True) if request.is_json else request.form.to_dict()
    if not isinstance(data, dict):
        data = {}
    key = str(data.get("key") or data.get("field") or data.get("field_key") or "").strip()
    raw_enabled = data.get("enabled")
    if raw_enabled is None:
        raw_enabled = data.get("active")
    if isinstance(raw_enabled, str):
        enabled = raw_enabled.strip().lower() in ("1", "true", "yes", "on", "enabled", "active")
    else:
        enabled = bool(raw_enabled)
    if not key:
        if wants_json:
            return jsonify({"success": False, "error": "No field key provided."}), 400
        flash("No field key provided.", "warning")
        return redirect(url_for("ir_status.ir_status_rules"))

    service = IRStatusService()
    try:
        saved = service.set_field_enabled(key, enabled)
        msg = f"Field '{key}' {'enabled' if enabled else 'disabled'}."
        if wants_json:
            return jsonify({"success": True, "message": msg, **saved}), 200
        flash(msg, "success")
    except Exception as exc:
        logger.error("Error toggling IR Status field '%s': %s", key, exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("ir_status.ir_status_rules"))


# ---------------------------------------------------------------------------
# Download template (M_IR Status.xlsx) upload / download / delete
# ---------------------------------------------------------------------------
@ir_status_bp.route("/ir-status/template/upload", methods=["POST"])
@ir_status_bp.route("/ir-status/api/template/upload", methods=["POST"])
@ir_status_bp.route("/ir-status/upload-template", methods=["POST"])
@ir_status_bp.route("/ir-status/api/upload-template", methods=["POST"])
def upload_template():
    """Upload and store the output download template used by Excel exports."""
    wants_json = _wants_json()
    file_obj = _get_upload_file()
    if file_obj is None:
        msg = "No template file selected."
        if wants_json:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("ir_status.ir_status_rules"))

    service = IRStatusService()
    try:
        meta = service.upload_template(file_obj)
        msg = f"Template '{meta['original_filename']}' uploaded successfully."
        if wants_json:
            config_payload = service.get_config_payload()
            return jsonify(
                {
                    "success": True,
                    "message": msg,
                    "meta": meta,
                    "template": config_payload.get("template"),
                    "output_columns": config_payload.get("output_columns", []),
                }
            ), 200
        flash(msg, "success")
    except Exception as exc:
        logger.error("Error uploading IR Status template: %s", exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("ir_status.ir_status_rules"))


@ir_status_bp.route("/ir-status/template/delete", methods=["POST"])
@ir_status_bp.route("/ir-status/api/template/delete", methods=["POST"])
@ir_status_bp.route("/ir-status/delete-template", methods=["POST"])
@ir_status_bp.route("/ir-status/api/delete-template", methods=["POST"])
def delete_template():
    """Remove the uploaded template and revert to the built-in M_IR Status layout."""
    wants_json = _wants_json()
    service = IRStatusService()
    try:
        removed = service.delete_template()
        msg = (
            "Uploaded template removed. Built-in M_IR Status template is active."
            if removed
            else "No uploaded template was stored."
        )
        if wants_json:
            config_payload = service.get_config_payload()
            return jsonify(
                {
                    "success": True,
                    "removed": removed,
                    "message": msg,
                    "template": config_payload.get("template"),
                    "output_columns": config_payload.get("output_columns", []),
                }
            ), 200
        flash(msg, "info")
    except Exception as exc:
        logger.error("Error deleting IR Status template: %s", exc)
        if wants_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("ir_status.ir_status_rules"))


@ir_status_bp.route("/ir-status/template/download", methods=["GET"])
@ir_status_bp.route("/ir-status/api/template/download", methods=["GET"])
@ir_status_bp.route("/ir-status/download-template", methods=["GET"])
def download_template():
    """Download the active download template (uploaded or built-in M_IR Status)."""
    service = IRStatusService()
    info = service.get_template_info()
    path = service.get_template_path()
    if not path or not Path(path).is_file():
        if _wants_json():
            return jsonify({"success": False, "error": "No template available."}), 404
        flash("No download template is available.", "warning")
        return redirect(url_for("ir_status.ir_status_rules"))
    return send_file(
        str(path),
        as_attachment=True,
        download_name=info.get("original_filename")
        or Path(str(path)).name
        or "M_IR Status.xlsx",
    )


# ---------------------------------------------------------------------------
# Lookup & export endpoints (legacy /database/api/* remain compatible)
# ---------------------------------------------------------------------------
@ir_status_bp.route("/ir-status/api/lookup-msisdn", methods=["GET"])
@ir_status_bp.route("/ir-status/lookup-msisdn", methods=["GET"])
def api_lookup_msisdn():
    """Lookup subscriber in Database and merge mapped Current Balance fields."""
    raw_query = request.args.get("msisdn", "").strip() or request.args.get("q", "").strip()
    if not raw_query:
        return jsonify({"found": False, "error": "No MSISDN or Account # provided."}), 400
    service = IRStatusService()
    try:
        return jsonify(service.lookup_single(raw_query))
    except Exception as exc:
        logger.exception("IR Status single lookup failed")
        return jsonify({"found": False, "error": str(exc)}), 500


@ir_status_bp.route("/ir-status/api/lookup-msisdns", methods=["POST"])
@ir_status_bp.route("/ir-status/lookup-msisdns", methods=["POST"])
def api_lookup_msisdns():
    """Bulk lookup MSISDNs in Database with merged Current Balance fields."""
    data = request.get_json(silent=True) or {}
    raw_list = data.get("msisdns") or []
    if not raw_list and request.form:
        raw_list = request.form.get("msisdns") or []
    service = IRStatusService()
    try:
        return jsonify(service.lookup_many(raw_list))
    except Exception as exc:
        logger.exception("IR Status bulk lookup failed")
        return jsonify({"success": False, "error": str(exc), "results": []}), 500


@ir_status_bp.route("/ir-status/api/ir-status/download-excel", methods=["POST"])
@ir_status_bp.route("/ir-status/api/download-excel", methods=["POST"])
@ir_status_bp.route("/ir-status/download-excel", methods=["POST"])
def download_ir_status_excel():
    """Download formatted single-subscriber IR Status workbook."""
    from web.routes.database import download_ir_status_excel as _legacy_download

    # Record activity history STARTED event
    ir_activity_id = record_activity(
        session,
        activity_type="Download",
        category="IR",
        input_filename=None,
    )

    try:
        result = _legacy_download()
        # Record activity history SUCCESS event
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename=None,
            activity_id=ir_activity_id,
        )
        return result
    except Exception as exc:
        logger.exception("IR Status Excel download failed")
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename=None,
            error_summary=str(exc),
            activity_id=ir_activity_id,
        )
        raise


@ir_status_bp.route("/ir-status/api/ir-status/download-bulk-excel", methods=["POST"])
@ir_status_bp.route("/ir-status/api/download-bulk-excel", methods=["POST"])
@ir_status_bp.route("/ir-status/download-bulk-excel", methods=["POST"])
def download_ir_status_bulk_excel():
    """Download bulk IR Status workbook."""
    from web.routes.database import download_ir_status_bulk_excel as _legacy_bulk_download

    # Record activity history STARTED event
    ir_bulk_activity_id = record_activity(
        session,
        activity_type="Download",
        category="IR",
        input_filename=None,
    )

    try:
        result = _legacy_bulk_download()
        # Record activity history SUCCESS event
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename=None,
            activity_id=ir_bulk_activity_id,
        )
        return result
    except Exception as exc:
        logger.exception("IR Status bulk Excel download failed")
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename=None,
            error_summary=str(exc),
            activity_id=ir_bulk_activity_id,
        )
        raise
