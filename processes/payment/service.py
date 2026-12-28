"""
Payment Operations Service.

Core manager orchestrating:
- Storage management under data/payment/
- Uploading and parsing channel statements (bKash, Nagad, Bank feeds, Gateway settlements)
- Consolidated Daily Collection summaries
- Gateway settlement reconciliation
"""

import json
import logging
import re
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import pandas as pd

from core.config import DATA_DIR
from core.storage import atomic_write_json
from processes.payment.models import PaymentTransaction, ChannelCollectionSummary
from processes.payment.collection_processor import CollectionProcessor
from processes.payment.gateway_settlement import GatewaySettlementEngine
from processes.payment.payment_database import PaymentDatabaseManager, OPERATION_TYPES, DEFAULT_TEMPLATE_COLUMNS
from processes.payment.breakdown_processor import (
    BreakdownProcessor,
    PAYMENT_RULES_LOCK,
    normalize_column_field_map,
)

logger = logging.getLogger(__name__)

PAYMENT_DIR = DATA_DIR / "payment"
PAYMENT_SOURCES_DIR = PAYMENT_DIR / "sources"
PAYMENT_REPORTS_DIR = PAYMENT_DIR / "reports"
PAYMENT_MANIFEST_FILE = PAYMENT_DIR / "manifest.json"

for d in (PAYMENT_DIR, PAYMENT_SOURCES_DIR, PAYMENT_REPORTS_DIR):
    d.mkdir(parents=True, exist_ok=True)


PAYMENT_SOURCE_SLOTS = {
    "mfs_bkash": {
        "key": "mfs_bkash",
        "name": "bKash Merchant Statement",
        "channel": "bKash",
        "channel_type": "MFS",
        "icon": "fa-mobile-screen",
        "description": "Daily bKash merchant collection statement (Excel/CSV).",
    },
    "mfs_nagad": {
        "key": "mfs_nagad",
        "name": "Nagad Business Feed",
        "channel": "Nagad",
        "channel_type": "MFS",
        "icon": "fa-money-bill-wave",
        "description": "Daily Nagad wallet collection feed (Excel/CSV).",
    },
    "bank_collection": {
        "key": "bank_collection",
        "name": "Bank Direct Depository",
        "channel": "Bank",
        "channel_type": "Bank",
        "icon": "fa-building-columns",
        "description": "Direct counter and corporate banking collection statement (Excel/CSV).",
    },
    "gateway_settlement": {
        "key": "gateway_settlement",
        "name": "Gateway Settlement Batch",
        "channel": "Gateway",
        "channel_type": "Gateway",
        "icon": "fa-credit-card",
        "description": "Online payment gateway settlement report (SSLCommerz/PortWallet).",
    },
}


class PaymentService:
    """Core domain service for Payment Operations."""

    def __init__(self, root_dir: Optional[Path] = None):
        self.root_dir = root_dir or PAYMENT_DIR
        self.sources_dir = self.root_dir / "sources"
        self.reports_dir = self.root_dir / "reports"
        self.manifest_path = self.root_dir / "manifest.json"

        for d in (self.root_dir, self.sources_dir, self.reports_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.processor = CollectionProcessor()
        self.settlement_engine = GatewaySettlementEngine()
        self.db_manager = PaymentDatabaseManager()
        self.breakdown_processor = BreakdownProcessor()
        self._ensure_manifest()

    def _ensure_manifest(self) -> Dict[str, Any]:
        if not self.manifest_path.exists():
            init_data = {
                "created_at": pd.Timestamp.now().isoformat(),
                "sources": {},
                "settings": {
                    "auto_reconcile": True,
                    "target_currency": "BDT",
                },
            }
            self._save_manifest(init_data)
            return init_data
        try:
            with open(self.manifest_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"sources": {}}

    def _save_manifest(self, data: Dict[str, Any]) -> None:
        atomic_write_json(self.manifest_path, data, indent=2)

    def get_manifest(self) -> Dict[str, Any]:
        return self._ensure_manifest()

    def get_source_slots(self) -> List[Dict[str, Any]]:
        """Return configured payment source slots with current status."""
        manifest = self.get_manifest()
        sources = manifest.get("sources", {})
        slots = []
        for key, info in PAYMENT_SOURCE_SLOTS.items():
            meta = sources.get(key)
            slots.append({
                **info,
                "is_uploaded": bool(meta),
                "original_filename": meta.get("original_filename") if meta else None,
                "row_count": meta.get("row_count", 0) if meta else 0,
                "uploaded_at": meta.get("uploaded_at") if meta else None,
            })
        return slots

    def upload_source_file(self, slot_key: str, file_obj) -> Dict[str, Any]:
        """Save and process an uploaded channel statement."""
        if slot_key not in PAYMENT_SOURCE_SLOTS:
            raise ValueError(f"Unknown payment source slot: {slot_key}")

        filename = Path(file_obj.filename).name
        ext = Path(filename).suffix.lower()
        if ext not in (".xlsx", ".xls", ".csv"):
            raise ValueError("Unsupported file format. Please upload .xlsx, .xls, or .csv.")

        target_path = self.sources_dir / f"{slot_key}{ext}"
        if hasattr(file_obj, "save"):
            file_obj.save(str(target_path))
        else:
            with open(target_path, "wb") as f:
                f.write(file_obj.read() if hasattr(file_obj, "read") else file_obj)

        # Parse row count
        row_count = 0
        try:
            if ext == ".csv":
                df = pd.read_csv(target_path)
            else:
                df = pd.read_excel(target_path)
            row_count = len(df)
        except Exception as e:
            logger.warning(f"Could not parse row count: {e}")

        manifest = self.get_manifest()
        sources = manifest.get("sources", {})
        sources[slot_key] = {
            "stored_filename": target_path.name,
            "original_filename": filename,
            "row_count": row_count,
            "uploaded_at": pd.Timestamp.now().isoformat(),
        }
        manifest["sources"] = sources
        self._save_manifest(manifest)

        return sources[slot_key]

    def delete_source_file(self, slot_key: str) -> bool:
        """Remove an uploaded payment statement."""
        manifest = self.get_manifest()
        sources = manifest.get("sources", {})
        if slot_key in sources:
            fname = sources[slot_key].get("stored_filename")
            if fname:
                fp = self.sources_dir / fname
                if fp.exists():
                    fp.unlink()
            del sources[slot_key]
            manifest["sources"] = sources
            self._save_manifest(manifest)
            return True
        return False

    def get_daily_collections_summary(self) -> Dict[str, Any]:
        """Consolidate all active channels into high-level KPI and breakdown."""
        manifest = self.get_manifest()
        sources = manifest.get("sources", {})

        all_transactions: List[PaymentTransaction] = []
        channel_summaries: List[ChannelCollectionSummary] = []

        for slot_key, slot_def in PAYMENT_SOURCE_SLOTS.items():
            meta = sources.get(slot_key)
            if not meta:
                continue

            fp = self.sources_dir / meta["stored_filename"]
            if not fp.exists():
                continue

            try:
                ext = fp.suffix.lower()
                df = pd.read_csv(fp) if ext == ".csv" else pd.read_excel(fp)
                txns = self.processor.process_dataframe(df, slot_def["channel"], slot_def["channel_type"])
                all_transactions.extend(txns)
                ch_summary = self.processor.aggregate_channel_summary(txns, slot_def["channel"], slot_def["channel_type"])
                channel_summaries.append(ch_summary)
            except Exception as e:
                logger.error(f"Error parsing channel statement {slot_key}: {e}")

        total_txns = len(all_transactions)
        total_gross = sum(t.amount for t in all_transactions)
        total_fees = sum(t.fee for t in all_transactions)
        total_net = sum(t.net_amount for t in all_transactions)

        mfs_gross = sum(s.gross_amount for s in channel_summaries if s.channel_type == "MFS")
        bank_gross = sum(s.gross_amount for s in channel_summaries if s.channel_type == "Bank")
        gateway_gross = sum(s.gross_amount for s in channel_summaries if s.channel_type == "Gateway")

        return {
            "total_transactions": total_txns,
            "total_gross_collections": round(total_gross, 2),
            "total_fees": round(total_fees, 2),
            "total_net_collections": round(total_net, 2),
            "mfs_collections": round(mfs_gross, 2),
            "bank_collections": round(bank_gross, 2),
            "gateway_collections": round(gateway_gross, 2),
            "channel_summaries": [s.__dict__ for s in channel_summaries],
            "recent_transactions": [t.__dict__ for t in all_transactions[:30]],
        }

    # ========================================================================
    # PAYMENT DATABASE & TEMPLATES DELEGATION
    # ========================================================================
    def save_payment_database(self, file_obj) -> Dict[str, Any]:
        """Save and analyze uploaded Master Payment Database."""
        return self.db_manager.save_database_file(file_obj)

    def get_payment_database_meta(self) -> Dict[str, Any]:
        """Get summary metadata of the master payment database."""
        return self.db_manager.get_metadata()

    def search_payment_database(self, query: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Search payments by CHQ Amount or Company Name."""
        return self.db_manager.search_payments(query, limit=limit)

    def verify_payment_voucher(self, payment_info: Dict[str, Any]) -> Tuple[bool, str]:
        """Verify a selected voucher against the current master database."""
        return self.db_manager.verify_voucher(payment_info)

    def append_payment_database_rows(self, raw_text: str) -> Dict[str, Any]:
        """Append pasted spreadsheet rows directly to master database."""
        return self.db_manager.append_raw_rows(raw_text)

    def get_template_formats(self) -> List[Dict[str, Any]]:
        """Get list of operation template formats (CHQ, Cash, Card, FTR)."""
        return self.db_manager.get_template_formats()

    def get_mapping_database_fields(self) -> List[Dict[str, str]]:
        """Return user-friendly database fields available for template column mapping."""
        return [
            {"value": "DB:COMPANY", "label": "Company Name", "key": "COMPANY"},
            {"value": "DB:WIC", "label": "Source / WIC", "key": "WIC"},
            {"value": "DB:ACCOUNT_NO", "label": "Master Account Number", "key": "ACCOUNT_NO"},
            {"value": "DB:CHQ_NO", "label": "CHQ / Instrument Number", "key": "CHQ_NO"},
            {"value": "DB:AMOUNT", "label": "Target Payment Amount", "key": "AMOUNT"},
            {"value": "DB:ISSUE_BANK", "label": "Issue Bank", "key": "ISSUE_BANK"},
            {"value": "DB:BANK", "label": "Bank (Issue Bank)", "key": "BANK"},
            {"value": "DB:DEPOSITED_BANK", "label": "Deposited Bank", "key": "DEPOSITED_BANK"},
            {"value": "DB:MSISDN", "label": "Subscriber MSISDN", "key": "MSISDN"},
            {"value": "DB:AUTH_CODE", "label": "Card Authorization Code", "key": "AUTH_CODE"},
            {"value": "DB:PAYMENT_TYPE", "label": "Payment Type", "key": "PAYMENT_TYPE"},
            {"value": "DB:DATE", "label": "Posting / Generation Date", "key": "DATE"},
            {"value": "DB:GENERATION_DATE", "label": "Generation Date", "key": "GENERATION_DATE"},
            {"value": "DB:CQ_DATE", "label": "CQ / Instrument Date", "key": "CQ_DATE"},
            {"value": "DB:RECEIVING_DATE", "label": "Receiving Date", "key": "RECEIVING_DATE"},
            {"value": "DB:DEPOSITED_DATE", "label": "Deposited Date", "key": "DEPOSITED_DATE"},
            {"value": "DB:POSTING_STATUS", "label": "Posting Status", "key": "POSTING_STATUS"},
        ]

    def get_database_headers(self) -> List[str]:
        """Return raw Master Database headers for manual column mapping."""
        return self.db_manager.get_database_headers()

    def get_format_source_fields(self) -> List[Dict[str, str]]:
        """Return canonical FTR/operation format source fields for Rules Studio."""
        from processes.payment.breakdown_processor import get_format_source_fields
        return get_format_source_fields()

    def upload_custom_template(self, op_type: str, file_obj) -> Dict[str, Any]:
        """Upload custom format template for an operation."""
        return self.db_manager.upload_custom_template(op_type, file_obj)

    # ========================================================================
    # BREAKDOWN PARSING, RECONCILIATION & GENERATION DELEGATION
    # ========================================================================
    def parse_breakdown_file(self, file_obj, column_mapping: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        """Parse uploaded breakdown file."""
        return self.breakdown_processor.parse_breakdown_file(file_obj, column_mapping=column_mapping)

    def parse_breakdown_text(self, text: str, column_mapping: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        """Parse pasted breakdown tabular text."""
        return self.breakdown_processor.parse_pasted_text(text, column_mapping=column_mapping)

    def calculate_variance(self, breakdown_rows: List[Dict[str, Any]], target_amount: float) -> Dict[str, Any]:
        """Calculate total breakdown amount vs target CHQ amount variance."""
        return self.breakdown_processor.calculate_variance(breakdown_rows, target_amount)

    def generate_payment_output(
        self,
        payment_info: Dict[str, Any],
        breakdown_rows: List[Dict[str, Any]],
        posting_date: Optional[str] = None,
        payment_column: Optional[str] = None,
        matched_amount_column: Optional[str] = None,
        download_style: str = "colored",
    ) -> Dict[str, Any]:
        """Generate final Excel output workbook matching the operation template."""
        return self.breakdown_processor.generate_payment_output(
            payment_info=payment_info,
            breakdown_rows=breakdown_rows,
            posting_date=posting_date,
            payment_column=payment_column,
            matched_amount_column=matched_amount_column,
            download_style=download_style,
        )

    def get_recent_history(self) -> List[Dict[str, Any]]:
        """Get recent processed payment batches."""
        return self.breakdown_processor.get_recent_history()

    def get_processed_file_path(self, filename: str) -> Optional[Path]:
        """Get path to a generated output file."""
        from processes.payment.payment_database import PAYMENT_PROCESSED_DIR
        safe_name = Path(filename).name
        target = PAYMENT_PROCESSED_DIR / safe_name
        return target if target.exists() else None

    def get_operation_types(self) -> List[str]:
        """Return built-in operation types plus any custom operations defined in rules."""
        rules = self.get_payment_rules()
        op_rules = rules.get("operation_rules", {})
        result = list(OPERATION_TYPES)
        seen = {op.upper() for op in result}
        for key in op_rules.keys():
            ku = str(key).strip().upper()
            if ku and ku not in seen:
                result.append(ku)
                seen.add(ku)
        return result

    def add_operation_type(self, op_name: str, template_copy: str = "FTR") -> Dict[str, Any]:
        """Register a new custom operation type in payment_rules.json."""
        clean_op = re.sub(r"[^A-Za-z0-9_-]", "", str(op_name or "").strip()).upper()
        if not clean_op:
            raise ValueError("Operation type name is required (letters/numbers only).")
        with PAYMENT_RULES_LOCK:
            rules = self.get_payment_rules()
            op_rules = rules.setdefault("operation_rules", {})
            if clean_op in op_rules:
                raise ValueError(f"Operation '{clean_op}' already exists.")
            base = op_rules.get(template_copy.upper(), {})
            op_rules[clean_op] = {
                "remarks_formula": base.get("remarks_formula", '={WIC} & "_BDT" & {AMOUNT}'),
                "reason_code_formula": base.get("reason_code_formula", "BDT{AMOUNT}"),
                "card_type": clean_op,
                "check_number": clean_op,
                "column_field_map": normalize_column_field_map(base.get("column_field_map")),
            }
            return self.save_payment_rules(rules)

    def delete_operation_type(self, op_name: str) -> Dict[str, Any]:
        """Remove a custom operation type (built-in FTR/CHQ/CASH/CARD cannot be deleted)."""
        clean_op = str(op_name or "").strip().upper()
        builtin = {op.upper() for op in OPERATION_TYPES}
        if clean_op in builtin:
            raise ValueError(f"Built-in operation '{clean_op}' cannot be deleted.")
        with PAYMENT_RULES_LOCK:
            rules = self.get_payment_rules()
            op_rules = rules.get("operation_rules", {})
            if clean_op in op_rules:
                del op_rules[clean_op]
            return self.save_payment_rules(rules)

    def save_conditional_rule(self, rule_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update an IR-style conditional payment rule."""
        import uuid
        with PAYMENT_RULES_LOCK:
            rules = self.get_payment_rules()
            cond_rules = rules.setdefault("conditional_rules", [])
            rule_id = str(rule_data.get("id") or "").strip() or f"pay_rule_{uuid.uuid4().hex[:8]}"
            clean_rule = {
                "id": rule_id,
                "title": str(rule_data.get("title") or "Untitled Payment Rule").strip(),
                "description": str(rule_data.get("description") or "").strip(),
                "operation_type": str(rule_data.get("operation_type") or "ALL").strip().upper(),
                "is_active": bool(rule_data.get("is_active", True)),
                "filters_logic": "OR" if str(rule_data.get("filters_logic") or "AND").upper() == "OR" else "AND",
                "filters": list(rule_data.get("filters") or []),
                "actions": {
                    "remarks_formula": str((rule_data.get("actions") or {}).get("remarks_formula") or "").strip(),
                    "reason_code_formula": str((rule_data.get("actions") or {}).get("reason_code_formula") or "").strip(),
                    "check_number": str((rule_data.get("actions") or {}).get("check_number") or "").strip(),
                    "card_type": str((rule_data.get("actions") or {}).get("card_type") or "").strip(),
                },
            }
            idx = next((i for i, r in enumerate(cond_rules) if r.get("id") == rule_id), None)
            if idx is not None:
                cond_rules[idx] = clean_rule
            else:
                cond_rules.insert(0, clean_rule)
            self.save_payment_rules(rules)
            return clean_rule

    def toggle_conditional_rule(self, rule_id: str, is_active: bool) -> Dict[str, Any]:
        """Enable or disable a conditional payment rule."""
        with PAYMENT_RULES_LOCK:
            rules = self.get_payment_rules()
            cond_rules = rules.setdefault("conditional_rules", [])
            for r in cond_rules:
                if r.get("id") == rule_id:
                    r["is_active"] = bool(is_active)
                    self.save_payment_rules(rules)
                    return r
        raise ValueError(f"Conditional rule '{rule_id}' not found.")

    def delete_conditional_rule(self, rule_id: str) -> List[Dict[str, Any]]:
        """Delete a conditional payment rule by id."""
        with PAYMENT_RULES_LOCK:
            rules = self.get_payment_rules()
            cond_rules = rules.get("conditional_rules", [])
            rules["conditional_rules"] = [r for r in cond_rules if r.get("id") != rule_id]
            self.save_payment_rules(rules)
            return rules["conditional_rules"]

    def get_payment_rules(self) -> Dict[str, Any]:
        """Fetch active payment rules configuration."""
        from processes.payment.breakdown_processor import get_payment_rules, PAYMENT_RULES_FILE
        with PAYMENT_RULES_LOCK:
            rules = get_payment_rules()
            if not rules:
                return self.reset_payment_rules()
            return rules

    def save_payment_rules(
        self,
        rules: Dict[str, Any],
        *,
        action: str = "save",
        summary: Optional[str] = None,
        source: str = "studio",
    ) -> Dict[str, Any]:
        """Persist updated payment rules to JSON file (normalizing column mappings).

        Every successful save also records a version history snapshot unless its
        fingerprint matches the most recent snapshot.
        """
        from processes.payment.breakdown_processor import PAYMENT_RULES_FILE
        with PAYMENT_RULES_LOCK:
            clean_rules = dict(rules or {})
            op_rules = clean_rules.get("operation_rules")
            if isinstance(op_rules, dict):
                clean_ops: Dict[str, Any] = {}
                for op_key, op_data in op_rules.items():
                    if isinstance(op_data, dict):
                        clean_op_data = dict(op_data)
                        if "column_field_map" in clean_op_data:
                            clean_op_data["column_field_map"] = normalize_column_field_map(clean_op_data.get("column_field_map"))
                        clean_ops[op_key] = clean_op_data
                    else:
                        clean_ops[op_key] = op_data
                clean_rules["operation_rules"] = clean_ops
            PAYMENT_RULES_FILE.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(PAYMENT_RULES_FILE, clean_rules, indent=2)
            try:
                from processes.payment.rules_history import record_rules_version
                record_rules_version(
                    clean_rules,
                    action=action,
                    summary=summary,
                    source=source,
                    force=(str(action or "").lower() == "restore"),
                )
            except Exception as exc:  # History must never block saving live rules.
                logger.warning("Could not record payment rules version: %s", exc)
            return clean_rules

    # ------------------------------------------------------------------
    # Version history / import-export / diff preview
    # ------------------------------------------------------------------

    def list_rules_versions(self) -> List[Dict[str, Any]]:
        """List stored rule versions newest-first, marking the current version."""
        from processes.payment.rules_history import (
            list_rules_versions,
            rules_fingerprint,
        )
        versions = list_rules_versions()
        current_fp = rules_fingerprint(self.get_payment_rules())
        for version in versions:
            version["is_current"] = version.get("fingerprint") == current_fp
        return versions

    def get_rules_version(self, version_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single stored rule snapshot (metadata + full ``rules``)."""
        from processes.payment.rules_history import get_rules_version
        return get_rules_version(version_id)

    def delete_rules_version(self, version_id: str) -> bool:
        """Delete a stored version snapshot."""
        from processes.payment.rules_history import delete_rules_version
        return delete_rules_version(version_id)

    def restore_rules_version(self, version_id: str) -> Dict[str, Any]:
        """Restore a previous snapshot, recording the restore as a new version."""
        from processes.payment.rules_history import diff_rules, get_rules_version
        snapshot = get_rules_version(version_id)
        if not snapshot:
            raise ValueError(f"Payment rules version '{version_id}' was not found.")
        target_rules = snapshot.get("rules") or {}
        before = self.get_payment_rules()
        diff = diff_rules(before, target_rules)
        restored = self.save_payment_rules(
            target_rules,
            action="restore",
            summary=f"Restored snapshot from {snapshot.get('created_at') or version_id}",
            source=f"version:{version_id}",
        )
        return {
            "rules": restored,
            "restored_from": version_id,
            "snapshot": {
                key: snapshot.get(key)
                for key in ("id", "created_at", "action", "summary", "stats")
            },
            "diff": diff,
        }

    def export_payment_rules(self) -> Dict[str, Any]:
        """Build a downloadable export bundle for the current rules."""
        from processes.payment.rules_history import build_export_bundle
        return build_export_bundle(self.get_payment_rules())

    def import_payment_rules(self, payload: Any, *, dry_run: bool = False) -> Dict[str, Any]:
        """Validate and optionally apply an imported rules bundle.

        Missing top-level sections are filled from the current rules so partial
        imports never silently wipe unrelated settings.
        """
        from processes.payment.rules_history import (
            diff_rules,
            extract_import_bundle,
            summarize_rules,
        )
        candidate, bundle_meta = extract_import_bundle(payload)
        current = self.get_payment_rules()
        merged: Dict[str, Any] = dict(current) if isinstance(current, dict) else {}
        for key, value in candidate.items():
            merged[key] = value
        diff = diff_rules(current, merged)
        stats = summarize_rules(merged)
        result: Dict[str, Any] = {
            "dry_run": bool(dry_run),
            "changed": bool(diff.get("has_changes")),
            "diff": diff,
            "summary": stats,
            "bundle": bundle_meta,
            "rules": merged,
        }
        if dry_run:
            return result
        saved = self.save_payment_rules(
            merged,
            action="import",
            summary=f"Imported rules bundle ({stats.get('operations', 0)} operations, {stats.get('conditional_rules', 0)} conditional rules)",
            source="import",
        )
        result["rules"] = saved
        result["summary"] = summarize_rules(saved)
        return result

    def reset_payment_rules(self) -> Dict[str, Any]:
        """Reset payment rules to system defaults."""
        default_rules = {
            "column_mappings": {
                "msisdn": [
                    "mobile_number", "mobilenumber", "mobile_no", "msisdn", "mobile", "phone",
                    "subscriber", "subscriber_no", "number", "subscriber no", "phone number", "contact_no"
                ],
                "amount": [
                    "total_payable_amount", "total payable amount", "totalpayableamount",
                    "payable_amount", "payable amount", "payment_amount", "payment amount",
                    "paymentamount", "amount", "allocated amount", "breakdown amount",
                    "paid amount", "chq amount", "bdt", "taka", "last_month_invoice_amount"
                ],
                "account": [
                    "account_number", "account number", "account", "account no", "account_no",
                    "acct", "acct no", "master_account_no", "master account no", "master account", "a.c no"
                ],
                "remarks": [
                    "customer_name", "customer name", "remarks", "remark", "note", "narration", "comment"
                ]
            },
            "msisdn_rules": {
                "auto_prefix_880": True,
                "strip_decimal_floats": True,
                "target_length": 13,
                "prefix": "880"
            },
            "date_rules": {
                "date_source": "generation_date",
                "date_format": "YYYYMMDD"
            },
            "format_rules": {
                "payment_method_code": "3001",
                "ftr_check_number": "FTR",
                "default_account_type": "Domestic"
            },
            "processing_rules": {
                "skip_zero_amount": True,
                "amount_decimal_places": 4,
                "require_valid_msisdn": True,
                "omit_total_row": True
            },
            "operation_rules": {
                "FTR": {
                    "remarks_formula": '={WIC} & "_BDT" & {AMOUNT}',
                    "reason_code_formula": "BDT{AMOUNT}",
                    "card_type": "CHECK",
                    "check_number": "FTR",
                    "column_field_map": {}
                },
                "CHQ": {
                    "remarks_formula": '="CHQ" & {CHQ_NO} & "_BDT" & {AMOUNT}',
                    "reason_code_formula": "BDT{AMOUNT}",
                    "card_type": "CHECK",
                    "check_number": "{CHQ_NO}",
                    "column_field_map": {}
                },
                "CASH": {
                    "remarks_formula": '={WIC} & "_BDT" & {AMOUNT}',
                    "reason_code_formula": "BDT{AMOUNT}",
                    "card_type": "CASH",
                    "check_number": "CASH",
                    "column_field_map": {}
                },
                "CARD": {
                    "remarks_formula": '={WIC} & "_AUTH" & {AUTH_CODE} & "_BDT" & {AMOUNT}',
                    "reason_code_formula": "AUTH{AUTH_CODE}",
                    "card_type": "CARD",
                    "check_number": "{AUTH_CODE}",
                    "column_field_map": {}
                }
            },
            "vlookup_table": {
                "EBL": "Eastern Bank PLC",
                "DBBL": "Dutch-Bangla Bank",
                "KCP": "Key Corporate",
            },
            "conditional_rules": [
                {
                    "id": "pay_rule_ebl_vlookup",
                    "title": "EBL Bank VLOOKUP Remarks",
                    "description": "When Issue Bank is EBL, map bank name via VLOOKUP(E, A:B, 2, FALSE) into Remarks.",
                    "operation_type": "FTR",
                    "is_active": False,
                    "filters_logic": "AND",
                    "filters": [
                        {"column": "BANK", "operator": "equals", "value": "EBL"},
                    ],
                    "actions": {
                        "remarks_formula": '=VLOOKUP(E, A:B, 2, FALSE) & "_" & C',
                        "reason_code_formula": "",
                        "check_number": "",
                        "card_type": "",
                    },
                }
            ],
        }
        return self.save_payment_rules(
            default_rules,
            action="reset",
            summary="Reset all rules to factory defaults",
            source="reset",
        )
