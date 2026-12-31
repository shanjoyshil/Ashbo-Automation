"""
Central Operations Database Management Routes.

Provides unified management for:
1. Robi Roaming Subscribers Database
2. Airtel IR Local Info Database
3. Local Auto Debit Database
4. Database Passwords & Security Management
5. IR Status Generator & Central Database Lookup

Consolidates records into Database.xlsx, feeds IR Unbill automatically,
and exposes live lookup and VLOOKUP enrichment for Report Modules & Downloads.
"""

import io
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
from flask import Blueprint, jsonify, render_template, request, send_file, flash, redirect, url_for
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side
import pandas as pd

from core.audit import record_audit_event
from core.report_history import (
    record_activity,
    STATUS_SUCCESS,
    STATUS_FAILED,
)
from processes.ir_unbill.service import (
    IRUnbillService,
    SLOT_DEFINITIONS,
    DATABASE_COLUMNS,
    DATABASE_DIR,
    _format_msisdn,
    _clean_str,
)
from core.security import sanitize_formula_value, mask_card_number

logger = logging.getLogger(__name__)
database_bp = Blueprint("database", __name__, url_prefix="/database")


def _wants_json() -> bool:
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = request.headers.get("Accept", "")
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def generate_ir_status_workbook(rows: List[tuple]) -> io.BytesIO:
    """Generate professional 2-column IR Status Excel workbook with thin black borders."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "IR Status"
    ws.views.sheetView[0].showGridLines = True

    thin_border = Border(
        left=Side(style="thin", color="000000"),
        right=Side(style="thin", color="000000"),
        top=Side(style="thin", color="000000"),
        bottom=Side(style="thin", color="000000"),
    )
    font_bold = Font(name="Calibri", size=9, bold=True)
    font_regular = Font(name="Calibri", size=9)
    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 46

    for r_idx, (param, val) in enumerate(rows, start=1):
        cell_a = ws.cell(row=r_idx, column=1, value=param)
        cell_b = ws.cell(row=r_idx, column=2, value=str(val) if val is not None else "")

        cell_a.font = font_bold if r_idx == 1 else font_regular
        cell_a.alignment = align_center
        cell_a.border = thin_border

        cell_b.font = font_regular
        cell_b.alignment = align_center
        cell_b.border = thin_border
        ws.row_dimensions[r_idx].height = 22

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


@database_bp.route("", methods=["GET"])
def database_view():
    """Main Central Operations Database Hub workspace."""
    # IR Status now lives in its own standalone section; keep legacy links working.
    if request.args.get("tab", "").strip().lower() == "ir-status":
        return redirect(url_for("ir_status.ir_status"), code=302)

    service = IRUnbillService()
    manifest = service.get_manifest()
    sources = manifest.get("sources", {})
    db_meta = manifest.get("database") or {}

    robi_meta = sources.get("roaming_subscribers")
    airtel_meta = sources.get("airtel_roaming")
    autodebit_meta = sources.get("local_auto_debit")

    excel_passwords = manifest.get("excel_passwords") or {"robi": "", "airtel": ""}
    if not isinstance(excel_passwords, dict):
        excel_passwords = {"robi": "", "airtel": ""}
    excel_password = manifest.get("excel_password") or ""

    # Load preview sample records if database exists
    preview_rows = []
    db_file = DATABASE_DIR / "Database.xlsx"
    if db_file.exists():
        try:
            df = service.get_database_df()
            if df is not None and not df.empty:
                preview_rows = df.head(50).fillna("").to_dict(orient="records")
        except Exception as e:
            logger.warning(f"Could not load database preview: {e}")

    active_tab = request.args.get("tab", "hub")

    return render_template(
        "database_hub.html",
        selected_team="ir",
        manifest=manifest,
        robi_meta=robi_meta,
        airtel_meta=airtel_meta,
        autodebit_meta=autodebit_meta,
        db_meta=db_meta,
        preview_rows=preview_rows,
        columns=DATABASE_COLUMNS + ["Brand"],
        total_records=db_meta.get("total_records", len(preview_rows)),
        robi_count=db_meta.get("robi_count", 0),
        airtel_count=db_meta.get("airtel_count", 0),
        autodebit_count=db_meta.get("autodebit_count", 0),
        excel_passwords=excel_passwords,
        excel_password=excel_password,
        active_tab=active_tab,
    )


@database_bp.route("/ir-status", methods=["GET"])
def ir_status_view():
    """Legacy shortcut route; IR Status is now a standalone section."""
    return redirect(url_for("ir_status.ir_status"), code=302)


@database_bp.route("/upload/<slot_key>", methods=["POST"])
def upload_database_source(slot_key: str):
    """Upload one of the 3 central database sources and auto-merge Database.xlsx."""
    is_ajax = _wants_json()
    allowed_slots = {"roaming_subscribers", "airtel_roaming", "local_auto_debit"}
    if slot_key not in allowed_slots:
        msg = f"Invalid database slot: '{slot_key}'."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("database.database_view"))

    if "file" not in request.files:
        msg = "No file uploaded."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("database.database_view"))

    file_obj = request.files["file"]
    if not file_obj or not file_obj.filename:
        msg = "No file selected."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("database.database_view"))

    # Record activity history STARTED event
    upload_activity_id = record_activity(
        session,
        activity_type="Upload",
        category="IR",
        input_filename=file_obj.filename,
    )

    service = IRUnbillService()
    try:
        # Check custom password or fallback to saved brand password
        custom_pwd = (
            request.form.get("password")
            or request.headers.get("X-Excel-Password")
            or service.get_slot_password(slot_key)
        )
        meta = service.upload_source(slot_key, file_obj, password=custom_pwd)
        db_meta = service.merge_database()

        # Record activity history SUCCESS event
        record_activity(
            session,
            activity_type="Upload",
            category="IR",
            input_filename=secure_filename(file_obj.filename),
            duration_ms=0,
            activity_id=upload_activity_id,
        )

        slot_label = SLOT_DEFINITIONS.get(slot_key, {}).get("name", slot_key)
        msg = (
            f"Successfully uploaded '{meta['original_filename']}' to {slot_label}. "
            f"Consolidated Database refreshed with {db_meta.get('total_records', 0):,} records."
        )
        if is_ajax:
            return jsonify({
                "success": True,
                "message": msg,
                "meta": meta,
                "database_meta": db_meta,
            }), 200
        flash(msg, "success")
    except Exception as e:
        logger.error(f"Error uploading database source {slot_key}: {e}")
        msg = str(e)
        # Record activity history FAILED event
        record_activity(
            session,
            activity_type="Upload",
            category="IR",
            input_filename=secure_filename(file_obj.filename),
            error_summary=str(e),
            activity_id=upload_activity_id,
        )
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")

    return redirect(url_for("database.database_view"))


@database_bp.route("/set-brand-password", methods=["POST"])
def set_brand_password():
    """Save password specifically for Robi or Airtel Excel file in database."""
    data = request.get_json(silent=True) or request.form
    brand = str(data.get("brand") or "").strip().lower()
    password = str(data.get("password") or "").strip()
    if not brand:
        if _wants_json():
            return jsonify({"success": False, "error": "Brand is required."}), 400
        flash("Brand is required to save password.", "warning")
        return redirect(url_for("database.database_view"))

    service = IRUnbillService()
    pwds = service.set_brand_password(brand, password)
    if _wants_json():
        return jsonify({"success": True, "brand": brand, "passwords": pwds})
    flash(f"Password saved for {brand.capitalize()} database.", "success")
    return redirect(url_for("database.database_view"))


@database_bp.route("/set-excel-password", methods=["POST"])
def set_excel_password():
    """Save global/master password for protected Excel files."""
    data = request.get_json(silent=True) or request.form
    password = str(data.get("password") or "").strip()
    service = IRUnbillService()
    saved = service.set_excel_password(password)
    if _wants_json():
        return jsonify({"success": True, "password_saved": bool(saved)})
    flash("Master database password saved.", "success")
    return redirect(url_for("database.database_view"))


@database_bp.route("/merge", methods=["POST"])
def re_merge_database():
    """Manually trigger consolidation of all uploaded databases."""
    is_ajax = _wants_json()
    service = IRUnbillService()
    try:
        db_meta = service.merge_database()
        record_audit_event(
            "merge_central_database",
            "database",
            "Database.xlsx",
            details={"total_records": db_meta.get("total_records", 0)},
        )
        msg = f"Consolidated Database successfully updated! Total: {db_meta.get('total_records', 0):,} subscribers."
        if is_ajax:
            return jsonify({"success": True, "message": msg, "database_meta": db_meta}), 200
        flash(msg, "success")
    except Exception as e:
        logger.error(f"Failed to merge database: {e}")
        msg = str(e)
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")

    return redirect(url_for("database.database_view"))


@database_bp.route("/delete/<slot_key>", methods=["POST"])
def delete_database_source(slot_key: str):
    """Delete a database source and re-consolidate remaining data."""
    is_ajax = _wants_json()
    service = IRUnbillService()
    try:
        service.delete_source(slot_key)
        # Attempt re-merge if remaining sources exist
        manifest = service.get_manifest()
        sources = manifest.get("sources", {})
        has_other = any(sources.get(k) for k in ("roaming_subscribers", "airtel_roaming", "local_auto_debit"))
        if has_other:
            service.merge_database()

        slot_label = SLOT_DEFINITIONS.get(slot_key, {}).get("name", slot_key)
        msg = f"Removed source file for '{slot_label}'."
        if is_ajax:
            return jsonify({"success": True, "message": msg}), 200
        flash(msg, "info")
    except Exception as e:
        logger.error(f"Failed to delete source {slot_key}: {e}")
        msg = str(e)
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")

    return redirect(url_for("database.database_view"))


@database_bp.route("/download")
def download_database():
    """Download consolidated Database.xlsx file."""
    db_file = DATABASE_DIR / "Database.xlsx"
    if not db_file.exists():
        flash("Consolidated Database.xlsx not generated yet. Please upload Robi, Airtel, or Local Auto Debit sources first.", "warning")
        return redirect(url_for("database.database_view"))

    # Record activity history STARTED event
    dl_activity_id = record_activity(
        session,
        activity_type="Download",
        category="IR",
        input_filename="Database.xlsx",
    )

    try:
        result = send_file(
            str(db_file),
            as_attachment=True,
            download_name="Database.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        # Record activity history SUCCESS event
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename="Database.xlsx",
            activity_id=dl_activity_id,
        )
        return result
    except Exception as exc:
        logger.exception("Database download failed")
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename="Database.xlsx",
            error_summary=str(exc),
            activity_id=dl_activity_id,
        )
        flash("Database download failed.", "danger")
        return redirect(url_for("database.database_view"))


@database_bp.route("/search")
def search_database():
    """Interactive live search across the consolidated database."""
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({"results": [], "total": 0})

    service = IRUnbillService()
    df = service.get_database_df()
    if df is None or df.empty:
        return jsonify({"results": [], "total": 0, "message": "Database is empty."})

    # Search by MSISDN, Master Account, Account Number, or Company Name
    clean_q = _clean_str(query)
    q_digits = "".join(filter(str.isdigit, clean_q))

    mask = pd.Series([False] * len(df), index=df.index)
    if q_digits and len(q_digits) >= 4:
        msisdn_series = df["MSISDN"].fillna("").astype(str)
        mask = mask | msisdn_series.str.contains(q_digits, na=False)

    for col in ("Master Account", "Company Name", "Account Number", "C. Holder Name", "BANK"):
        if col in df.columns:
            mask = mask | df[col].fillna("").astype(str).str.contains(clean_q, case=False, na=False)

    matched = df[mask].head(100).fillna("")
    results = matched.to_dict(orient="records")
    return jsonify({
        "results": results,
        "total": int(mask.sum()),
        "query": query,
    })


@database_bp.route("/api/lookup-msisdn")
def api_lookup_msisdn():
    """Lookup MSISDN/Account # in Central Database + mapped Current Balance fields.

    Backward-compatible legacy endpoint; the IR Status workspace has its own
    /ir-status/api/lookup-msisdn route with the same merged result.
    """
    raw_query = request.args.get("msisdn", "").strip() or request.args.get("q", "").strip()
    if not raw_query:
        return jsonify({"found": False, "error": "No MSISDN or Account # provided."}), 400
    try:
        from processes.ir_status.service import IRStatusService

        result = IRStatusService().lookup_single(raw_query)
        if not result.get("found") and "message" not in result:
            result["message"] = f"No record matching '{raw_query}' found in Central Database."
        return jsonify(result)
    except Exception as exc:
        logger.exception("Database lookup failed")
        return jsonify({"found": False, "query": raw_query, "error": str(exc)}), 500


@database_bp.route("/api/lookup-msisdns", methods=["POST"])
def api_lookup_msisdns():
    """Bulk lookup multiple MSISDNs (legacy endpoint, merged with Current Balance)."""
    data = request.get_json(silent=True) or {}
    raw_list = data.get("msisdns") or []
    if isinstance(raw_list, str):
        import re

        raw_list = [m.strip() for m in re.split(r"[,\s\r\n]+", raw_list) if m.strip()]
    try:
        from processes.ir_status.service import IRStatusService

        return jsonify(IRStatusService().lookup_many(raw_list))
    except Exception as exc:
        logger.exception("Database bulk lookup failed")
        return jsonify({"success": False, "error": str(exc), "results": []}), 500


@database_bp.route("/api/ir-status/download-bulk-excel", methods=["POST"])
def download_ir_status_bulk_excel():
    """Fill the active M_IR Status template with multiple subscriber records."""
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    items = data.get("items") or data.get("results") or data.get("rows") or []
    if not items:
        return download_ir_status_excel()

    from processes.ir_status.service import IRStatusService

    service = IRStatusService()
    bio, filename = service.export_template_workbook(
        items, filename_hint=f"Bulk_{len(items)}"
    )
    return send_file(
        bio,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@database_bp.route("/api/ir-status/download-excel", methods=["POST"])
def download_ir_status_excel():
    """Fill the active M_IR Status template with a single subscriber record."""
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    items = data.get("items") or data.get("results") or data.get("rows")
    if not isinstance(items, list) or not items:
        items = [data]
    msisdn = str(data.get("msisdn") or "").strip() or "Report"

    from processes.ir_status.service import IRStatusService

    service = IRStatusService()
    bio, filename = service.export_template_workbook(items, filename_hint=msisdn)
    return send_file(
        bio,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@database_bp.route("/api/summary")
def database_summary():
    """Return status summary of the central database."""
    service = IRUnbillService()
    manifest = service.get_manifest()
    db_meta = manifest.get("database") or {}
    sources = manifest.get("sources", {})
    return jsonify({
        "ready": (DATABASE_DIR / "Database.xlsx").exists(),
        "total_records": db_meta.get("total_records", 0),
        "robi_count": db_meta.get("robi_count", 0),
        "airtel_count": db_meta.get("airtel_count", 0),
        "autodebit_count": db_meta.get("autodebit_count", 0),
        "has_robi": bool(sources.get("roaming_subscribers")),
        "has_airtel": bool(sources.get("airtel_roaming")),
        "has_autodebit": bool(sources.get("local_auto_debit")),
        "generated_at": db_meta.get("generated_at", ""),
    })
