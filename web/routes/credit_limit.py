"""
Credit Limit route.
"""

import logging
import threading
from datetime import datetime
from pathlib import Path

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify

from processes.credit_limit.service import CreditLimitProcess
from processes.credit_limit.progress_tracker import (
    create_job as create_cl_job,
    get_progress as get_cl_progress,
    mark_completed as mark_cl_completed,
    mark_error as mark_cl_error,
)
from processes.credit_limit.models import ProcessingStatus
from core.config import MAX_EMAILS_PER_RUN
from processes.credit_limit.rules import (
    load_credit_limit_rules,
    reset_credit_limit_rules,
    save_credit_limit_rules,
)

credit_limit_bp = Blueprint("credit_limit", __name__)
logger = logging.getLogger(__name__)


def _parse_datetime_str(value: str) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
        return dt.strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return value


@credit_limit_bp.route("/credit-limit", methods=["GET", "POST"])
def credit_limit():
    if request.method == "POST":
        date_from = _parse_datetime_str(request.form.get("date_from", ""))
        date_to = _parse_datetime_str(request.form.get("date_to", ""))
        output_filename = request.form.get("output_filename", "").strip()
        max_emails = request.form.get("max_emails", "").strip()
        try:
            max_emails = int(max_emails) if max_emails else MAX_EMAILS_PER_RUN
        except ValueError:
            flash("Invalid max emails value. Using default.", "warning")
            max_emails = MAX_EMAILS_PER_RUN

        if not date_from or not date_to:
            flash("Please provide both From and To date/time.", "warning")
            return render_template("credit_limit.html", result=None, selected_team="ir")

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if not output_filename:
            output_filename = f"credit_limit_{timestamp}.xlsx"
        elif not output_filename.lower().endswith(".xlsx"):
            output_filename += ".xlsx"

        progress_state = create_cl_job(total_emails=0)
        job_id = progress_state.job_id
        process = CreditLimitProcess()

        def _run():
            try:
                result = process.process(
                    date_from=date_from,
                    date_to=date_to,
                    max_emails=max_emails,
                    output_filename=output_filename,
                )
                mark_cl_completed(
                    job_id,
                    output_path=result.get("output_path", ""),
                    filename=result.get("filename", ""),
                    total_emails=result.get("total_emails", 0),
                    processed_emails=result.get("processed_emails", 0),
                    total_numbers=result.get("total_rows", 0),
                    unique_numbers=result.get("unique_msisdns", 0),
                    tk200_emails=result.get("tk200_emails", []),
                    unmatched_emails=result.get("unmatched_emails", []),
                )
            except Exception as e:
                logger.error(f"Async Credit Limit processing failed for job {job_id}: {e}")
                mark_cl_error(job_id, str(e))

        thread = threading.Thread(target=_run, daemon=True)
        thread.start()

        return render_template(
            "credit_limit.html",
            result=None,
            job_id=job_id,
            output_filename=output_filename,
            selected_team="ir",
        )

    job_id = request.args.get("job_id", "").strip()
    result = None
    if job_id:
        state = get_cl_progress(job_id)
        if state and state.status == ProcessingStatus.COMPLETED:
            result = {
                "total_emails": state.total_emails,
                "processed_emails": state.processed_emails,
                "total_rows": state.total_numbers,
                "unique_msisdns": state.unique_numbers,
                "output_path": state.output_path,
                "filename": state.filename,
                "tk200_emails": state.tk200_emails,
                "unmatched_emails": state.unmatched_emails,
            }

    return render_template("credit_limit.html", result=result, job_id=job_id or None, selected_team="ir")


@credit_limit_bp.route("/credit-limit/progress/<job_id>")
def credit_limit_progress(job_id: str):
    state = get_cl_progress(job_id)
    if not state:
        return {"error": "Job not found"}, 404
    return state.to_dict()


@credit_limit_bp.route("/credit-limit/download/<job_id>")
def credit_limit_download(job_id: str):
    from pathlib import Path
    import os

    state = get_cl_progress(job_id)
    if not state or state.status != ProcessingStatus.COMPLETED:
        flash("Report is not ready yet. Please wait and try again.", "warning")
        return redirect(url_for("credit_limit.credit_limit"))

    if not state.output_path or not state.filename:
        flash("No output file was generated for this job.", "warning")
        return redirect(url_for("credit_limit.credit_limit"))

    from core.config import OUTPUT_DIR
    file_path = Path(state.output_path)
    if not file_path.exists() or not str(file_path.resolve()).startswith(str(OUTPUT_DIR.resolve()) + os.sep):
        flash("Generated file not found or access denied.", "danger")
        return redirect(url_for("credit_limit.credit_limit"))

    return __import__("flask").send_file(
        file_path,
        as_attachment=True,
        download_name=state.filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@credit_limit_bp.route("/credit-limit/api/rules", methods=["GET"])
def api_get_credit_limit_rules():
    """Return currently active accept and ignore rules for credit limit scanning."""
    return jsonify({"status": "success", "rules": load_credit_limit_rules()})


@credit_limit_bp.route("/credit-limit/api/rules", methods=["POST"])
def api_save_credit_limit_rules():
    """Save updated accept and ignore rules for credit limit scanning."""
    payload = request.get_json(silent=True) or {}
    updated = save_credit_limit_rules(payload)
    return jsonify({
        "status": "success",
        "rules": updated,
        "message": "Credit Limit rules saved successfully.",
    })


@credit_limit_bp.route("/credit-limit/api/rules/reset", methods=["POST"])
def api_reset_credit_limit_rules():
    """Reset credit limit rules to factory defaults."""
    defaults = reset_credit_limit_rules()
    return jsonify({
        "status": "success",
        "rules": defaults,
        "message": "Credit Limit rules reset to factory defaults.",
    })
