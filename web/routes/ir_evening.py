"""Flask routes for IR Report (Evening) Outlook processor & interactive table workspace."""

import logging
from datetime import datetime, timedelta
from typing import Optional
from flask import Blueprint, jsonify, render_template, request, send_file, session

from core.exceptions import EmailReadError, FolderNotFoundError, OutlookConnectionError
from core.report_history import (
    record_activity,
    STATUS_SUCCESS,
    STATUS_FAILED,
)
from processes.ir_evening.rules import load_rules, reset_rules, save_rules
from processes.ir_evening.service import IREveningService, export_evening_excel

ir_evening_bp = Blueprint("ir_evening", __name__)
logger = logging.getLogger(__name__)


def _parse_datetime_flexible(raw_val: str, is_end: bool = False) -> Optional[datetime]:
    """Parse any user-provided datetime or date string into a Python datetime object."""
    val = (raw_val or "").strip()
    if not val:
        return None
    lower = val.lower()
    now = datetime.now()
    if lower == "today":
        return now.replace(hour=23, minute=59, second=59) if is_end else now.replace(hour=0, minute=0, second=0)
    if lower == "yesterday":
        y = now - timedelta(days=1)
        return y.replace(hour=23, minute=59, second=59) if is_end else y.replace(hour=0, minute=0, second=0)
    if lower == "now":
        return now

    clean_val = val.replace("T", " ")
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%d-%b-%Y %I:%M %p",
        "%d-%b-%Y %I:%M%p",
        "%d %b %Y %I:%M %p",
        "%d %b %Y %I:%M%p",
        "%d-%B-%Y %I:%M %p",
        "%d %B %Y %I:%M %p",
        "%b %d, %Y %I:%M %p",
        "%B %d, %Y %I:%M %p",
        "%d-%b-%Y %H:%M",
        "%d %b %Y %H:%M",
        "%Y-%m-%d %I:%M %p",
        "%d-%m-%Y %I:%M %p",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d.%m.%Y",
        "%d-%b-%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%Y%m%d",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(clean_val, fmt)
            if fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%Y%m%d"):
                dt = dt.replace(hour=23, minute=59, second=59) if is_end else dt.replace(hour=0, minute=0, second=0)
            return dt
        except ValueError:
            pass

    try:
        import pandas as pd
        pdt = pd.to_datetime(val, errors="coerce", dayfirst=True)
        if pd.notna(pdt):
            return pdt.to_pydatetime()
    except Exception:
        pass
    return None


def _normalize_date(raw_date: str) -> str:
    """Normalize any user-provided date string into standard YYYY-MM-DD format."""
    val = (raw_date or "").strip()
    if not val:
        return datetime.now().strftime("%Y-%m-%d")
    lower = val.lower()
    if lower in ("today", "current"):
        return datetime.now().strftime("%Y-%m-%d")
    if lower in ("yesterday", "prev", "previous"):
        return (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    # Common explicit formats to try
    date_formats = [
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%Y/%m/%d",
        "%d.%m.%Y",
        "%Y.%m.%d",
        "%d-%m-%y",
        "%d/%m/%y",
        "%Y%m%d",
        "%d %b %Y",
        "%d %B %Y",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%b %d %Y",
        "%B %d %Y",
    ]
    for fmt in date_formats:
        try:
            return datetime.strptime(val, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass

    # Fallback to pandas date parser if available
    try:
        import pandas as pd
        dt = pd.to_datetime(val, errors="coerce", dayfirst=True)
        if pd.notna(dt):
            return dt.strftime("%Y-%m-%d")
    except Exception:
        pass

    return ""


@ir_evening_bp.route("/ir-evening", methods=["GET"])
def ir_evening():
    now = datetime.now()
    today_start = now.strftime("%Y-%m-%dT00:00")
    today_now = now.strftime("%Y-%m-%dT%H:%M")
    return render_template(
        "ir_evening.html",
        selected_team="ir",
        default_date=now.strftime("%Y-%m-%d"),
        default_from=today_start,
        default_to=today_now,
    )


@ir_evening_bp.route("/ir-evening/api/status", methods=["GET"])
def api_outlook_status():
    """Live check of desktop Outlook COM connection and mailbox readiness."""
    try:
        info = IREveningService().check_connection()
        return jsonify({"status": "connected", **info})
    except (OutlookConnectionError, FolderNotFoundError, EmailReadError) as exc:
        logger.warning(f"Outlook status check failed: {exc}")
        return jsonify({"status": "error", "connected": False, "message": str(exc)}), 502
    except Exception as exc:
        logger.exception("Unexpected error during Outlook status check")
        return jsonify({"status": "error", "connected": False, "message": str(exc)}), 500


@ir_evening_bp.route("/ir-evening/api/run", methods=["POST"])
def api_run_evening():
    payload = request.get_json(silent=True) or {}

    raw_from = payload.get("date_from") or payload.get("from_date") or ""
    raw_to = payload.get("date_to") or payload.get("to_date") or ""
    raw_report_date = payload.get("report_date", "")
    start_time = str(payload.get("start_time") or "00:00").strip()
    end_time = str(payload.get("end_time") or "23:59").strip()
    custom_rules = payload.get("rules")

    scope = (payload.get("scope") or "inbox_sent").strip()
    if scope not in {"inbox_only", "inbox_subfolders", "inbox_sent", "all_subfolders"}:
        scope = "inbox_sent"

    service = IREveningService()

    if raw_from and raw_to:
        dt_from = _parse_datetime_flexible(raw_from, is_end=False)
        dt_to = _parse_datetime_flexible(raw_to, is_end=True)
        if not dt_from or not dt_to:
            return jsonify({"status": "error", "message": "Invalid date/time range. Please select valid From and To Date & Time."}), 400
        if dt_from > dt_to:
            dt_from, dt_to = dt_to, dt_from

        date_from_str = dt_from.strftime("%Y-%m-%d %H:%M")
        date_to_str = dt_to.strftime("%Y-%m-%d %H:%M")
        if dt_from.date() == dt_to.date():
            report_date = dt_from.strftime("%Y-%m-%d")
        else:
            report_date = f"{dt_from.strftime('%d-%b-%Y')} to {dt_to.strftime('%d-%b-%Y')}"
        start_time = dt_from.strftime("%H:%M")
        end_time = dt_to.strftime("%H:%M")
    else:
        report_date = _normalize_date(raw_report_date)
        if not report_date:
            return jsonify({"status": "error", "message": "Please select From and To Date & Time."}), 400
        date_from_str = f"{report_date} {start_time}"
        date_to_str = f"{report_date} {end_time}"

    if payload.get("async"):
        job_id = service.start_async_job(
            report_date=report_date,
            scope=scope,
            start_time=start_time,
            end_time=end_time,
            rules=custom_rules,
            date_from=date_from_str,
            date_to=date_to_str,
        )
        return jsonify({"status": "accepted", "job_id": job_id}), 202

    # Record activity history STARTED event
    ir_activity_id = record_activity(
        session,
        activity_type="Generate",
        category="IR",
        input_filename=None,
    )

    try:
        result = service.run_report(
            report_date=report_date,
            scope=scope,
            start_time=start_time,
            end_time=end_time,
            rules=custom_rules,
            date_from=date_from_str,
            date_to=date_to_str,
        )
        # Record activity history SUCCESS event
        record_activity(
            session,
            activity_type="Generate",
            category="IR",
            input_filename=None,
            activity_id=ir_activity_id,
        )
        return jsonify({"status": "success", "data": result})
    except (OutlookConnectionError, FolderNotFoundError, EmailReadError) as exc:
        logger.warning(f"Outlook error during IR Evening run: {exc}")
        record_activity(
            session,
            activity_type="Generate",
            category="IR",
            input_filename=None,
            error_summary=str(exc),
            activity_id=ir_activity_id,
        )
        return jsonify({"status": "error", "message": str(exc)}), 502
    except Exception as exc:
        logger.exception("Unexpected error during IR Evening run")
        record_activity(
            session,
            activity_type="Generate",
            category="IR",
            input_filename=None,
            error_summary=str(exc),
            activity_id=ir_activity_id,
        )
        return jsonify({"status": "error", "message": str(exc)}), 500


@ir_evening_bp.route("/ir-evening/api/rules", methods=["GET"])
def api_get_evening_rules():
    """Return currently active email parsing trigger rules."""
    return jsonify({"status": "success", "rules": load_rules()})


@ir_evening_bp.route("/ir-evening/api/rules", methods=["POST"])
def api_save_evening_rules():
    """Save updated email parsing trigger rules."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({
            "status": "error",
            "message": "Invalid rules payload. Please reload the page and try again.",
        }), 400
    try:
        updated = save_rules(payload)
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    except Exception as exc:
        logger.exception("Failed to save IR Evening rules")
        return jsonify({
            "status": "error",
            "message": f"Could not save rules: {exc}",
        }), 500
    return jsonify({
        "status": "success",
        "rules": updated,
        "message": "Email parsing rules saved successfully.",
    })


@ir_evening_bp.route("/ir-evening/api/rules/reset", methods=["POST"])
def api_reset_evening_rules():
    """Reset email parsing trigger rules to factory defaults."""
    defaults = reset_rules()
    return jsonify({
        "status": "success",
        "rules": defaults,
        "message": "Email parsing rules reset to factory defaults.",
    })


@ir_evening_bp.route("/ir-evening/api/progress/<job_id>", methods=["GET"])
def api_evening_progress(job_id: str):
    """Poll live Outlook folder scan progress and completed report data."""
    job = IREveningService.get_job_status(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Scan job not found or expired."}), 404
    return jsonify(job)


@ir_evening_bp.route("/ir-evening/download/<run_id>", methods=["GET"])
def download_evening_excel(run_id: str):
    cached = IREveningService.get_cached_run(run_id)
    if not cached:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Report session expired or not found. Please click Run again.",
                }
            ),
            404,
        )

    out_path = IREveningService.get_output_path(
        report_date=cached.get("report_date", "report"),
        run_id=run_id,
    )
    export_evening_excel(cached, out_path)
    return send_file(
        str(out_path),
        as_attachment=True,
        download_name=out_path.name,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
