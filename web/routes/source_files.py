"""
Source Files management routes.

Handles single-slot uploads, multi-file bulk uploads with intelligent auto-slot mapping,
and local directory folder ingestion.
"""

import os
import logging
from pathlib import Path
from flask import Blueprint, request, redirect, url_for, flash, send_file, jsonify, session
from core.report_history import record_activity
from core.source_files import (
    SourceFileManager,
    SOURCE_SLOTS,
    LOCAL_IMPORT_DIR,
    match_filename_to_slot,
    create_custom_slot,
    delete_custom_slot,
    get_all_source_slots,
)

source_files_bp = Blueprint("source_files", __name__, url_prefix="/source-files")
logger = logging.getLogger(__name__)

manager = SourceFileManager()


def _wants_json() -> bool:
    """
    Return True only if client explicitly requested JSON via AJAX / XHR,
    NOT for standard browser HTML form submissions.
    """
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = request.headers.get("Accept", "")
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def _get_slot_display_name(slot_key: str) -> str:
    """Return friendly name for slot key."""
    slot_dict = next((s for s in SOURCE_SLOTS if s["key"] == slot_key), None)
    return slot_dict["name"] if slot_dict else slot_key


@source_files_bp.route("/upload", methods=["POST"])
def upload_file():
    """Single-slot upload supporting 1 or multiple files added to the same report."""
    slot_key = request.form.get("slot_key", "").strip()
    is_ajax = _wants_json()
    slot_name = _get_slot_display_name(slot_key)
    append_mode = request.form.get("mode", "append").strip().lower() != "replace"

    if not slot_key:
        msg = "Please select a target report name."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("dashboard.dashboard", team="ir"))

    raw_files = request.files.getlist("file")
    valid_files = [f for f in raw_files if f and f.filename]
    if not valid_files:
        msg = "No file selected. Please choose one or more ZIP, Excel (.xlsx, .xls) or CSV files."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("dashboard.dashboard", team="ir"))

    try:
        saved_metas = manager.save_files(slot_key, valid_files, append=append_mode)
        for saved_meta in saved_metas:
            try:
                record_activity(
                    session,
                    activity_type="Upload",
                    category="IR",
                    input_filename=saved_meta.get("original_filename"),
                )
            except Exception:
                pass
        if len(saved_metas) == 1:
            meta = saved_metas[0]
            msg = f"Successfully added '{meta['original_filename']}' ({meta['size_formatted']}) to {slot_name}."
        else:
            names = ", ".join(m["original_filename"] for m in saved_metas)
            msg = f"Successfully added {len(saved_metas)} files to {slot_name}: {names}."
        if is_ajax:
            return jsonify({"success": True, "message": msg, "meta": saved_metas[0], "files": saved_metas}), 200
        flash(msg, "success")
    except ValueError as e:
        msg = str(e)
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        msg = f"Failed to save file: {e}"
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 500
        flash(msg, "danger")

    return redirect(url_for("dashboard.dashboard", team="ir"))


@source_files_bp.route("/bulk-upload", methods=["POST"])
def bulk_upload():
    """
    Multi-file bulk upload: Upload all report files at once.
    Automatically matches filenames to their respective slots.
    """
    is_ajax = _wants_json()

    files = request.files.getlist("bulk_files")
    valid_files = [f for f in files if f.filename]

    if not valid_files:
        msg = "No files selected. Please choose one or more report files."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("dashboard.dashboard", team="ir"))

    mapped_results = []
    unmapped_files = []

    for f in valid_files:
        slot = match_filename_to_slot(f.filename)
        if slot:
            try:
                meta = manager.save_file(slot, f)
                slot_name = _get_slot_display_name(slot)
                try:
                    record_activity(
                        session,
                        activity_type="Upload",
                        category="IR",
                        input_filename=f.filename,
                    )
                except Exception:
                    pass
                mapped_results.append({
                    "filename": f.filename,
                    "slot": slot,
                    "slot_name": slot_name,
                    "size": meta["size_formatted"],
                })
            except Exception as e:
                logger.error(f"Error saving {f.filename} to {slot}: {e}")
                unmapped_files.append(f"{f.filename} (Save error: {e})")
        else:
            unmapped_files.append(f.filename)

    if mapped_results:
        slots_str = ", ".join([f"{m['slot_name']} ({m['filename']})" for m in mapped_results])
        flash(f"Bulk Upload Successful! Auto-mapped {len(mapped_results)} files: {slots_str}.", "success")

    if unmapped_files:
        unmapped_str = ", ".join(unmapped_files)
        flash(f"Could not auto-map {len(unmapped_files)} files: {unmapped_str}. Please upload those using their specific slot dropdown.", "warning")

    if is_ajax:
        return jsonify({
            "success": True,
            "mapped_count": len(mapped_results),
            "unmapped_count": len(unmapped_files),
            "mapped": mapped_results,
            "unmapped": unmapped_files,
        })

    return redirect(url_for("dashboard.dashboard", team="ir"))


@source_files_bp.route("/scan-folder", methods=["POST"])
def scan_folder():
    """Scan local import directory and auto-map files on disk."""
    res = manager.scan_and_ingest_local_folder()
    total = res["total_imported"]
    if total > 0:
        names = ", ".join([f"{_get_slot_display_name(m['slot'])} ({m['file']})" for m in res["mapped"]])
        flash(f"Scanned & Imported {total} files from local folder: {names}", "success")
    else:
        flash(f"No matchable report files found in local import folder: {LOCAL_IMPORT_DIR}. Put files there and click again.", "info")

    if res["unmapped"]:
        flash(f"Unmatched files in import folder: {', '.join(res['unmapped'])}", "warning")

    return redirect(url_for("dashboard.dashboard", team="ir"))


@source_files_bp.route("/open-import-folder", methods=["POST"])
def open_import_folder():
    """Open the local import directory in Windows File Explorer."""
    try:
        LOCAL_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(LOCAL_IMPORT_DIR.resolve()))
        flash(f"Opened local import folder: {LOCAL_IMPORT_DIR}", "info")
    except Exception as e:
        flash(f"Could not open folder: {e}", "danger")
    return redirect(url_for("dashboard.dashboard", team="ir"))


@source_files_bp.route("/download/<slot_key>")
@source_files_bp.route("/download/<slot_key>/<file_id>")
def download_file(slot_key: str, file_id: str = None):
    req_file_id = file_id or request.args.get("file_id")
    file_path = manager.get_file_path(slot_key, file_id=req_file_id)
    if not file_path:
        flash("Source file not found or not yet uploaded.", "warning")
        return redirect(url_for("dashboard.dashboard", team="ir"))

    file_meta = manager.get_file_meta(slot_key, file_id=req_file_id) or {}
    orig_name = file_meta.get("original_filename", file_path.name)
    try:
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename=orig_name,
        )
    except Exception:
        pass

    return send_file(
        file_path,
        as_attachment=True,
        download_name=orig_name,
    )


@source_files_bp.route("/delete/<slot_key>", methods=["POST"])
@source_files_bp.route("/delete/<slot_key>/<file_id>", methods=["POST"])
def delete_file(slot_key: str, file_id: str = None):
    is_ajax = _wants_json()
    req_file_id = file_id or request.form.get("file_id") or request.args.get("file_id")
    success = manager.delete_file(slot_key, file_id=req_file_id)
    slot_name = _get_slot_display_name(slot_key)

    if success:
        msg = f"Removed file from '{slot_name}'." if req_file_id else f"Removed all files for '{slot_name}'."
        if is_ajax:
            return jsonify({"success": True, "message": msg}), 200
        flash(msg, "info")
    else:
        msg = f"No file to remove for '{slot_name}'."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 404
        flash(msg, "warning")

    return redirect(url_for("dashboard.dashboard", team="ir"))


@source_files_bp.route("/delete-all", methods=["POST"])
def delete_all_files():
    """Delete all uploaded source files across all slots."""
    is_ajax = _wants_json()
    deleted_count = manager.delete_all_files()

    if deleted_count > 0:
        msg = f"Deleted all {deleted_count} uploaded source files."
        if is_ajax:
            return jsonify({"success": True, "deleted_count": deleted_count, "message": msg}), 200
        flash(msg, "info")
    else:
        msg = "No uploaded source files to delete."
        if is_ajax:
            return jsonify({"success": True, "deleted_count": 0, "message": msg}), 200
        flash(msg, "info")

    return redirect(url_for("dashboard.dashboard", team="ir"))


@source_files_bp.route("/create-slot", methods=["POST"])
def create_slot():
    """Create a new custom source file slot."""
    is_ajax = _wants_json()
    if request.is_json:
        data = request.get_json() or {}
        name = data.get("name", "").strip()
        category = data.get("category", "Custom").strip()
        description = data.get("description", "").strip()
        allowed_types = data.get("allowed_types", "ZIP, Excel, CSV").strip()
        icon = data.get("icon", "fa-file-lines").strip()
        keywords_raw = data.get("keywords", "")
    else:
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "Custom").strip()
        description = request.form.get("description", "").strip()
        allowed_types = request.form.get("allowed_types", "ZIP, Excel, CSV").strip()
        icon = request.form.get("icon", "fa-file-lines").strip()
        keywords_raw = request.form.get("keywords", "")

    if not name:
        msg = "Slot name is required."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("dashboard.dashboard", team="ir", view="source-files"))

    if isinstance(keywords_raw, list):
        keywords = [str(k).strip() for k in keywords_raw if str(k).strip()]
    elif isinstance(keywords_raw, str):
        keywords = [k.strip() for k in keywords_raw.split(",") if k.strip()]
    else:
        keywords = []

    try:
        new_slot = create_custom_slot(
            name=name,
            category=category or "Custom",
            description=description,
            allowed_types=allowed_types,
            icon=icon or "fa-file-lines",
            keywords=keywords,
        )
        msg = f"Custom source slot '{new_slot['name']}' created successfully!"
        if is_ajax:
            return jsonify({"success": True, "message": msg, "slot": new_slot}), 201
        flash(msg, "success")
    except ValueError as e:
        msg = str(e)
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")
    except Exception as e:
        logger.error(f"Failed to create custom slot: {e}")
        msg = f"Failed to create slot: {e}"
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 500
        flash(msg, "danger")

    return redirect(url_for("dashboard.dashboard", team="ir", view="source-files"))


@source_files_bp.route("/delete-slot/<slot_key>", methods=["POST"])
def delete_slot(slot_key: str):
    """Delete a custom source file slot and clean up its files."""
    is_ajax = _wants_json()
    slot_name = _get_slot_display_name(slot_key)
    success = delete_custom_slot(slot_key)

    if success:
        msg = f"Custom source slot '{slot_name}' was successfully deleted."
        if is_ajax:
            return jsonify({"success": True, "message": msg}), 200
        flash(msg, "info")
    else:
        msg = f"Custom slot '{slot_key}' could not be deleted or does not exist."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 404
        flash(msg, "warning")

    return redirect(url_for("dashboard.dashboard", team="ir", view="source-files"))


@source_files_bp.route("/status")
def status():
    return jsonify({
        "slots": manager.get_slots(),
        "stats": manager.get_stats(),
    })


@source_files_bp.route("/api/slots")
def api_slots():
    """Return JSON list of all available source slots."""
    return jsonify({
        "slots": get_all_source_slots(),
    })
