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
    """Direct shortcut route to IR Status tab inside Database Hub."""
    return redirect(url_for("database.database_view", tab="ir-status"))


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

    return send_file(
        str(db_file),
        as_attachment=True,
        download_name="Database.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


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
    """Lookup MSISDN or Account # in the Central Database to auto-populate Customer Profile and IR Status."""
    raw_query = request.args.get("msisdn", "").strip() or request.args.get("q", "").strip()
    if not raw_query:
        return jsonify({"found": False, "error": "No MSISDN or Account # provided."}), 400

    digits = "".join(filter(str.isdigit, raw_query))
    norm_msisdn = _format_msisdn(raw_query)
    if not norm_msisdn and digits:
        norm_msisdn = "880" + digits[-10:] if len(digits) >= 10 else digits

    service = IRUnbillService()
    df = service.get_database_df()
    if df is None or df.empty:
        return jsonify({
            "found": False,
            "query": raw_query,
            "message": "Central Database is empty or unmerged."
        })

    match = pd.DataFrame()

    # 1. Match by formatted MSISDN or ending digits
    if "MSISDN" in df.columns:
        db_msisdns = df["MSISDN"].fillna("").astype(str).str.strip()
        if norm_msisdn:
            match = df[db_msisdns == norm_msisdn]
        if match.empty and digits and len(digits) >= 6:
            last10 = digits[-10:] if len(digits) >= 10 else digits
            match = df[db_msisdns.str.endswith(last10)]

    # 2. Match by Account Number
    if match.empty and "Account Number" in df.columns and digits:
        db_acc = df["Account Number"].fillna("").astype(str).str.strip()
        match = df[db_acc.str.contains(raw_query, regex=False) | db_acc.str.contains(digits, regex=False)]

    # 3. Match by Master Account
    if match.empty and "Master Account" in df.columns and digits:
        db_master = df["Master Account"].fillna("").astype(str).str.strip()
        match = df[db_master.str.contains(raw_query, regex=False) | db_master.str.contains(digits, regex=False)]

    # 4. Match by Company Name or C. Holder Name
    if match.empty and len(raw_query) >= 3:
        if "Company Name" in df.columns:
            match = df[df["Company Name"].fillna("").astype(str).str.contains(raw_query, case=False, regex=False)]
        if match.empty and "C. Holder Name" in df.columns:
            match = df[df["C. Holder Name"].fillna("").astype(str).str.contains(raw_query, case=False, regex=False)]

    if not match.empty:
        row = match.iloc[0].to_dict()
        row_msisdn = str(row.get("MSISDN") or norm_msisdn or raw_query).strip()
        acc_no = str(row.get("Account Number") or "").strip()
        master_acc = str(row.get("Master Account") or "").strip()
        comp_name = str(row.get("Company Name") or "").strip()
        holder_name = str(row.get("C. Holder Name") or "").strip()
        display_name = comp_name or holder_name or master_acc or "Corporate Subscriber"
        contact_name = holder_name or comp_name or "Authorized Subscriber"
        
        # Card & Expiry resolution with Single App and Card Expired support
        from processes.ir_unbill.service import is_card_expired
        card_no_raw = str(row.get("Card No") or "").strip()
        expiry = str(row.get("Expiry") or "").strip()
        bank = str(row.get("BANK") or "").strip()

        is_no_card = not card_no_raw or card_no_raw.lower() in ("nan", "none", "n/a", "single app", "")
        if is_no_card:
            card_no_val = "Single App"
            card_no_display = "Single App"
            card_status = "Single App"
            card_expired = False
            if not expiry or expiry.lower() in ("nan", "none", ""):
                expiry = "N/A"
            if not bank or bank.lower() in ("nan", "none", ""):
                bank = "N/A"
        else:
            card_no_val = card_no_raw
            card_digits = "".join(filter(str.isdigit, card_no_raw))
            if len(card_digits) >= 4:
                card_no_display = f"**** {card_digits[-4:]}"
            else:
                card_no_display = card_no_raw

            card_expired, _ = is_card_expired(expiry)
            if card_expired:
                card_status = "Card Expired"
            else:
                card_status = str(row.get("Card/Deduction Status") or row.get("Card Status") or "Active").strip()
                if not card_status or card_status.lower() in ("nan", "none", "n/a", ""):
                    card_status = "Active"

        brand_val = str(row.get("Brand") or "").strip()
        if not brand_val:
            brand_val = "Airtel" if ("016" in row_msisdn or "airtel" in comp_name.lower()) else "Robi"
        operator_display = brand_val.upper()

        phone_digits = "".join(filter(str.isdigit, row_msisdn))
        email_handle = phone_digits[-10:] if len(phone_digits) >= 10 else "subscriber"
        email_display = f"{email_handle}@{brand_val.lower()}.com"

        return jsonify({
            "found": True,
            "query": raw_query,
            "msisdn": row_msisdn,
            "account_number": acc_no or "201031568",
            "master_account": master_acc or "900018044",
            "company_name": comp_name or display_name,
            "account_name": display_name,
            "contact_name": contact_name,
            "parent_account": f"Mr {display_name}",
            "card_no": card_no_val,
            "card_no_display": card_no_display,
            "card_no_masked": card_no_display,
            "expiry": expiry,
            "bank": bank,
            "card_status": card_status,
            "card_expired": card_expired,
            "is_single_app": is_no_card,
            "brand": brand_val,
            "operator": operator_display,
            "status": "Active",
            "account_type": "Corporate Individual" if comp_name else "Individual",
            "account_sub_type": "Corporate Individual" if comp_name else "Individual",
            "account_class": brand_val,
            "credit_policy": "LIFE CYCLE",
            "dunning_flag": "Y",
            "dunning_class": "32 days life Cycle",
            "taxing_model": "Robi Standard CPS",
            "redlist_flag": "N",
            "nationality": "Bangladesh",
            "organization": "Default Organization",
            "email": email_display,
            "handset_5g": "Y",
            "handset_esim": "Y",
            "esim_status": "N",
            "do_not_bar": "No Data Found",
            "recent_complaints": "No Data Found",
            "data_pack_expiry": "No data pack expiring soon",
            "ir_service_status": "Active",
            "hlr_status": "Active",
            "cbs_status": "Active",
            "ir_data_plan": "RoamData_weekly_4GB+30min_tk1399_CP",
            "current_balance": "0",
            "ir_unbilled": "0",
            "credit_exposure": "0",
            "write_off_amount": "N/A",
            "initial_credit_limit": "5000",
            "deposit_amount": "0",
            "total_credit_limit": "5000",
            "open_invoices": "0",
            "barring_reason": "N/A",
            "raw_match_count": len(match)
        })
    else:
        return jsonify({
            "found": False,
            "query": raw_query,
            "msisdn": norm_msisdn or raw_query,
            "message": f"No record matching '{raw_query}' found in Central Database."
        })


@database_bp.route("/api/lookup-msisdns", methods=["POST"])
def api_lookup_msisdns():
    """Bulk lookup multiple MSISDNs in Central Database."""
    import re
    data = request.get_json(silent=True) or {}
    raw_list = data.get("msisdns") or []
    if isinstance(raw_list, str):
        raw_list = [m.strip() for m in re.split(r"[,\s\r\n]+", raw_list) if m.strip()]

    service = IRUnbillService()
    df = service.get_database_df()

    db_map: Dict[str, Dict[str, Any]] = {}
    from processes.ir_unbill.service import is_card_expired
    if df is not None and not df.empty and "MSISDN" in df.columns:
        for _, row in df.iterrows():
            m_str = str(row.get("MSISDN") or "").strip()
            digits = "".join(filter(str.isdigit, m_str))
            norm = _format_msisdn(m_str) or ("880" + digits[-10:] if len(digits) >= 10 else digits)
            
            c_raw = str(row.get("Card No") or "").strip()
            exp_raw = str(row.get("Expiry") or "").strip()
            bank_raw = str(row.get("BANK") or "").strip()

            if not c_raw or c_raw.lower() in ("nan", "none", "n/a", "single app", ""):
                c_val = "Single App"
                c_status = "Single App"
                exp_raw = "N/A"
                bank_raw = "N/A"
            else:
                c_digits = "".join(filter(str.isdigit, c_raw))
                c_val = f"**** {c_digits[-4:]}" if len(c_digits) >= 4 else c_raw
                exp_bool, _ = is_card_expired(exp_raw)
                if exp_bool:
                    c_status = "Card Expired"
                else:
                    c_status = str(row.get("Card/Deduction Status") or row.get("Card Status") or "Active").strip()
                    if not c_status or c_status.lower() in ("nan", "none", "n/a", ""):
                        c_status = "Active"

            row_dict = {
                "company_name": str(row.get("Company Name") or row.get("C. Holder Name") or row.get("Master Account") or "").strip(),
                "card_no": c_val,
                "expiry": exp_raw,
                "bank": bank_raw,
                "card_status": c_status,
                "brand": str(row.get("Brand") or "").strip(),
                "master_account": str(row.get("Master Account") or "").strip(),
            }
            if norm:
                db_map[norm] = row_dict
            if len(digits) >= 10:
                db_map[digits[-10:]] = row_dict

    results = []
    seen = set()
    for item in raw_list:
        item_str = str(item).strip()
        if not item_str:
            continue
        digits = "".join(filter(str.isdigit, item_str))
        norm = _format_msisdn(item_str) or ("880" + digits[-10:] if len(digits) >= 10 else digits)
        last10 = digits[-10:] if len(digits) >= 10 else digits

        if norm in seen:
            continue
        seen.add(norm)

        match_data = db_map.get(norm) or db_map.get(last10)
        if match_data:
            results.append({
                "msisdn": norm,
                "found": True,
                **match_data
            })
        else:
            results.append({
                "msisdn": norm,
                "found": False,
                "company_name": "",
                "card_no": "Single App",
                "expiry": "N/A",
                "bank": "N/A",
                "card_status": "Single App",
                "brand": "",
                "master_account": "",
            })

    return jsonify({
        "success": True,
        "count": len(results),
        "results": results,
    })


@database_bp.route("/api/ir-status/download-bulk-excel", methods=["POST"])
def download_ir_status_bulk_excel():
    """Generate and download Excel workbook for multiple MSISDNs."""
    data = request.get_json(silent=True) or {}
    items = data.get("items") or []
    if not items:
        return download_ir_status_excel()

    wb = openpyxl.Workbook()
    ws_all = wb.active
    ws_all.title = "All_Subscribers_Status"
    ws_all.views.sheetView[0].showGridLines = True

    headers = [
        "MSISDN", "Company/Owner Name", "IR Service Status", "HLR Status (Roaming)",
        "Roaming CBS Bill Summery Status", "IR Data Plan", "Current Balance BDT",
        "IR Unbilled BDT", "Credit Exposure BDT", "Write Off Amount (If Any)",
        "Initial Credit Limit", "Deposit Amount", "Total Credit Limit (SD+ Initial Limit)",
        "Card No", "Expiry", "Bank", "Number of open invoices", "Barring Reason",
        "Card/Deduction Status"
    ]
    ws_all.append(headers)

    header_fill = openpyxl.styles.PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = openpyxl.styles.Font(name="Calibri", size=9, bold=True, color="FFFFFF")
    header_align = openpyxl.styles.Alignment(horizontal="center", vertical="center", wrap_text=True)

    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    for cell in ws_all[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_align
        cell.border = thin_border

    data_font = openpyxl.styles.Font(name="Calibri", size=9)
    for item in items:
        row_vals = [
            str(item.get("msisdn") or "").strip(),
            str(item.get("company_name") or "").strip(),
            str(item.get("ir_service_status") or "Active").strip(),
            str(item.get("hlr_status") or "Active").strip(),
            str(item.get("cbs_status") or "Active").strip(),
            str(item.get("ir_data_plan") or "").strip(),
            str(item.get("current_balance") or "0").strip(),
            str(item.get("ir_unbilled") or "0").strip(),
            str(item.get("credit_exposure") or "0").strip(),
            str(item.get("write_off_amount") or "N/A").strip(),
            str(item.get("initial_credit_limit") or "5000").strip(),
            str(item.get("deposit_amount") or "0").strip(),
            str(item.get("total_credit_limit") or "5000").strip(),
            str(item.get("card_no") or "").strip(),
            str(item.get("expiry") or "").strip(),
            str(item.get("bank") or "").strip(),
            str(item.get("open_invoices") or "0").strip(),
            str(item.get("barring_reason") or "N/A").strip(),
            str(item.get("card_status") or "N/A").strip(),
        ]
        row_vals = [sanitize_formula_value(v) for v in row_vals]
        ws_all.append(row_vals)
        for c in ws_all[ws_all.max_row]:
            c.border = thin_border
            c.font = data_font

    # Column auto-width
    for col in ws_all.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws_all.column_dimensions[col_letter].width = min(max(max_len + 3, 13), 45)

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    filename = f"IR_Status_Bulk_{len(items)}_Subscribers_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return send_file(
        bio,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@database_bp.route("/api/ir-status/download-excel", methods=["POST"])
def download_ir_status_excel():
    """Generate and download formatted 2-column Excel file for IR Status."""
    data = request.get_json(silent=True) or request.form
    msisdn = str(data.get("msisdn") or "").strip() or "Report"

    rows = [
        ("MSISDN", msisdn),
        ("Company/Owner Name", data.get("company_name", "")),
        ("IR Service Status", data.get("ir_service_status", "Active")),
        ("HLR Status (Roaming)", data.get("hlr_status", "Active")),
        ("Roaming CBS Bill Summery Status", data.get("cbs_status", "Active")),
        ("IR Data Plan", data.get("ir_data_plan", "")),
        ("Current Balance BDT", data.get("current_balance", "0")),
        ("IR Unbilled BDT", data.get("ir_unbilled", "0")),
        ("Credit Exposure BDT", data.get("credit_exposure", "0")),
        ("Write Off Amount (If Any)", data.get("write_off_amount", "N/A")),
        ("Initial Credit Limit", data.get("initial_credit_limit", "5000")),
        ("Deposit Amount", data.get("deposit_amount", "0")),
        ("Total Credit Limit (SD+ Initial Limit)", data.get("total_credit_limit", "5000")),
        ("Card No", data.get("card_no", "")),
        ("Expiry", data.get("expiry", "")),
        ("Bank", data.get("bank", "")),
        ("Number of open invoices", data.get("open_invoices", "0")),
        ("Barring Reason", data.get("barring_reason", "N/A")),
        ("Card/Deduction Status", data.get("card_status", "N/A")),
    ]

    bio = generate_ir_status_workbook(rows)
    filename = f"IR_Status_{msisdn}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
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
