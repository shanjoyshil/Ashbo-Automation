"""
Payment Operations Web Routes.

Handles:
- Payment Dashboard & Analytics Hub
- Daily Channel Collections (MFS, Bank, Gateway)
- Payment Statement Uploads and Consolidations
- Gateway Settlement Reconciliation
"""

import json
import logging
import threading
from datetime import datetime
from decimal import Decimal, DecimalException
from flask import Blueprint, Response, render_template, request, jsonify, redirect, url_for, flash, send_file, current_app, session
import pandas as pd
from itsdangerous import BadData, URLSafeSerializer
from werkzeug.utils import secure_filename

from core.audit import record_audit_event
from core.report_history import record_activity
from processes.payment.service import PaymentService, PAYMENT_SOURCE_SLOTS
from processes.payment.payment_database import OPERATION_TYPES, PAYMENT_TEMPLATES_DIR

logger = logging.getLogger(__name__)
payment_bp = Blueprint("payment", __name__, url_prefix="/payment")


def _wants_json() -> bool:
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = request.headers.get("Accept", "")
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


@payment_bp.route("", methods=["GET"])
@payment_bp.route("/", methods=["GET"])
@payment_bp.route("/dashboard", methods=["GET"])
def payment_dashboard():
    """Main Payment Update workspace."""
    requested_tab = request.args.get("tab", "update")
    if requested_tab == "db-formats":
        return redirect(url_for("payment.payment_database"))
    if requested_tab == "rules":
        return redirect(url_for("payment.payment_rules_studio"))

    service = PaymentService()
    db_meta = service.get_payment_database_meta()

    return render_template(
        "payment/payment_dashboard.html",
        selected_team="payment",
        db_meta=db_meta,
        operation_types=service.get_operation_types(),
    )


@payment_bp.route("/database", methods=["GET"])
def payment_database():
    """Dedicated Payment Master Database & Template Formats workspace."""
    service = PaymentService()
    return render_template(
        "payment/database.html",
        selected_team="payment",
        db_meta=service.get_payment_database_meta(),
        template_formats=service.get_template_formats(),
        operation_types=service.get_operation_types(),
    )


@payment_bp.route("/rules", methods=["GET"])
def payment_rules_studio():
    """Dedicated Payment Operations Rules Studio workspace."""
    from processes.payment.breakdown_processor import PAYMENT_RULE_OPERATORS
    service = PaymentService()
    return render_template(
        "payment/rules_studio.html",
        selected_team="payment",
        payment_rules=service.get_payment_rules(),
        operation_types=service.get_operation_types(),
        template_formats=service.get_template_formats(),
        database_fields=service.get_mapping_database_fields(),
        database_headers=service.get_database_headers(),
        format_source_fields=service.get_format_source_fields(),
        payment_rule_operators=PAYMENT_RULE_OPERATORS,
    )


@payment_bp.route("/collections", methods=["GET"])
def payment_collections():
    """Daily Collections View across MFS, Bank, and Gateway feeds."""
    service = PaymentService()
    slots = service.get_source_slots()
    collections_data = service.get_daily_collections_summary()

    return render_template(
        "payment/collections.html",
        selected_team="payment",
        slots=slots,
        collections=collections_data,
        channel_summaries=collections_data["channel_summaries"],
        recent_transactions=collections_data["recent_transactions"],
    )


@payment_bp.route("/upload/<slot_key>", methods=["POST"])
def upload_payment_source(slot_key: str):
    """Upload channel collection or settlement file."""
    is_ajax = _wants_json()
    if slot_key not in PAYMENT_SOURCE_SLOTS:
        msg = f"Invalid payment source slot: '{slot_key}'."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("payment.payment_dashboard"))

    if "file" not in request.files:
        msg = "No file uploaded."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("payment.payment_dashboard"))

    file_obj = request.files["file"]
    if not file_obj or not file_obj.filename:
        msg = "No file selected."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("payment.payment_dashboard"))

    service = PaymentService()
    try:
        meta = service.upload_source_file(slot_key, file_obj)
        slot_label = PAYMENT_SOURCE_SLOTS[slot_key]["name"]
        try:
            record_activity(
                session,
                activity_type="Upload",
                category="Payment",
                input_filename=meta.get("original_filename") or file_obj.filename,
            )
        except Exception:
            pass
        msg = f"Successfully uploaded '{meta['original_filename']}' ({meta['row_count']:,} records) to {slot_label}."
        if is_ajax:
            return jsonify({"success": True, "message": msg, "meta": meta}), 200
        flash(msg, "success")
    except Exception as e:
        try:
            record_activity(
                session,
                activity_type="Upload",
                category="Payment",
                input_filename=file_obj.filename,
                error_summary=str(e),
            )
        except Exception:
            pass
        logger.error(f"Error uploading payment source {slot_key}: {e}")
        msg = str(e)
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")

    return redirect(url_for("payment.payment_dashboard"))


@payment_bp.route("/delete/<slot_key>", methods=["POST"])
def delete_payment_source(slot_key: str):
    """Remove an uploaded payment statement."""
    is_ajax = _wants_json()
    service = PaymentService()
    success = service.delete_source_file(slot_key)
    slot_label = PAYMENT_SOURCE_SLOTS.get(slot_key, {}).get("name", slot_key)

    if success:
        msg = f"Removed statement for {slot_label}."
        if is_ajax:
            return jsonify({"success": True, "message": msg}), 200
        flash(msg, "info")
    else:
        msg = f"Could not find statement for {slot_label}."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 404
        flash(msg, "warning")

    return redirect(url_for("payment.payment_dashboard"))


@payment_bp.route("/gateway-settlement", methods=["GET"])
def gateway_settlement():
    """Payment Gateway Settlement and Variance Reconciliation Workspace."""
    service = PaymentService()
    return render_template(
        "payment/gateway_settlement.html",
        selected_team="payment",
        slots=service.get_source_slots(),
    )


@payment_bp.route("/auto-debit", methods=["GET"])
def auto_debit_view():
    """Bank Auto-Debit & Corporate Mandate Operations Workspace."""
    return render_template(
        "payment/gateway_settlement.html",
        selected_team="payment",
        view_mode="auto_debit",
    )


@payment_bp.route("/api/summary", methods=["GET"])
def api_payment_summary():
    """JSON API returning overall payment KPIs."""
    service = PaymentService()
    summary = service.get_daily_collections_summary()
    return jsonify({
        "success": True,
        "team": "payment",
        "data": summary,
    })


# ============================================================================
# MASTER DATABASE & FORMAT TEMPLATES ENDPOINTS
# ============================================================================
@payment_bp.route("/database/upload", methods=["POST"])
def upload_payment_database():
    """Upload Master Payment Database file (.xlsx, .xls, .csv)."""
    is_ajax = _wants_json()
    if "file" not in request.files:
        msg = "No file uploaded."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("payment.payment_dashboard", tab="db-formats"))

    file_obj = request.files["file"]
    if not file_obj or not file_obj.filename:
        msg = "No file selected."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("payment.payment_dashboard", tab="db-formats"))

    service = PaymentService()
    try:
        meta = service.save_payment_database(file_obj)
        record_audit_event(
            "upload_payment_database",
            "payment",
            str(file_obj.filename),
            details={"total_records": meta.get("total_records", 0)},
        )
        try:
            record_activity(
                session,
                activity_type="Upload",
                category="Payment",
                input_filename=file_obj.filename,
            )
        except Exception:
            pass
        msg = f"Payment Database loaded successfully ({meta['total_records']:,} records)."
        if is_ajax:
            return jsonify({"success": True, "message": msg, "meta": meta}), 200
        flash(msg, "success")
    except Exception as e:
        try:
            record_activity(
                session,
                activity_type="Upload",
                category="Payment",
                input_filename=file_obj.filename,
                error_summary=str(e),
            )
        except Exception:
            pass
        logger.error(f"Error uploading payment database: {e}")
        msg = f"Failed to upload database: {str(e)}"
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")

    return redirect(url_for("payment.payment_dashboard", tab="db-formats"))


@payment_bp.route("/database/download", methods=["GET"])
def download_payment_database():
    """Download current Master Payment Database file."""
    service = PaymentService()
    db_path = service.db_manager.get_database_path()
    if not db_path or not db_path.exists():
        flash("No Payment Database file exists to download.", "warning")
        return redirect(url_for("payment.payment_dashboard", tab="db-formats"))
    try:
        record_activity(
            session,
            activity_type="Download",
            category="Payment",
            input_filename=db_path.name,
        )
    except Exception:
        pass
    return send_file(
        db_path,
        as_attachment=True,
        download_name=db_path.name,
    )


@payment_bp.route("/database/search", methods=["GET"])
def search_payment_database():
    """Search Master Payment Database by CHQ Amount or Company Name."""
    query = request.args.get("q", "").strip()
    limit = int(request.args.get("limit", 50))
    service = PaymentService()
    results = service.search_payment_database(query, limit=limit)
    return jsonify({
        "success": True,
        "query": query,
        "count": len(results),
        "results": results,
    })


@payment_bp.route("/database/append-row", methods=["POST"])
def append_payment_database_row():
    """Append pasted rows to Master Payment Database."""
    data = request.get_json(silent=True) or {}
    raw_text = data.get("raw_text") or request.form.get("raw_text") or ""
    if not raw_text.strip():
        return jsonify({"success": False, "error": "No row text provided."}), 400

    try:
        service = PaymentService()
        meta = service.append_payment_database_rows(raw_text)
        return jsonify({
            "success": True,
            "message": f"Successfully appended {meta.get('appended_count', 0)} row(s) to Master Database.",
            "total_records": meta.get("total_records"),
            "total_chq_amount": meta.get("total_chq_amount"),
        })
    except Exception as e:
        logger.error(f"Error appending database rows: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@payment_bp.route("/templates/upload/<op_type>", methods=["POST"])
def upload_template_format(op_type: str):
    """Upload custom Excel template for an operation type (Cash, Card, FTR, CHQ)."""
    is_ajax = _wants_json()
    file_obj = request.files.get("file") or request.files.get("template_file")
    if file_obj is None:
        msg = "No template file uploaded."
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("payment.payment_dashboard", tab="db-formats"))

    service = PaymentService()
    try:
        res = service.upload_custom_template(op_type, file_obj)
        msg = f"Custom template for {op_type} saved successfully."
        if is_ajax:
            return jsonify({"success": True, "message": msg, "result": res}), 200
        flash(msg, "success")
    except Exception as e:
        logger.error(f"Error saving template for {op_type}: {e}")
        msg = str(e)
        if is_ajax:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "danger")

    return redirect(url_for("payment.payment_dashboard", tab="db-formats"))


@payment_bp.route("/templates/download/<op_type>", methods=["GET"])
def download_template_format(op_type: str):
    """Download format template workbook for an operation type."""
    op_clean = op_type.strip()
    if op_clean not in OPERATION_TYPES:
        flash(f"Invalid operation type: {op_type}", "danger")
        return redirect(url_for("payment.payment_dashboard", tab="db-formats"))

    fpath = PAYMENT_TEMPLATES_DIR / f"{op_clean}_Format.xlsx"
    if not fpath.exists():
        service = PaymentService()
        service.get_template_formats()

    if not fpath.exists():
        flash("Template file not found.", "warning")
        return redirect(url_for("payment.payment_dashboard", tab="db-formats"))

    return send_file(
        str(fpath),
        as_attachment=True,
        download_name=f"{op_clean}_Format.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@payment_bp.route("/api/template-mapping/<op_type>", methods=["GET"])
def get_template_mapping_options(op_type: str):
    """Get dynamic output columns and database fields for a payment format."""
    service = PaymentService()
    normalized = str(op_type or "").strip().upper()
    if normalized == "CASH":
        match_name = "Cash"
    elif normalized == "CARD":
        match_name = "Card"
    else:
        match_name = normalized
    template = next(
        (item for item in service.get_template_formats()
         if str(item.get("operation_type", "")).lower() == str(match_name).lower()),
        None,
    )
    rules = service.get_payment_rules()
    op_rule_data = (rules.get("operation_rules", {}) or {}).get(normalized.upper(), {})
    return jsonify({
        "success": True,
        "template_columns": template.get("columns", []) if template else [],
        "column_field_map": op_rule_data.get("column_field_map", {}) if isinstance(op_rule_data, dict) else {},
        "database_fields": service.get_mapping_database_fields(),
        "format_source_fields": service.get_format_source_fields(),
        "breakdown_fields": [
            {"value": "BREAKDOWN:MSISDN", "label": "Breakdown - MSISDN"},
            {"value": "BREAKDOWN:AMOUNT", "label": "Breakdown - Payment Amount"},
            {"value": "BREAKDOWN:ACCOUNT", "label": "Breakdown - Account Number"},
            {"value": "BREAKDOWN:REMARKS", "label": "Breakdown - Remarks"},
        ],
    })


# ============================================================================
# BREAKDOWN INGESTION, RECONCILIATION & GENERATION ENDPOINTS
# ============================================================================
@payment_bp.route("/breakdown/parse", methods=["POST"])
def parse_breakdown():
    """Parse uploaded Breakdown file or pasted tabular text and calculate variance."""
    service = PaymentService()
    rows = []
    target_amount = 0.0
    breakdown_columns = []
    column_mapping = {}

    if request.is_json:
        data = request.get_json() or {}
        text = data.get("text", "")
        target_amount = float(data.get("target_amount") or 0.0)
        column_mapping = data.get("column_mapping") or {}
        rows = service.parse_breakdown_text(text, column_mapping=column_mapping)
        breakdown_columns = list(getattr(service.breakdown_processor, "last_columns", []) or [])
        if text and not breakdown_columns:
            import io
            delimiter = "\t" if "\t" in text.splitlines()[0] else ("," if "," in text.splitlines()[0] else None)
            if delimiter:
                try:
                    sample = pd.read_csv(io.StringIO(text), sep=delimiter, nrows=0)
                    breakdown_columns = [str(c).strip() for c in sample.columns]
                except Exception:
                    pass
    elif "file" in request.files:
        file_obj = request.files["file"]
        target_amount = float(request.form.get("target_amount") or 0.0)
        try:
            import json
            column_mapping = json.loads(request.form.get("column_mapping") or "{}")
            filename = getattr(file_obj, "filename", "breakdown.xlsx")
            if hasattr(file_obj, "seek"):
                file_obj.seek(0)
            ext = str(filename).lower()
            if ext.endswith(".csv"):
                df_preview = pd.read_csv(file_obj, nrows=0)
            else:
                df_preview = pd.read_excel(file_obj, nrows=0)
            breakdown_columns = [str(c).strip() for c in df_preview.columns]
            if hasattr(file_obj, "seek"):
                file_obj.seek(0)
            rows = service.parse_breakdown_file(file_obj, column_mapping=column_mapping)
            resolved_columns = list(getattr(service.breakdown_processor, "last_columns", []) or [])
            if resolved_columns:
                breakdown_columns = resolved_columns
        except Exception as e:
            return jsonify({"success": False, "error": f"Failed to parse file: {str(e)}"}), 400
    else:
        return jsonify({"success": False, "error": "No file or text provided."}), 400

    effective_mapping = dict(getattr(service.breakdown_processor, "last_column_mapping", {}) or {})
    if not effective_mapping:
        effective_mapping = {str(k): str(v) for k, v in column_mapping.items() if v}
    amount_column = effective_mapping.get("amount") or ""
    if amount_column and breakdown_columns and amount_column not in breakdown_columns:
        amount_column = ""

    variance_info = service.calculate_variance(rows, target_amount)
    return jsonify({
        "success": True,
        "rows": rows,
        "count": len(rows),
        "breakdown_columns": breakdown_columns,
        "available_columns": breakdown_columns,
        "column_mapping": effective_mapping,
        "detected_amount_column": amount_column,
        "amount_column": amount_column,
        "variance": variance_info,
    })


@payment_bp.route("/breakdown/recalculate", methods=["POST"])
def recalculate_variance():
    """Recalculate total and variance for in-memory editable rows."""
    data = request.get_json() or {}
    rows = data.get("rows", [])
    target_amount = float(data.get("target_amount") or 0.0)
    service = PaymentService()
    variance_info = service.calculate_variance(rows, target_amount)
    return jsonify({
        "success": True,
        "count": len(rows),
        "variance": variance_info,
    })


@payment_bp.route("/breakdown/generate", methods=["POST"])
def generate_payment_batch():
    """Generate final output Excel file mapped to template format."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Invalid payment generation request."}), 400
    payment_info = data.get("payment_info", {})
    breakdown_rows = data.get("breakdown_rows", [])
    posting_date = data.get("posting_date")
    payment_column = data.get("payment_column")
    matched_amount_column = data.get("matched_amount_column") or data.get("amount_column")
    requested_style = data.get("workbook_style", data.get("download_style", "colored"))
    workbook_style = "plain" if requested_style == "plain" else "colored"

    if not isinstance(payment_info, dict) or not payment_info:
        return jsonify({"success": False, "error": "Missing payment header details."}), 400
    if not isinstance(breakdown_rows, list) or not breakdown_rows:
        return jsonify({"success": False, "error": "No breakdown rows to process."}), 400

    try:
        target_amount = Decimal(str(payment_info.get("amount")))
        if not target_amount.is_finite() or target_amount < 0:
            raise DecimalException
        breakdown_total = Decimal("0")
        for row in breakdown_rows:
            if not isinstance(row, dict) or isinstance(row.get("amount"), bool):
                raise DecimalException
            amount = Decimal(str(row.get("amount", 0) or 0))
            if not amount.is_finite():
                raise DecimalException
            breakdown_total += amount
        target_amount = target_amount.quantize(Decimal("0.01"))
        breakdown_total = breakdown_total.quantize(Decimal("0.01"))
        variance = (breakdown_total - target_amount).quantize(Decimal("0.01"))
    except (DecimalException, TypeError, ValueError):
        return jsonify({
            "success": False,
            "error": "Payment target and breakdown amounts must be valid finite numbers.",
        }), 400
    if abs(variance) >= Decimal("0.01"):
        return jsonify({
            "success": False,
            "error": (
                f"Export blocked: breakdown total BDT {breakdown_total:,.2f} does not match "
                f"target BDT {target_amount:,.2f} (variance BDT {variance:+,.2f}). "
                "Correct the rows before exporting."
            ),
            "variance": {
                "breakdown_total": float(breakdown_total),
                "target_amount": float(target_amount),
                "variance": float(variance),
                "is_balanced": False,
            },
        }), 409

    service = PaymentService()
    is_verified, verification_message = service.verify_payment_voucher(payment_info)
    if not is_verified:
        return jsonify({
            "success": False,
            "error": verification_message,
            "voucher_verified": False,
        }), 409

    try:
        res = service.generate_payment_output(
            payment_info=payment_info,
            breakdown_rows=breakdown_rows,
            posting_date=posting_date,
            payment_column=payment_column,
            matched_amount_column=matched_amount_column,
            workbook_style=workbook_style,
        )
        record_audit_event(
            "generate_payment_batch",
            "payment",
            str(res.get("filename", "")),
            details={"row_count": len(breakdown_rows)},
        )
        try:
            record_activity(
                session,
                activity_type="Generate",
                category="Payment",
                input_filename=str(res.get("filename", "") or "") or None,
            )
        except Exception:
            pass
        return jsonify({
            "success": True,
            "filename": res["filename"],
            "download_url": url_for("payment.download_processed_file", filename=res["filename"]),
            "summary": res,
            "voucher_verified": True,
            "voucher_message": verification_message,
        })
    except Exception as e:
        try:
            record_activity(
                session,
                activity_type="Generate",
                category="Payment",
                error_summary=str(e),
            )
        except Exception:
            pass
        logger.error(f"Error generating payment batch: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@payment_bp.route("/download/<filename>", methods=["GET"])
def download_processed_file(filename: str):
    """Download a processed production payment Excel workbook."""
    service = PaymentService()
    fpath = service.get_processed_file_path(filename)
    if not fpath or not fpath.exists():
        flash("Requested file not found or expired.", "warning")
        return redirect(url_for("payment.payment_dashboard", tab="process"))

    try:
        record_activity(
            session,
            activity_type="Download",
            category="Payment",
            input_filename=fpath.name,
        )
    except Exception:
        pass

    return send_file(
        str(fpath),
        as_attachment=True,
        download_name=fpath.name,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@payment_bp.route("/history", methods=["GET"])
def get_payment_history():
    """Get recent processed payment batches."""
    service = PaymentService()
    return jsonify({
        "success": True,
        "history": service.get_recent_history(),
    })


@payment_bp.route("/api/rules", methods=["GET"])
def api_get_payment_rules():
    """Return active payment rules."""
    service = PaymentService()
    return jsonify({"success": True, "rules": service.get_payment_rules()})


@payment_bp.route("/api/rules/save", methods=["POST"])
def api_save_payment_rules():
    """Save updated payment rules."""
    data = request.get_json() or {}
    rules = data.get("rules") or data
    service = PaymentService()
    saved = service.save_payment_rules(rules)
    record_audit_event("save_payment_rules", "payment", "payment_rules.json")
    return jsonify({"success": True, "message": "Payment rules saved successfully.", "rules": saved})


@payment_bp.route("/api/rules/reset", methods=["POST"])
def api_reset_payment_rules():
    """Reset payment rules to system defaults."""
    service = PaymentService()
    reset = service.reset_payment_rules()
    return jsonify({"success": True, "message": "Payment rules reset to default.", "rules": reset})


@payment_bp.route("/api/operations/add", methods=["POST"])
def api_add_operation_type():
    """Add a new custom operation type to Payment Rules Studio."""
    data = request.get_json() or {}
    op_name = (data.get("operation_type") or "").strip()
    template_copy = (data.get("copy_from") or "FTR").strip()
    service = PaymentService()
    try:
        rules = service.add_operation_type(op_name, template_copy=template_copy)
        record_audit_event("add_operation_type", "payment", op_name.upper())
        return jsonify({
            "success": True,
            "message": f"Operation '{op_name.upper()}' added.",
            "operation_types": service.get_operation_types(),
            "rules": rules,
        })
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@payment_bp.route("/api/operations/delete", methods=["POST"])
def api_delete_operation_type():
    """Delete a custom operation type."""
    data = request.get_json() or {}
    op_name = (data.get("operation_type") or "").strip()
    service = PaymentService()
    try:
        rules = service.delete_operation_type(op_name)
        record_audit_event("delete_operation_type", "payment", op_name.upper())
        return jsonify({
            "success": True,
            "message": f"Operation '{op_name.upper()}' removed.",
            "operation_types": service.get_operation_types(),
            "rules": rules,
        })
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@payment_bp.route("/api/rules/evaluate", methods=["POST"])
def api_evaluate_excel_formula():
    """Evaluate an Excel-style formula using the exact Python engine for live preview."""
    from processes.payment.breakdown_processor import evaluate_excel_formula
    data = request.get_json() or {}
    formula = str(data.get("formula") or "")
    context = data.get("context") or {}
    vlookup_table = data.get("vlookup_table") or {}
    result = evaluate_excel_formula(formula, context, vlookup_table)
    return jsonify({"success": True, "result": result})


@payment_bp.route("/api/conditional-rules/save", methods=["POST"])
def api_save_conditional_rule():
    """Create or update an IR-style conditional payment rule."""
    data = request.get_json() or {}
    service = PaymentService()
    saved = service.save_conditional_rule(data)
    record_audit_event("save_payment_conditional_rule", "payment", saved["id"])
    return jsonify({"success": True, "rule": saved, "rules": service.get_payment_rules()})


@payment_bp.route("/api/conditional-rules/<rule_id>/toggle", methods=["POST"])
def api_toggle_conditional_rule(rule_id: str):
    """Toggle active state of a conditional payment rule."""
    data = request.get_json() or {}
    is_active = bool(data.get("is_active", True))
    service = PaymentService()
    try:
        updated = service.toggle_conditional_rule(rule_id, is_active)
        record_audit_event("toggle_payment_conditional_rule", "payment", f"{rule_id}:{is_active}")
        return jsonify({"success": True, "rule": updated})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 404


@payment_bp.route("/api/conditional-rules/<rule_id>/delete", methods=["POST"])
def api_delete_conditional_rule(rule_id: str):
    """Delete a conditional payment rule."""
    service = PaymentService()
    remaining = service.delete_conditional_rule(rule_id)
    record_audit_event("delete_payment_conditional_rule", "payment", rule_id)
    return jsonify({"success": True, "conditional_rules": remaining})


@payment_bp.route("/api/conditional-rules/test", methods=["POST"])
def api_test_conditional_rule():
    """Test a conditional payment rule against a sample context and return match + evaluated output."""
    from processes.payment.breakdown_processor import match_payment_rule, evaluate_excel_formula
    data = request.get_json() or {}
    rule = data.get("rule") or {}
    context = data.get("context") or {}
    op_type = str(data.get("operation_type") or rule.get("operation_type") or "FTR")
    vlookup_table = data.get("vlookup_table") or PaymentService().get_payment_rules().get("vlookup_table", {})

    matched = match_payment_rule(rule, context, op_type=op_type)
    actions = rule.get("actions") or {}
    remarks_out = evaluate_excel_formula(actions.get("remarks_formula", ""), context, vlookup_table) if actions.get("remarks_formula") else ""
    reason_out = evaluate_excel_formula(actions.get("reason_code_formula", ""), context, vlookup_table) if actions.get("reason_code_formula") else ""
    check_out = evaluate_excel_formula(actions.get("check_number", ""), context, vlookup_table) if actions.get("check_number") else ""
    return jsonify({
        "success": True,
        "matched": matched,
        "outputs": {
            "remarks": remarks_out,
            "reason_code": reason_out,
            "check_number": check_out,
            "card_type": actions.get("card_type") or "",
        },
    })


# ============================================================================
# PAYMENT RULES: VERSION HISTORY, IMPORT / EXPORT, DIFF PREVIEW
# ============================================================================

_RULES_IMPORT_MAX_BYTES = 2 * 1024 * 1024


def _rules_diff_response(left, right, left_label: str, right_label: str):
    from processes.payment.rules_history import diff_rules
    diff = diff_rules(left, right)
    return jsonify({
        "success": True,
        "diff": diff,
        "has_changes": diff["has_changes"],
        "diff_summary": diff["summary"],
        "left_label": left_label,
        "right_label": right_label,
    })


@payment_bp.route("/api/rules/versions", methods=["GET"])
def api_list_payment_rule_versions():
    """List saved Payment Rules snapshots (newest first)."""
    from processes.payment.rules_history import HISTORY_LIMIT
    service = PaymentService()
    versions = service.list_rules_versions()
    return jsonify({
        "success": True,
        "versions": versions,
        "count": len(versions),
        "limit": HISTORY_LIMIT,
    })


@payment_bp.route("/api/rules/versions/<version_id>", methods=["GET"])
def api_get_payment_rule_version(version_id: str):
    """Return a single Payment Rules snapshot including its full rules payload."""
    service = PaymentService()
    snapshot = service.get_rules_version(version_id)
    if not snapshot:
        return jsonify({"success": False, "error": "Payment rules version not found."}), 404
    return jsonify({"success": True, "version": snapshot})


@payment_bp.route("/api/rules/versions/<version_id>/diff", methods=["GET"])
def api_diff_payment_rule_version(version_id: str):
    """Preview changes that restoring ``version_id`` would make to current rules."""
    service = PaymentService()
    snapshot = service.get_rules_version(version_id)
    if not snapshot:
        return jsonify({"success": False, "error": "Payment rules version not found."}), 404
    current = service.get_payment_rules()
    label_time = snapshot.get("created_at") or version_id
    return _rules_diff_response(current, snapshot.get("rules") or {}, "Current rules", f"Version {label_time}")


@payment_bp.route("/api/rules/versions/<version_id>/restore", methods=["POST"])
def api_restore_payment_rule_version(version_id: str):
    """Restore current Payment Rules from a saved snapshot."""
    service = PaymentService()
    try:
        result = service.restore_rules_version(version_id)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    record_audit_event("restore_payment_rules_version", "payment", version_id)
    return jsonify({
        "success": True,
        "message": "Payment rules version restored.",
        "restored_from": version_id,
        "snapshot": result.get("snapshot"),
        "diff": result.get("diff"),
        "rules": result.get("rules"),
    })


@payment_bp.route("/api/rules/versions/<version_id>/delete", methods=["POST"])
def api_delete_payment_rule_version(version_id: str):
    """Delete one saved Payment Rules snapshot."""
    service = PaymentService()
    if not service.delete_rules_version(version_id):
        return jsonify({"success": False, "error": "Payment rules version not found."}), 404
    record_audit_event("delete_payment_rules_version", "payment", version_id)
    return jsonify({"success": True, "deleted": version_id, "count": len(service.list_rules_versions())})


@payment_bp.route("/api/rules/export", methods=["GET"])
def api_export_payment_rules():
    """Download current Payment Rules as a portable JSON bundle."""
    from datetime import datetime
    service = PaymentService()
    bundle = service.export_payment_rules()
    filename = f"payment_rules_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    payload = json.dumps(bundle, indent=2, ensure_ascii=False)
    return Response(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@payment_bp.route("/api/rules/diff", methods=["POST"])
def api_diff_payment_rules():
    """Preview differences between two rule sets, a version, or an imported bundle."""
    from processes.payment.rules_history import diff_rules
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "JSON body is required."}), 400
    service = PaymentService()
    current = service.get_payment_rules()

    if "left" in data and "right" in data:
        return _rules_diff_response(data.get("left"), data.get("right"), "Left rules", "Right rules")

    if "left_version_id" in data or "right_version_id" in data:
        left = current
        right = current
        left_label = "Current rules"
        right_label = "Current rules"
        if data.get("left_version_id"):
            snap = service.get_rules_version(str(data.get("left_version_id")))
            if not snap:
                return jsonify({"success": False, "error": "Left version not found."}), 404
            left = snap.get("rules") or {}
            left_label = f"Version {snap.get('created_at') or snap.get('id')}"
        if data.get("right_version_id"):
            snap = service.get_rules_version(str(data.get("right_version_id")))
            if not snap:
                return jsonify({"success": False, "error": "Right version not found."}), 404
            right = snap.get("rules") or {}
            right_label = f"Version {snap.get('created_at') or snap.get('id')}"
        return _rules_diff_response(left, right, left_label, right_label)

    if data.get("version_id"):
        snap = service.get_rules_version(str(data.get("version_id")))
        if not snap:
            return jsonify({"success": False, "error": "Payment rules version not found."}), 404
        return _rules_diff_response(
            current,
            snap.get("rules") or {},
            "Current rules",
            f"Version {snap.get('created_at') or snap.get('id')}",
        )

    if "bundle" in data or "rules" in data or "payload" in data:
        candidate = data.get("bundle")
        if candidate is None:
            candidate = data.get("payload")
        if candidate is None:
            candidate = data.get("rules")
        try:
            result = service.import_payment_rules(candidate, dry_run=True)
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        diff = result["diff"]
        return jsonify({
            "success": True,
            "diff": diff,
            "has_changes": diff["has_changes"],
            "diff_summary": diff["summary"],
            "left_label": "Current rules",
            "right_label": "Imported bundle",
            "bundle": result.get("bundle"),
        })

    return jsonify({"success": False, "error": "Provide left/right rules, a version, or a bundle to diff."}), 400


# ============================================================================
# OUTLOOK PAYMENT REPORT
# ============================================================================
_PAYMENT_REPORT_THREADS = set()
_PAYMENT_REPORT_THREADS_LOCK = threading.Lock()


def _payment_report_folder_serializer():
    return URLSafeSerializer(current_app.secret_key, salt="payment-report-outlook-folder-v1")


def _public_payment_report_job(job):
    return {key: value for key, value in job.items() if key != "output_path"}


@payment_bp.route("/report", methods=["GET"])
def payment_report_page():
    """Outlook-backed Payment Report workspace."""
    return render_template("payment/payment_report.html", selected_team="payment")


@payment_bp.route("/report/api/folders", methods=["GET"])
def payment_report_folders():
    """Return signed, selectable folders from the current Outlook profile."""
    from processes.payment.payment_report import PaymentReportProcess
    try:
        folders = PaymentReportProcess().list_folders()
        serializer = _payment_report_folder_serializer()
        return jsonify({
            "success": True,
            "folders": [
                {
                    "id": serializer.dumps({"entry_id": folder["entry_id"], "store_id": folder["store_id"]}),
                    "path": folder["path"],
                }
                for folder in folders
            ],
        })
    except Exception as exc:
        logger.warning("Could not load Outlook folders for Payment Report: %s", exc)
        return jsonify({"success": False, "error": str(exc)}), 503


@payment_bp.route("/report/api/rules", methods=["GET"])
def payment_report_get_rules():
    from processes.payment.payment_report_rules import load_payment_report_rules
    return jsonify({"success": True, "rules": load_payment_report_rules()})


@payment_bp.route("/report/api/rules", methods=["POST"])
def payment_report_save_rules():
    from processes.payment.payment_report_rules import save_payment_report_rules
    payload = request.get_json(silent=True)
    try:
        rules = save_payment_report_rules(payload)
        record_audit_event("save_payment_report_rules", "payment", "payment_report_rules.json")
        return jsonify({"success": True, "rules": rules, "message": "Payment Report body rules saved."})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


@payment_bp.route("/report/api/rules/reset", methods=["POST"])
def payment_report_reset_rules():
    from processes.payment.payment_report_rules import reset_payment_report_rules
    rules = reset_payment_report_rules()
    record_audit_event("reset_payment_report_rules", "payment", "payment_report_rules.json")
    return jsonify({"success": True, "rules": rules, "message": "Payment Report body rules reset."})


@payment_bp.route("/report/generate", methods=["POST"])
def payment_report_generate():
    from processes.payment.payment_report import MAX_EMAILS_PER_RUN, PaymentReportProcess, parse_report_range
    from processes.payment.payment_report_jobs import create_payment_report_job, update_payment_report_job
    from processes.payment.payment_report_rules import load_payment_report_rules

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "A JSON report request is required."}), 400

    folder_token = str(payload.get("folder_id") or "")
    if not folder_token or len(folder_token) > 8192:
        return jsonify({"success": False, "error": "Select an Outlook folder."}), 400
    try:
        folder_data = _payment_report_folder_serializer().loads(folder_token)
        folder_entry_id = str(folder_data.get("entry_id") or "")
        store_id = str(folder_data.get("store_id") or "")
        if not folder_entry_id:
            raise BadData("Missing folder identifier")
        date_from = str(payload.get("date_from") or "")
        date_to = str(payload.get("date_to") or "")
        parse_report_range(date_from, date_to)
    except (BadData, ValueError, TypeError):
        return jsonify({"success": False, "error": "The folder selection or date/time range is invalid. Refresh folders and try again."}), 400

    rules = load_payment_report_rules()
    if not rules.get("include_keywords"):
        return jsonify({"success": False, "error": "Add at least one include phrase in Body Rules before generating a report."}), 400

    raw_filename = str(payload.get("filename") or "").strip()
    filename = secure_filename(raw_filename) if raw_filename else ""
    if raw_filename and not filename:
        return jsonify({"success": False, "error": "Enter a valid workbook filename."}), 400
    if filename and not filename.casefold().endswith(".xlsx"):
        filename = f"{filename}.xlsx"
    if not filename:
        filename = f"payment_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    try:
        max_emails = int(payload.get("max_emails") or MAX_EMAILS_PER_RUN)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Maximum email count must be a whole number."}), 400
    if not 1 <= max_emails <= MAX_EMAILS_PER_RUN:
        return jsonify({"success": False, "error": f"Maximum emails must be between 1 and {MAX_EMAILS_PER_RUN}."}), 400

    job = create_payment_report_job()
    session_snapshot = dict(session)

    def run_report():
        from processes.payment.payment_report import PaymentReportProcess
        try:
            update_payment_report_job(job["job_id"], status="running", stage="connecting", message="Connecting to Outlook Desktop…", progress=5)
            result = PaymentReportProcess().generate(
                folder_entry_id=folder_entry_id,
                store_id=store_id,
                date_from=date_from,
                date_to=date_to,
                output_filename=filename,
                rules=rules,
                max_emails=max_emails,
                progress_callback=lambda update: update_payment_report_job(job["job_id"], status="running", **update),
            )
            update_payment_report_job(
                job["job_id"],
                status="completed",
                stage="completed",
                progress=100,
                message=result["message"],
                email_count=result["email_count"],
                attachment_count=result["attachment_count"],
                report_rows=result["report_rows"],
                skipped_attachments=result["skipped_attachments"],
                filename=result["filename"],
                output_path=result["output_path"],
            )
            if result["filename"]:
                record_audit_event(
                    "generate_payment_report",
                    "payment",
                    result["filename"],
                    details={"email_count": result["email_count"], "report_rows": result["report_rows"]},
                )
            try:
                record_activity(
                    session_snapshot,
                    activity_type="Generate",
                    category="Payment",
                    input_filename=result.get("filename") or filename,
                )
            except Exception:
                pass
        except Exception as exc:
            try:
                record_activity(
                    session_snapshot,
                    activity_type="Generate",
                    category="Payment",
                    input_filename=filename,
                    error_summary=str(exc),
                )
            except Exception:
                pass
            logger.exception("Payment Report job %s failed", job["job_id"])
            update_payment_report_job(
                job["job_id"],
                status="error",
                stage="error",
                message="Payment Report could not be generated.",
                error=str(exc)[:500],
            )
        finally:
            with _PAYMENT_REPORT_THREADS_LOCK:
                _PAYMENT_REPORT_THREADS.discard(threading.current_thread())

    worker = threading.Thread(target=run_report, name=f"payment-report-{job['job_id'][:8]}", daemon=True)
    with _PAYMENT_REPORT_THREADS_LOCK:
        _PAYMENT_REPORT_THREADS.add(worker)
    worker.start()
    return jsonify({"success": True, "job_id": job["job_id"], "job": _public_payment_report_job(job)}), 202


@payment_bp.route("/report/progress/<job_id>", methods=["GET"])
def payment_report_progress(job_id: str):
    from processes.payment.payment_report_jobs import get_payment_report_job
    job = get_payment_report_job(job_id)
    if not job:
        return jsonify({"success": False, "error": "Payment Report job not found or expired."}), 404
    return jsonify({"success": True, "job": _public_payment_report_job(job)})


@payment_bp.route("/report/download/<job_id>", methods=["GET"])
def payment_report_download(job_id: str):
    from pathlib import Path
    from processes.payment.payment_report import PAYMENT_REPORT_OUTPUT_DIR
    from processes.payment.payment_report_jobs import get_payment_report_job

    job = get_payment_report_job(job_id)
    if not job or job.get("status") != "completed" or not job.get("output_path"):
        return jsonify({"success": False, "error": "Payment Report workbook is not ready."}), 404
    output_dir = Path(PAYMENT_REPORT_OUTPUT_DIR).resolve()
    output_path = Path(job["output_path"]).resolve()
    if not output_path.is_relative_to(output_dir) or not output_path.is_file():
        return jsonify({"success": False, "error": "Payment Report workbook not found."}), 404
    try:
        record_activity(
            session,
            activity_type="Download",
            category="Payment",
            input_filename=output_path.name,
        )
    except Exception:
        pass
    return send_file(
        output_path,
        as_attachment=True,
        download_name=output_path.name,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        max_age=0,
    )

@payment_bp.route("/api/rules/import", methods=["POST"])
def api_import_payment_rules():
    """Preview (dry_run) or apply an uploaded Payment Rules bundle."""
    service = PaymentService()
    dry_run = False
    if request.files:
        file_obj = request.files.get("file")
        if not file_obj:
            return jsonify({"success": False, "error": "No import file was provided."}), 400
        raw = file_obj.read(_RULES_IMPORT_MAX_BYTES + 1)
        if len(raw) > _RULES_IMPORT_MAX_BYTES:
            return jsonify({"success": False, "error": "Import file is too large (maximum 2 MB)."}), 413
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return jsonify({"success": False, "error": f"Invalid JSON import file: {exc}"}), 400
        dry_run = str(request.form.get("dry_run") or "").strip().lower() in ("1", "true", "yes")
    else:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"success": False, "error": "JSON body is required."}), 400
        dry_run = bool(data.get("dry_run", False))
        if "bundle" in data:
            payload = data.get("bundle")
        elif "payload" in data:
            payload = data.get("payload")
        else:
            payload = {
                key: value for key, value in data.items()
                if key not in ("dry_run", "summary")
            }
    try:
        result = service.import_payment_rules(payload, dry_run=dry_run)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not dry_run:
        record_audit_event(
            "import_payment_rules",
            "payment",
            f"{result.get('bundle', {}).get('format', 'bundle')}:{result.get('diff', {}).get('summary', {}).get('total', 0)} changes",
        )
    return jsonify({
        "success": True,
        "dry_run": dry_run,
        "imported": not dry_run,
        "changed": result.get("changed", False),
        "diff": result.get("diff"),
        "diff_summary": (result.get("diff") or {}).get("summary"),
        "summary": result.get("summary"),
        "bundle": result.get("bundle"),
        "rules": result.get("rules"),
    })
