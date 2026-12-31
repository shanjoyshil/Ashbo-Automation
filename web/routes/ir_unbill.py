"""
Web Routes for IR Unbill Module.

Provides:
- Source file upload (Roaming Subscribers, Airtel IR Local Info, Daily Unbill File, Previous Easypay Deduction)
- Paste Previous Easypay Deduction records
- Dollar Rate configuration
- Report processing (Working File, Don't Deduct File, Master Consolidated)
- Database.xlsx consolidation & download
- Live MSISDN search & interactive table preview
- Unbill Template management
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
from flask import Blueprint, jsonify, render_template, request, send_file, flash, redirect, url_for, session
from core.audit import record_audit_event
from core.report_history import record_activity
from processes.ir_unbill.service import IRUnbillService, SLOT_DEFINITIONS

logger = logging.getLogger(__name__)
ir_unbill_bp = Blueprint("ir_unbill", __name__)


@ir_unbill_bp.route("/ir-unbill", methods=["GET"])
def ir_unbill():
    """Main IR Unbill workspace page."""
    service = IRUnbillService()
    manifest = service.get_manifest()

    sources = manifest.get("sources", {})
    db_meta = manifest.get("database")
    tpl_meta = manifest.get("template")
    reports_meta = manifest.get("reports")
    kpi_metrics = manifest.get("kpi_metrics", {
        "total_msisdn": 0,
        "total_current_balance": 0.0,
        "total_unbilled_amount": 0.0,
        "total_credit_exposure": 0.0,
    })
    dollar_rate = manifest.get("dollar_rate", 122.50)
    excel_password = manifest.get("excel_password", "")
    excel_passwords = manifest.get("excel_passwords", {"robi": "", "airtel": ""})
    if not isinstance(excel_passwords, dict):
        excel_passwords = {"robi": "", "airtel": ""}
    prev_deduct_meta = manifest.get("previous_deductions_meta", {})

    return render_template(
        "ir_unbill.html",
        selected_team="ir",
        manifest=manifest,
        sources=manifest.get("sources", {}),
        slots=SLOT_DEFINITIONS,
        db_meta=db_meta,
        database_meta=db_meta,
        tpl_meta=tpl_meta,
        reports_meta=reports_meta,
        kpi_metrics=kpi_metrics,
        dollar_rate=dollar_rate,
        excel_password=excel_password,
        excel_passwords=excel_passwords,
        prev_deduct_meta=prev_deduct_meta,
    )


@ir_unbill_bp.route("/ir-unbill/upload", methods=["POST"])
@ir_unbill_bp.route("/ir-unbill/upload/<slot_key>", methods=["POST"])
def upload_file(slot_key: Optional[str] = None):
    """Handle file upload for a specific slot or auto-detect."""
    if "file" not in request.files:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"status": "error", "message": "No file uploaded."}), 400
        flash("No file part provided in request.", "danger")
        return redirect(url_for("ir_unbill.ir_unbill"))

    file_obj = request.files["file"]
    if not file_obj or not file_obj.filename:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"status": "error", "message": "No file selected."}), 400
        flash("No file selected.", "warning")
        return redirect(url_for("ir_unbill.ir_unbill"))

    service = IRUnbillService()
    target_slot = slot_key or request.form.get("source_key") or request.form.get("slot_key") or "auto"
    if target_slot == "auto":
        detected = service.auto_detect_slot(file_obj.filename)
        if not detected:
            msg = f"Could not auto-determine slot for '{file_obj.filename}'. Please upload into the specific card."
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return jsonify({"status": "error", "message": msg}), 400
            flash(msg, "warning")
            return redirect(url_for("ir_unbill.ir_unbill"))
        target_slot = detected

    try:
        custom_pwd = request.form.get("password") or request.headers.get("X-Excel-Password")
        meta = service.upload_source(target_slot, file_obj, password=custom_pwd)
        try:
            record_activity(
                session,
                activity_type="Upload",
                category="IR",
                input_filename=meta.get("original_filename") or file_obj.filename,
            )
        except Exception:
            pass
        
        # Auto-merge subscribers if Robi, Airtel, or Local Auto Debit updated
        if target_slot in ("roaming_subscribers", "airtel_roaming", "local_auto_debit"):
            try:
                service.merge_database()
            except Exception as e_m:
                logger.warning(f"Auto-merge database skipped: {e_m}")

        # If daily unbill was uploaded and database is ready, auto-process reports
        manifest = service.get_manifest()
        auto_processed = False
        if target_slot == "unbill_file" and manifest.get("database"):
            try:
                service.process_unbill_report()
                auto_processed = True
                manifest = service.get_manifest()
            except Exception as e_proc:
                logger.warning(f"Auto-process after unbill upload skipped: {e_proc}")

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({
                "status": "success",
                "slot_key": target_slot,
                "meta": meta,
                "kpi_metrics": manifest.get("kpi_metrics"),
                "database": manifest.get("database"),
                "reports": manifest.get("reports"),
                "auto_processed": auto_processed,
            })
        flash(f"Successfully uploaded {meta['original_filename']} ({meta['row_count']:,} rows).", "success")
    except Exception as exc:
        try:
            record_activity(
                session,
                activity_type="Upload",
                category="IR",
                input_filename=file_obj.filename,
                error_summary=str(exc),
            )
        except Exception:
            pass
        logger.exception("IR Unbill upload error")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "error", "message": str(exc)}), 400
        flash(f"Upload failed: {exc}", "danger")

    return redirect(url_for("ir_unbill.ir_unbill"))


@ir_unbill_bp.route("/ir-unbill/paste-deductions", methods=["POST"])
def paste_deductions():
    """Handle pasted previous deduction text directly from Excel/clipboard."""
    data = request.get_json(silent=True) or request.form
    text = data.get("text", "")
    if not text or not text.strip():
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"status": "error", "message": "Pasted text is empty."}), 400
        flash("No text pasted.", "warning")
        return redirect(url_for("ir_unbill.ir_unbill"))

    service = IRUnbillService()
    try:
        res = service.save_pasted_deductions(text)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({
                "status": "success",
                "count": res["count"],
                "approved": res["approved"],
                "declined": res["declined"],
            })
        flash(f"Loaded {res['count']} previously deducted MSISDNs ({res['approved']} Approved, {res['declined']} Declined).", "success")
    except Exception as exc:
        logger.exception("Error parsing pasted deductions")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"status": "error", "message": str(exc)}), 400
        flash(f"Error parsing deduction text: {exc}", "danger")

    return redirect(url_for("ir_unbill.ir_unbill"))


@ir_unbill_bp.route("/ir-unbill/set-dollar-rate", methods=["POST"])
def set_dollar_rate():
    """Update current dollar exchange rate."""
    data = request.get_json(silent=True) or request.form
    raw_rate = data.get("dollar_rate")
    try:
        rate = float(raw_rate)
        if rate <= 0:
            raise ValueError("Dollar rate must be positive.")
        service = IRUnbillService()
        saved_rate = service.set_dollar_rate(rate)
        return jsonify({"status": "success", "dollar_rate": saved_rate})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/set-excel-password", methods=["POST"])
def set_excel_password():
    """Save password for protected Excel files."""
    data = request.get_json(silent=True) or request.form
    password = data.get("password", "")
    service = IRUnbillService()
    saved = service.set_excel_password(password)
    return jsonify({"status": "success", "password_set": bool(saved)})


@ir_unbill_bp.route("/ir-unbill/set-brand-password", methods=["POST"])
def set_brand_password():
    """Save password specifically for Robi or Airtel Excel file."""
    data = request.get_json(silent=True) or request.form
    brand = str(data.get("brand", "")).lower().strip()
    password = data.get("password", "")
    service = IRUnbillService()
    passwords = service.set_brand_password(brand, password)
    return jsonify({"status": "success", "brand": brand, "passwords": passwords})


@ir_unbill_bp.route("/ir-unbill/process", methods=["POST"])
@ir_unbill_bp.route("/ir-unbill/process-reports", methods=["POST"])
@ir_unbill_bp.route("/ir-unbill/api/process", methods=["POST"])
def process_report():
    """Execute unbill report processing pipeline."""
    data = request.get_json(silent=True) or request.form or {}
    rate = None
    if data.get("dollar_rate"):
        try:
            rate = float(data.get("dollar_rate"))
        except Exception:
            pass

    service = IRUnbillService()
    try:
        manifest = service.get_manifest()
        sources = manifest.get("sources", {})
        # If subscribers exist and database is missing, consolidate
        db_file = service.get_download_path("database")
        if not db_file or not db_file.is_file():
            if sources.get("roaming_subscribers") or sources.get("airtel_roaming"):
                try:
                    service.merge_database()
                except Exception as e_merge:
                    logger.warning(f"Merge database before process: {e_merge}")

        res = service.process_unbill_report(dollar_rate=rate)
        try:
            record_activity(
                session,
                activity_type="Generate",
                category="IR",
                input_filename="ir_unbill_report",
            )
        except Exception:
            pass
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({
                "status": "success",
                "message": "Reports successfully generated.",
                "reports": res,
                "easypay_count": res.get("easypay_deduction", {}).get("count", 0),
                "working_count": res.get("working_file", {}).get("count", 0),
                "dont_deduct_count": res.get("dont_deduct_file", {}).get("count", 0),
                "card_expiry_count": res.get("card_expiry_file", {}).get("count", 0),
            })
        flash("Successfully generated Working File, Don't Deduct File, and Easy Pay Gateway file.", "success")
    except Exception as exc:
        try:
            record_activity(
                session,
                activity_type="Generate",
                category="IR",
                input_filename="ir_unbill_report",
                error_summary=str(exc),
            )
        except Exception:
            pass
        logger.exception("Processing report error")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"status": "error", "message": str(exc)}), 400
        flash(f"Report generation failed: {exc}", "danger")

    return redirect(url_for("ir_unbill.ir_unbill"))


@ir_unbill_bp.route("/ir-unbill/delete/<slot_key>", methods=["POST"])
def delete_file(slot_key: str):
    """Delete uploaded source file or template."""
    service = IRUnbillService()
    try:
        service.delete_source(slot_key)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "success", "slot_key": slot_key})
        flash(f"Removed {slot_key} file.", "info")
    except Exception as exc:
        logger.exception("Delete source error")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "error", "message": str(exc)}), 400
        flash(f"Delete failed: {exc}", "danger")

    return redirect(url_for("ir_unbill.ir_unbill"))


@ir_unbill_bp.route("/ir-unbill/reset-daily", methods=["POST"])
def reset_daily_data():
    """Reset daily data (Daily Unbill and Previous Deductions) for a fresh new day."""
    service = IRUnbillService()
    try:
        service.delete_source("unbill_file")
        service.delete_source("previous_deduction")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "success", "message": "Daily unbill and previous deductions cleared for new day."})
        flash("Cleared daily unbill and deductions for a fresh day.", "success")
    except Exception as exc:
        logger.exception("Reset daily error")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "error", "message": str(exc)}), 400
        flash(f"Reset daily failed: {exc}", "danger")
    return redirect(url_for("ir_unbill.ir_unbill"))


@ir_unbill_bp.route("/ir-unbill/merge", methods=["POST"])
def merge_database():
    """Manually trigger consolidation of uploaded sources into Database.xlsx."""
    service = IRUnbillService()
    try:
        db_meta = service.merge_database()
        record_audit_event(
            "merge_ir_unbill_database",
            "ir_unbill",
            "Database.xlsx",
            details={"total_records": db_meta.get("total_records", 0)},
        )
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "success", "database": db_meta})
        flash(f"Database.xlsx successfully generated with {db_meta['total_records']:,} subscribers.", "success")
    except Exception as exc:
        logger.exception("Database merge error")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"status": "error", "message": str(exc)}), 400
        flash(f"Database consolidation failed: {exc}", "danger")

    return redirect(url_for("ir_unbill.ir_unbill"))


@ir_unbill_bp.route("/ir-unbill/download/<target>", methods=["GET"])
def download_file(target: str):
    """Download Database.xlsx, Template, Working File, Don't Deduct File, or Easy Pay deduction files."""
    service = IRUnbillService()
    file_path = service.get_download_path(target)
    if not file_path or not file_path.is_file():
        flash(f"File for '{target}' is not available for download.", "warning")
        return redirect(url_for("ir_unbill.ir_unbill"))

    download_name = file_path.name
    target_lower = target.lower()
    date_str = datetime.now().strftime("%d_%m_%Y")

    if target_lower in ("easypay", "easypay_txt", "easypay-txt", "txt"):
        download_name = f"Easy Pay deduction__{date_str}_1.txt"
    elif target_lower in ("easypay_csv", "easypay-csv", "csv"):
        download_name = f"Easy Pay deduction__{date_str}_1.csv"
    elif target_lower in ("posting_xlsx", "rirsbill_xlsx", "rirsbill", "posting"):
        download_name = file_path.name
    elif target_lower in ("posting_csv", "rirsbill_csv"):
        download_name = file_path.name
    elif target_lower in ("decline_sms_csv", "decline_csv", "decline_sms"):
        download_name = file_path.name
    elif target_lower in ("decline_sms_xlsx", "decline_xlsx"):
        download_name = file_path.name
    elif target_lower in ("corp_mail_xlsx", "corp_mail", "corp", "corp_declined"):
        download_name = file_path.name
    elif target_lower in ("ind_declined_xlsx", "ind_declined", "ind", "ind_declined_list"):
        download_name = file_path.name

    try:
        record_activity(
            session,
            activity_type="Download",
            category="IR",
            input_filename=download_name,
        )
    except Exception:
        pass

    return send_file(
        str(file_path),
        as_attachment=True,
        download_name=download_name,
    )


@ir_unbill_bp.route("/ir-unbill/step2/generate", methods=["POST"])
@ir_unbill_bp.route("/ir-unbill/api/step2/generate", methods=["POST"])
def api_step2_generate():
    """Trigger generation of Step 2 deliverables (Posting File RIRSBILL, Decline SMS, Corp Mail, Ind Declined)."""
    service = IRUnbillService()
    try:
        pasted_text = (
            request.form.get("pasted_text")
            or request.form.get("paste_text")
            or request.form.get("easypay_text")
            or (request.json.get("pasted_text") if request.is_json else None)
        )
        scope_val = request.form.get("scope") or (request.json.get("scope") if request.is_json else "")
        unbill_scope_only = (
            str(request.form.get("unbill_scope_only") or (request.json.get("unbill_scope_only") if request.is_json else "")).lower() in ("true", "1", "yes")
            or str(scope_val).lower() == "unbill"
        )
        date_str = request.form.get("date_str") or (request.json.get("date_str") if request.is_json else None)
        
        uploaded_file_path = None
        file_obj = (
            request.files.get("settlement_file")
            or request.files.get("file")
            or request.files.get("easypay_file")
        )
        if file_obj and file_obj.filename:
            import tempfile
            ext = Path(file_obj.filename).suffix
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                file_obj.save(tmp.name)
                uploaded_file_path = tmp.name

        res = service.generate_step2_deliverables(
            date_str=date_str,
            pasted_text=pasted_text,
            uploaded_file_path=uploaded_file_path,
            unbill_scope_only=unbill_scope_only,
        )
        try:
            record_activity(
                session,
                activity_type="Generate",
                category="IR",
                input_filename="ir_unbill_step2",
            )
        except Exception:
            pass
        return jsonify({
            "status": "success",
            "message": "Step 2 Deliverables generated successfully.",
            "data": res
        })
    except Exception as exc:
        try:
            record_activity(
                session,
                activity_type="Generate",
                category="IR",
                input_filename="ir_unbill_step2",
                error_summary=str(exc),
            )
        except Exception:
            pass
        logger.exception("Step 2 generation error")
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/step2/status", methods=["GET"])
@ir_unbill_bp.route("/ir-unbill/api/step2/status", methods=["GET"])
def api_step2_status():
    """Get status and metrics for Step 2."""
    service = IRUnbillService()
    try:
        return jsonify({"status": "success", "data": service.get_step2_status()})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/step2/content/<target>", methods=["GET"])
@ir_unbill_bp.route("/ir-unbill/api/step2/content/<target>", methods=["GET"])
@ir_unbill_bp.route("/ir-unbill/step2/api/content", methods=["GET"])
def api_step2_content(target: Optional[str] = None):
    """Get sample records and clipboard TSV text for posting, decline SMS, corp mail, or ind declined."""
    service = IRUnbillService()
    try:
        t = target or request.args.get("type", "posting")
        limit = int(request.args.get("limit", 200))
        return jsonify({"status": "success", "data": service.get_step2_content(t, limit=limit)})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/api/kam-mapping", methods=["POST"])
def api_upload_kam_mapping():
    """Validate and store the corporate account KAM/RAM mapping workbook."""
    file_obj = request.files.get("mapping_file")
    if not file_obj or not file_obj.filename:
        return jsonify({"status": "error", "message": "Choose a mapping file."}), 400
    if Path(file_obj.filename).suffix.lower() not in {".xlsx", ".xls", ".csv"}:
        return jsonify({"status": "error", "message": "Upload an .xlsx, .xls, or .csv file."}), 400
    import tempfile
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(file_obj.filename).suffix.lower()) as temp_file:
            temp_path = Path(temp_file.name)
            file_obj.save(temp_file)
        service = IRUnbillService()
        frame = service.read_dataframe(temp_path)
        target = service.store_kam_mapping(frame)
        return jsonify({"status": "success", "filename": secure_filename(file_obj.filename), "rows": len(frame)})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


@ir_unbill_bp.route("/ir-unbill/api/settings/fixed-decline-numbers", methods=["GET", "POST"])
def api_fixed_decline_numbers():
    """Get or save fixed MSISDNs that are always included in Decline SMS."""
    service = IRUnbillService()
    if request.method == "POST":
        try:
            numbers = request.form.get("numbers") or (request.json.get("numbers") if request.is_json else "")
            saved = service.set_fixed_decline_numbers(numbers)
            return jsonify({
                "status": "success",
                "message": f"Saved {len(saved)} fixed decline SMS recipient numbers.",
                "fixed_numbers": saved,
            })
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400
    else:
        rules = service.get_rules()
        return jsonify({
            "status": "success",
            "fixed_numbers": rules.get("fixed_decline_msisdn", ["8801844170355", "8801817182525"]),
        })


@ir_unbill_bp.route("/ir-unbill/api/easypay-content", methods=["GET"])
def api_easypay_content():
    """Return raw Easy Pay TXT content for 1-click clipboard copying."""
    service = IRUnbillService()
    p = service.get_download_path("easypay_txt")
    if not p or not p.is_file():
        return jsonify({"status": "error", "message": "Easy Pay Deduction file not yet generated. Please run processing first."}), 404

    try:
        with open(p, "r", encoding="utf-8") as f:
            content = f.read()
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        return jsonify({
            "status": "success",
            "content": content,
            "total_lines": len(lines),
            "filename": f"Easy Pay deduction__{datetime.now().strftime('%d_%m_%Y')}_1.txt",
        })
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@ir_unbill_bp.route("/ir-unbill/api/records", methods=["GET"])
@ir_unbill_bp.route("/ir-unbill/api/search", methods=["GET"])
def api_search():
    """Instant MSISDN search endpoint and table records provider."""
    query = request.args.get("q", "").strip()
    target = (request.args.get("category") or request.args.get("target") or "working").strip()
    page = int(request.args.get("page", 1))
    page_size = min(int(request.args.get("limit", 200)), 200)

    service = IRUnbillService()
    res = service.search_records(target=target, query=query, page=page, page_size=page_size)
    # Return both formats to support both api/search and api/records callers
    res["records"] = res.get("rows", [])
    return jsonify(res)


@ir_unbill_bp.route("/ir-unbill/api/status", methods=["GET"])
def api_status():
    """Retrieve current manifest, KPI metrics, and report status."""
    service = IRUnbillService()
    manifest = service.get_manifest()
    return jsonify(manifest)


@ir_unbill_bp.route("/ir-unbill/api/rules", methods=["GET", "POST"])
def api_rules():
    """Get or update deduction rules and manual overrides."""
    service = IRUnbillService()
    if request.method == "POST":
        data = request.get_json(silent=True) or request.form.to_dict()
        try:
            saved = service.set_rules(data)
            return jsonify({"status": "success", "rules": saved})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify(service.get_rules())


@ir_unbill_bp.route("/ir-unbill/api/rules/add", methods=["POST"])
def api_add_custom_rule():
    """Add a new custom rule to Unbill rules manager."""
    data = request.get_json(silent=True) or request.form.to_dict()
    service = IRUnbillService()
    try:
        new_rule = service.add_custom_rule(data)
        return jsonify({"status": "success", "rule": new_rule, "rules": service.get_rules()})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/api/rules/delete/<rule_id>", methods=["POST"])
def api_delete_custom_rule(rule_id: str):
    """Delete a custom rule by ID."""
    service = IRUnbillService()
    try:
        deleted = service.delete_custom_rule(rule_id)
        if not deleted:
            return jsonify({"status": "error", "message": "Rule not found"}), 404
        return jsonify({"status": "success", "rules": service.get_rules()})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/api/rules/toggle/<rule_id>", methods=["POST"])
def api_toggle_custom_rule(rule_id: str):
    """Toggle a custom rule's enabled status."""
    service = IRUnbillService()
    try:
        new_state = service.toggle_custom_rule(rule_id)
        if new_state is None:
            return jsonify({"status": "error", "message": "Rule not found"}), 404
        return jsonify({"status": "success", "enabled": new_state, "rules": service.get_rules()})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/api/rules/quick-override", methods=["POST"])
def api_quick_override():
    """1-Click override subscriber to Force Working or Don't Deduct."""
    data = request.get_json(silent=True) or request.form.to_dict()
    msisdn = str(data.get("msisdn", "")).strip()
    action = str(data.get("action", "force_working")).strip()
    service = IRUnbillService()
    try:
        res = service.quick_override_subscriber(msisdn, action)
        return jsonify(res)
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@ir_unbill_bp.route("/ir-unbill/api/previous-deductions", methods=["GET"])
def api_previous_deductions():
    """Return list of all previous deduction records with status."""
    service = IRUnbillService()
    items = service.get_previous_deductions_list()
    manifest = service.get_manifest()
    meta = manifest.get("previous_deductions_meta", {})
    return jsonify({
        "status": "success",
        "total": len(items),
        "approved": sum(1 for it in items if it.get("Status") == "Approved"),
        "declined": sum(1 for it in items if it.get("Status") == "Declined"),
        "meta": meta,
        "items": items,
    })


@ir_unbill_bp.route("/ir-unbill/api/previous-deductions/update", methods=["POST"])
def api_update_previous_deduction():
    """Update status of a specific previous deduction number."""
    data = request.get_json(silent=True) or request.form
    msisdn = data.get("msisdn", "")
    new_status = data.get("status", "Approved")
    service = IRUnbillService()
    success = service.update_previous_deduction_item(msisdn, new_status)
    if success:
        return jsonify({"status": "success", "msisdn": msisdn, "new_status": new_status})
    return jsonify({"status": "error", "message": "MSISDN not found"}), 404


@ir_unbill_bp.route("/ir-unbill/api/previous-deductions/delete", methods=["POST"])
def api_delete_previous_deduction():
    """Delete a specific number from previous deductions."""
    data = request.get_json(silent=True) or request.form
    msisdn = data.get("msisdn", "")
    service = IRUnbillService()
    success = service.delete_previous_deduction_item(msisdn)
    if success:
        return jsonify({"status": "success", "msisdn": msisdn})
    return jsonify({"status": "error", "message": "MSISDN not found"}), 404


@ir_unbill_bp.route("/ir-unbill/api/previous-deductions/add", methods=["POST"])
def api_add_previous_deduction():
    """Add a number manually to previous deductions."""
    data = request.get_json(silent=True) or request.form
    msisdn = data.get("msisdn", "")
    status = data.get("status", "Approved")
    service = IRUnbillService()
    success = service.add_manual_previous_deduction(msisdn, status)
    if success:
        return jsonify({"status": "success", "msisdn": msisdn, "status_set": status})
    return jsonify({"status": "error", "message": "Invalid MSISDN"}), 400
