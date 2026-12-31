"""
File utility routes (download, open, etc.).
"""

import logging
import os
import sys
from pathlib import Path

from flask import Blueprint, abort, flash, redirect, url_for, send_file, request, session
from werkzeug.utils import secure_filename
from core.config import OUTPUT_DIR
from core.report_history import record_activity

files_bp = Blueprint("files", __name__)
logger = logging.getLogger(__name__)

_ALLOWED_DOWNLOAD_EXTENSIONS = {".xlsx", ".xls", ".csv", ".zip"}


def _resolve_safe_output_file(filename: str) -> Path | None:
    """Resolve a safe downloadable file strictly inside OUTPUT_DIR with an allowed extension."""
    clean_name = secure_filename(Path(filename or "").name)
    if not clean_name or clean_name != filename:
        return None
    if Path(clean_name).suffix.lower() not in _ALLOWED_DOWNLOAD_EXTENSIONS:
        return None
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        filepath = (OUTPUT_DIR / clean_name).resolve()
        output_resolved = OUTPUT_DIR.resolve()
        if filepath.parent != output_resolved:
            return None
        return filepath
    except (OSError, ValueError):
        return None


@files_bp.route("/download/<filename>")
def download(filename):
    filepath = _resolve_safe_output_file(filename)
    if filepath and filepath.is_file():
        category = "Payment" if "payment" in filepath.name.lower() else "IR"
        try:
            record_activity(
                session,
                activity_type="Download",
                category=category,
                input_filename=filepath.name,
            )
        except Exception:
            pass
        return send_file(filepath, as_attachment=True)
    logger.warning(f"Blocked or missing download request for: {filename!r}")
    abort(404)


@files_bp.route("/open_excel/<filename>", methods=["POST"])
def open_excel(filename):
    filepath = _resolve_safe_output_file(filename)

    if not filepath:
        flash("Access denied. Invalid file path.", "danger")
        logger.warning(f"Blocked open_excel request for unsafe filename: {filename!r}")
        return redirect(request.referrer or url_for("dashboard.dashboard"))

    if not filepath.is_file():
        flash("File not found.", "danger")
        return redirect(request.referrer or url_for("dashboard.dashboard"))

    try:
        if sys.platform == "win32":
            os.startfile(str(filepath))
            flash(f"Opening {filename}...", "success")
            logger.info(f"Opened Excel file: {filepath}")
        else:
            flash("Server cannot open files directly. Use the download link below.", "info")
            logger.info(f"Skipped os.startfile on non-Windows platform; file available at: {filepath}")
    except Exception as e:
        flash(f"Failed to open file: {e}", "danger")
        logger.error(f"Failed to open Excel file {filepath}: {e}")

    return redirect(request.referrer or url_for("dashboard.dashboard"))


@files_bp.route("/open_folder", methods=["POST"])
def open_folder():
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(OUTPUT_DIR))
            flash("Opening output folder...", "success")
            logger.info(f"Opened output folder: {OUTPUT_DIR}")
        else:
            flash("Server cannot open folders directly. Use the file list.", "info")
            logger.info(f"Skipped os.startfile on non-Windows platform; output dir: {OUTPUT_DIR}")
    except Exception as e:
        flash(f"Failed to open folder: {e}", "danger")
        logger.error(f"Failed to open output folder {OUTPUT_DIR}: {e}")

    return redirect(request.referrer or url_for("dashboard.dashboard"))
