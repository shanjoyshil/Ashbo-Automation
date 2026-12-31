"""
IR Unbill Processing Service & Business Logic.

Handles:
1. Roaming Subscribers (Robi) & Airtel IR Local Info ingestion into Database.xlsx.
   Database columns: MSISDN, Master Account, Company Name, Account Number, C. Holder Name, Card No, Expiry, BANK.
2. Daily Unbill File ingestion (drops 'SL', prefixes 1st MSISDN with '880', preserves original 2nd MSISDN).
3. VLOOKUP against Database to populate MasterAccount, Company Name, Card Holder Name, Card, Exp, Exp2, Bank, $$$.
   - Exp2 formula: =RIGHT(X2,2)&LEFT(X2,2)
   - $$$ formula: =ROUND(R2/<dollar_rate>, 2)
4. KPI Metric calculation:
   - Total MSISDN
   - Total ACCT_CUR_BALANCE
   - Total UNBILLED_AMOUNT
   - Total CREDIT_EXPOSURE
5. Previous Easypay Deduction file / text ingestion (strips 'IRUB' & text suffixes from Remarks, isolates 8801XXXXXXXXX).
6. Classification into:
   - Working File (Eligible for deduction)
   - Don't Deduct File (Excluded: No Card Number, Card Expired, or Already Deducted in Previous Easypay)
   - Unbill Consolidated Master File
"""

import io
import json
import logging
import math
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from core.storage import atomic_write_json
import pandas as pd
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename
from core.security import dpapi_encrypt, dpapi_decrypt

logger = logging.getLogger(__name__)

# Base Paths
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
IR_UNBILL_DIR = DATA_DIR / "ir_unbill"
SOURCES_DIR = IR_UNBILL_DIR / "sources"
DATABASE_DIR = IR_UNBILL_DIR / "database"
TEMPLATES_DIR = IR_UNBILL_DIR / "templates"
REPORTS_DIR = IR_UNBILL_DIR / "reports"
MANIFEST_FILE = IR_UNBILL_DIR / "manifest.json"

for d in (SOURCES_DIR, DATABASE_DIR, TEMPLATES_DIR, REPORTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

from processes.ir_unbill.constants import (
    DATABASE_COLUMNS,
    ERM_EMAIL_MAP,
    SLOT_DEFINITIONS,
    TEMPLATE_COLUMNS,
    UNBILL_REPORT_COLUMNS,
)
from processes.ir_unbill.helpers import (
    _clean_str,
    _extract_msisdn_from_remarks,
    _find_col_by_aliases,
    _find_msisdn_col,
    _format_msisdn,
    compute_unbill_kpi_metrics,
    is_card_expired,
    parse_currency_num,
)

_db_df_cache: Optional[pd.DataFrame] = None
_db_df_cache_sig: Optional[Tuple[str, int, int]] = None


def _db_file_sig(path: Path) -> Optional[Tuple[str, int, int]]:
    try:
        st = path.stat()
        return (str(path.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


_kam_cache: Optional[Dict[str, Dict[str, Any]]] = None
_kam_cache_mtime: float = 0.0


class IRUnbillService:
    """Core processing engine for IR Unbill workflow."""

    def __init__(self) -> None:
        for d in (SOURCES_DIR, DATABASE_DIR, TEMPLATES_DIR, REPORTS_DIR):
            d.mkdir(parents=True, exist_ok=True)
        self._ensure_default_template()

    def _ensure_default_template(self) -> None:
        """Create standard 27-column unbill template if not present."""
        tpl_path = TEMPLATES_DIR / "unbill_template.xlsx"
        if not tpl_path.exists():
            try:
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Unbill Template"
                ws.append(TEMPLATE_COLUMNS)
                header_fill = PatternFill(start_color="FFF082", end_color="FFF082", fill_type="solid")
                header_font = Font(name="Calibri", size=9, bold=True, color="000000")
                for cell in ws[1]:
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                wb.save(str(tpl_path))
            except Exception as exc:
                logger.warning(f"Could not initialize default template: {exc}")

    def _get_default_manifest(self) -> Dict[str, Any]:
        return {
            "sources": {k: None for k in SLOT_DEFINITIONS if k != "template"},
            "template": {
                "slot_key": "template",
                "original_filename": "unbill_template.xlsx",
                "stored_filename": "unbill_template.xlsx",
                "row_count": 0,
                "columns": TEMPLATE_COLUMNS,
                "file_size": (TEMPLATES_DIR / "unbill_template.xlsx").stat().st_size
                if (TEMPLATES_DIR / "unbill_template.xlsx").exists()
                else 0,
                "uploaded_at": datetime.now().isoformat(),
            },
            "database": None,
            "reports": None,
            "dollar_rate": 122.50,
            "excel_password": "",
            "excel_passwords": {
                "robi": "",
                "airtel": "",
            },
            "kpi_metrics": {
                "total_msisdn": 0,
                "total_current_balance": 0.0,
                "total_unbilled_amount": 0.0,
                "total_credit_exposure": 0.0,
            },
            "previous_deductions_meta": {
                "loaded_count": 0,
                "approved_count": 0,
                "declined_count": 0,
                "source_type": None,
                "original_filename": None,
                "updated_at": None,
            },
            "rules": {
                "previous_deduction_mode": "approved_only",  # 'approved_only', 'all', 'disabled'
                "previous_deduction_scope": "irub_only",
                "exclude_expired_cards": True,
                "exclude_no_cards": True,
                "exclude_card_remarks": True,
                "manual_dont_deduct": [],
                "manual_force_working": [],
                "fixed_decline_msisdn": ["8801844170355", "8801817182525"],
            },
            "updated_at": datetime.now().isoformat(),
        }

    def get_manifest(self) -> Dict[str, Any]:
        """Read current state manifest."""
        if not MANIFEST_FILE.is_file():
            default_m = self._get_default_manifest()
            self._save_manifest(default_m)
            return default_m
        try:
            with open(MANIFEST_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Ensure schema completeness
            default_m = self._get_default_manifest()
            for k, v in default_m.items():
                if k not in data:
                    data[k] = v
            if "sources" not in data:
                data["sources"] = default_m["sources"]
            if "rules" not in data or not isinstance(data["rules"], dict):
                data["rules"] = default_m["rules"]
            else:
                for rk, rv in default_m["rules"].items():
                    if rk not in data["rules"]:
                        data["rules"][rk] = rv
            # Decrypt stored passwords in-memory
            if "excel_password" in data and data["excel_password"]:
                data["excel_password"] = dpapi_decrypt(str(data["excel_password"]))
            if "excel_passwords" in data and isinstance(data["excel_passwords"], dict):
                data["excel_passwords"] = {
                    k: dpapi_decrypt(str(v)) if v else ""
                    for k, v in data["excel_passwords"].items()
                }
            return data
        except Exception as exc:
            logger.error(f"Error loading IR Unbill manifest: {exc}")
            return self._get_default_manifest()

    def _save_manifest(self, data: Dict[str, Any]) -> None:
        try:
            data_to_save = dict(data)
            data_to_save["updated_at"] = datetime.now().isoformat()
            
            # Encrypt stored passwords at rest
            if "excel_password" in data_to_save and data_to_save["excel_password"]:
                data_to_save["excel_password"] = dpapi_encrypt(str(data_to_save["excel_password"]))
            if "excel_passwords" in data_to_save and isinstance(data_to_save["excel_passwords"], dict):
                data_to_save["excel_passwords"] = {
                    k: dpapi_encrypt(str(v)) if v else ""
                    for k, v in data_to_save["excel_passwords"].items()
                }

            atomic_write_json(MANIFEST_FILE, data_to_save, indent=2, default=str)
        except Exception as exc:
            logger.error(f"Failed to save IR Unbill manifest: {exc}")

    def set_dollar_rate(self, rate: float) -> float:
        """Update current dollar exchange rate."""
        manifest = self.get_manifest()
        manifest["dollar_rate"] = float(rate)
        self._save_manifest(manifest)
        return float(rate)

    def set_excel_password(self, password: str) -> str:
        """Update stored password for protected Excel files."""
        manifest = self.get_manifest()
        manifest["excel_password"] = str(password or "").strip()
        self._save_manifest(manifest)
        return manifest["excel_password"]

    def set_brand_password(self, brand: str, password: str) -> Dict[str, str]:
        """Update stored password specifically for Robi or Airtel Excel files."""
        manifest = self.get_manifest()
        pwds = manifest.get("excel_passwords", {})
        if not isinstance(pwds, dict):
            pwds = {"robi": "", "airtel": ""}
        brand_clean = str(brand or "").lower().strip()
        if brand_clean in ("robi", "roaming_subscribers"):
            pwds["robi"] = str(password or "").strip()
        elif brand_clean in ("airtel", "airtel_roaming"):
            pwds["airtel"] = str(password or "").strip()
        else:
            pwds[brand_clean] = str(password or "").strip()
        manifest["excel_passwords"] = pwds
        self._save_manifest(manifest)
        return pwds

    def get_slot_password(self, slot_key: str) -> str:
        """Resolve the appropriate password for a specific source slot."""
        manifest = self.get_manifest()
        pwds = manifest.get("excel_passwords", {})
        if not isinstance(pwds, dict):
            pwds = {}
        if slot_key == "roaming_subscribers":
            return pwds.get("robi") or manifest.get("excel_password") or ""
        if slot_key == "airtel_roaming":
            return pwds.get("airtel") or manifest.get("excel_password") or ""
        return pwds.get(slot_key) or manifest.get("excel_password") or ""

    def get_rules(self) -> Dict[str, Any]:
        """Get currently configured deduction and exclusion rules."""
        manifest = self.get_manifest()
        rules = manifest.get("rules")
        if not isinstance(rules, dict):
            rules = {}
        defaults = {
            "previous_deduction_mode": "approved_only",
            "previous_deduction_scope": "irub_only",
            "exclude_expired_cards": True,
            "exclude_no_cards": True,
            "exclude_card_remarks": True,
            "manual_dont_deduct": [],
            "manual_force_working": [],
            "custom_rules": [],
            "fixed_decline_msisdn": ["8801844170355", "8801817182525"],
            "phase2_rules": {
                "approved_status_terms": ["APPROV", "SUCCESS"],
                "declined_status_terms": ["DECLIN", "FAIL", "REJECT"],
                "post_approved": True,
                "posting_filter_enabled": False,
                "posting_filter_field": "remarks",
                "posting_filter_condition": "contains",
                "posting_filter_value": "IRUB",
                "corporate_route_field": "master_account",
                "corporate_route_condition": "exists",
                "corporate_route_value": "",
            },
        }
        for k, v in defaults.items():
            if k not in rules:
                rules[k] = v
        return rules

    def set_fixed_decline_numbers(self, numbers_input: Union[str, List[str]]) -> List[str]:
        """Save fixed MSISDNs that are always included in Decline SMS deliverables."""
        if isinstance(numbers_input, str):
            raw_tokens = re.split(r"[,;\s\n\r]+", numbers_input.strip())
        elif isinstance(numbers_input, (list, tuple, set)):
            raw_tokens = [str(x) for x in numbers_input]
        else:
            raw_tokens = []

        cleaned: List[str] = []
        for token in raw_tokens:
            m = _format_msisdn(token)
            if m and m not in cleaned:
                cleaned.append(m)

        manifest = self.get_manifest()
        if "rules" not in manifest or not isinstance(manifest["rules"], dict):
            manifest["rules"] = {}
        manifest["rules"]["fixed_decline_msisdn"] = cleaned
        self._save_manifest(manifest)
        return cleaned

    def quick_override_subscriber(self, msisdn: str, action: str) -> Dict[str, Any]:
        """
        Quick 1-click override for a subscriber MSISDN:
        - 'force_working': force into Working File (removes from manual_dont_deduct if present)
        - 'dont_deduct': force into Don't Deduct File (removes from manual_force_working if present)
        - 'clear': remove from both manual lists
        """
        clean_m = _format_msisdn(msisdn)
        if not clean_m:
            raise ValueError(f"Invalid MSISDN: {msisdn}")

        manifest = self.get_manifest()
        rules = manifest.get("rules", {})
        if not isinstance(rules, dict):
            rules = {}

        force_working = set(rules.get("manual_force_working", []))
        dont_deduct = set(rules.get("manual_dont_deduct", []))

        if action == "force_working":
            force_working.add(clean_m)
            dont_deduct.discard(clean_m)
        elif action == "dont_deduct":
            dont_deduct.add(clean_m)
            force_working.discard(clean_m)
        elif action == "clear":
            force_working.discard(clean_m)
            dont_deduct.discard(clean_m)
        else:
            raise ValueError(f"Unknown override action: {action}")

        rules["manual_force_working"] = sorted(list(force_working))
        rules["manual_dont_deduct"] = sorted(list(dont_deduct))
        manifest["rules"] = rules
        self._save_manifest(manifest)

        # Re-run report
        report_meta = {}
        if manifest.get("sources", {}).get("unbill_file"):
            try:
                report_meta = self.process_unbill_report()
            except Exception as e:
                logger.warning(f"Re-process report failed during quick override: {e}")

        return {
            "status": "success",
            "msisdn": clean_m,
            "action": action,
            "rules": rules,
            "reports": report_meta,
        }

    def add_custom_rule(self, rule_data: Dict[str, Any]) -> Dict[str, Any]:
        """Add a new custom rule to unbill processing rules and re-evaluate reports."""
        import uuid
        manifest = self.get_manifest()
        rules = manifest.get("rules", {})
        if not isinstance(rules, dict):
            rules = {}
        c_rules = rules.get("custom_rules", [])
        if not isinstance(c_rules, list):
            c_rules = []

        if len(c_rules) >= 100 and not any(r.get("id") == rule_data.get("id") for r in c_rules):
            raise ValueError("A maximum of 100 custom rules can be configured.")

        rule_id = str(rule_data.get("id") or f"rule_{uuid.uuid4().hex[:8]}")[:64]
        name = str(rule_data.get("name") or "Custom Rule").strip()[:80]
        allowed_fields = {"Company Name", "Master Account", "Account Number", "C. Holder Name", "Card No", "BANK", "MSISDN", "USD Amount"}
        allowed_conditions = {"contains", "equals", "starts_with", "less_than_equal", "has_letters"}
        raw_filters = rule_data.get("filters")
        if raw_filters is None:
            raw_filters = [{"field": rule_data.get("field") or "Card No", "condition": rule_data.get("condition") or "contains", "value": rule_data.get("value") or ""}]
        if not isinstance(raw_filters, list) or not raw_filters or len(raw_filters) > 20:
            raise ValueError("A rule must contain between 1 and 20 conditions.")
        filters = []
        for item in raw_filters:
            if not isinstance(item, dict):
                raise ValueError("Each condition must be an object.")
            field = str(item.get("field") or "").strip()
            condition = str(item.get("condition") or "").strip().lower()
            val = str(item.get("value") or "").strip()[:120]
            if field not in allowed_fields:
                raise ValueError("Choose a supported database field.")
            if condition not in allowed_conditions:
                raise ValueError("Choose a supported matching condition.")
            if condition != "has_letters" and not val:
                raise ValueError("A match value is required for each condition.")
            filters.append({"field": field, "condition": condition, "value": val})
        filters_logic = str(rule_data.get("filters_logic", "AND")).strip().upper()
        if filters_logic not in {"AND", "OR"}:
            raise ValueError("Condition logic must be AND or OR.")
        action = str(rule_data.get("action") or "dont_deduct").strip().lower()
        if action not in {"dont_deduct", "working"}:
            raise ValueError("Choose a supported rule action.")
        if not name:
            raise ValueError("Rule name is required.")
        reason = str(rule_data.get("reason") or name).strip()[:160]
        enabled = rule_data.get("enabled", True) is not False

        new_rule = {
            "id": rule_id,
            "name": name,
            "filters": filters,
            "filters_logic": filters_logic,
            "field": filters[0]["field"],
            "condition": filters[0]["condition"],
            "value": filters[0]["value"],
            "action": action,
            "reason": reason,
            "enabled": enabled,
            "created_at": datetime.now().isoformat(),
        }

        existing_idx = next((i for i, r in enumerate(c_rules) if r.get("id") == rule_id), None)
        if existing_idx is not None:
            c_rules[existing_idx] = new_rule
        else:
            c_rules.append(new_rule)

        rules["custom_rules"] = c_rules
        manifest["rules"] = rules
        self._save_manifest(manifest)

        if manifest.get("sources", {}).get("unbill_file"):
            try:
                self.process_unbill_report()
            except Exception as exc:
                logger.warning(f"Auto-refreshing report after adding rule: {exc}")

        return new_rule

    def delete_custom_rule(self, rule_id: str) -> bool:
        """Remove a custom rule by its ID and re-evaluate reports."""
        manifest = self.get_manifest()
        rules = manifest.get("rules", {})
        c_rules = rules.get("custom_rules", [])
        if not isinstance(c_rules, list):
            return False

        orig_len = len(c_rules)
        c_rules = [r for r in c_rules if r.get("id") != rule_id]
        if len(c_rules) == orig_len:
            return False

        rules["custom_rules"] = c_rules
        manifest["rules"] = rules
        self._save_manifest(manifest)

        if manifest.get("sources", {}).get("unbill_file"):
            try:
                self.process_unbill_report()
            except Exception as exc:
                logger.warning(f"Auto-refreshing report after deleting rule: {exc}")

        return True

    def toggle_custom_rule(self, rule_id: str) -> Optional[bool]:
        """Toggle enabled status of a custom rule by ID."""
        manifest = self.get_manifest()
        rules = manifest.get("rules", {})
        c_rules = rules.get("custom_rules", [])
        if not isinstance(c_rules, list):
            return None

        target_rule = next((r for r in c_rules if r.get("id") == rule_id), None)
        if not target_rule:
            return None

        target_rule["enabled"] = not target_rule.get("enabled", True)
        new_state = target_rule["enabled"]
        rules["custom_rules"] = c_rules
        manifest["rules"] = rules
        self._save_manifest(manifest)

        if manifest.get("sources", {}).get("unbill_file"):
            try:
                self.process_unbill_report()
            except Exception as exc:
                logger.warning(f"Auto-refreshing report after toggling rule: {exc}")

        return new_state

    def set_rules(self, new_rules: Dict[str, Any]) -> Dict[str, Any]:
        """Update deduction and exclusion rules."""
        manifest = self.get_manifest()
        current_rules = manifest.get("rules", {})
        if not isinstance(current_rules, dict):
            current_rules = {}

        if "previous_deduction_mode" in new_rules:
            mode = str(new_rules["previous_deduction_mode"]).lower().strip()
            if mode in ("approved_only", "all", "disabled"):
                current_rules["previous_deduction_mode"] = mode
        if "previous_deduction_scope" in new_rules:
            scope = str(new_rules["previous_deduction_scope"]).lower().strip()
            if scope in ("irub_only", "all"):
                current_rules["previous_deduction_scope"] = scope
        if "exclude_expired_cards" in new_rules:
            current_rules["exclude_expired_cards"] = bool(new_rules["exclude_expired_cards"])
        if "exclude_no_cards" in new_rules:
            current_rules["exclude_no_cards"] = bool(new_rules["exclude_no_cards"])
        if "exclude_card_remarks" in new_rules:
            current_rules["exclude_card_remarks"] = bool(new_rules["exclude_card_remarks"])

        def clean_msisdn_list(raw_items: Any) -> List[str]:
            if isinstance(raw_items, str):
                raw_items = [x.strip() for x in raw_items.replace(",", "\n").splitlines() if x.strip()]
            cleaned: List[str] = []
            if isinstance(raw_items, (list, set, tuple)):
                for item in raw_items:
                    m = _extract_msisdn_from_remarks(item) or _format_msisdn(item)
                    if m and len(m) == 13 and m.startswith("880") and m not in cleaned:
                        cleaned.append(m)
            return cleaned

        if "manual_dont_deduct" in new_rules:
            current_rules["manual_dont_deduct"] = clean_msisdn_list(new_rules["manual_dont_deduct"])
        if "manual_force_working" in new_rules:
            current_rules["manual_force_working"] = clean_msisdn_list(new_rules["manual_force_working"])
        if "fixed_decline_msisdn" in new_rules:
            current_rules["fixed_decline_msisdn"] = clean_msisdn_list(new_rules["fixed_decline_msisdn"])
        if "phase2_rules" in new_rules:
            incoming = new_rules["phase2_rules"]
            if not isinstance(incoming, dict):
                raise ValueError("Phase 2 rules must be an object.")
            existing = self.get_rules().get("phase2_rules", {})
            def terms(key: str, fallback: List[str]) -> List[str]:
                value = incoming.get(key, existing.get(key, fallback))
                if not isinstance(value, list):
                    raise ValueError(f"{key} must be a list of match terms.")
                cleaned = [str(item).strip()[:80] for item in value if str(item).strip()]
                if len(cleaned) > 20:
                    raise ValueError("A maximum of 20 match terms is allowed per status.")
                return cleaned
            route_field = str(incoming.get("corporate_route_field", existing.get("corporate_route_field", "master_account"))).strip().lower()
            route_condition = str(incoming.get("corporate_route_condition", existing.get("corporate_route_condition", "exists"))).strip().lower()
            if route_field not in {"status", "remarks", "master_account", "company_name"}:
                raise ValueError("Choose a supported corporate routing field.")
            if route_condition not in {"contains", "equals", "exists", "not_contains"}:
                raise ValueError("Choose a supported corporate routing condition.")
            route_value = str(incoming.get("corporate_route_value", existing.get("corporate_route_value", ""))).strip()[:120]
            if route_condition in {"contains", "equals", "not_contains"} and not route_value:
                raise ValueError("A routing match value is required for this condition.")

            posting_field = str(incoming.get("posting_filter_field", existing.get("posting_filter_field", "remarks"))).strip().lower()
            posting_condition = str(incoming.get("posting_filter_condition", existing.get("posting_filter_condition", "contains"))).strip().lower()
            posting_value = str(incoming.get("posting_filter_value", existing.get("posting_filter_value", "IRUB"))).strip()[:120]
            if posting_field not in {"status", "remarks", "msisdn"}:
                raise ValueError("Choose a supported RIRSBILL match field.")
            if posting_condition not in {"contains", "equals", "exists", "not_contains"}:
                raise ValueError("Choose a supported RIRSBILL match condition.")
            posting_filter_enabled = incoming.get(
                "posting_filter_enabled", existing.get("posting_filter_enabled", False)
            ) is True
            if posting_filter_enabled and posting_condition in {"contains", "equals", "not_contains"} and not posting_value:
                raise ValueError("A RIRSBILL match value is required for this condition.")

            current_rules["phase2_rules"] = {
                "approved_status_terms": terms("approved_status_terms", ["APPROV", "SUCCESS"]),
                "declined_status_terms": terms("declined_status_terms", ["DECLIN", "FAIL", "REJECT"]),
                "post_approved": incoming.get("post_approved", existing.get("post_approved", True)) is True,
                "posting_filter_enabled": posting_filter_enabled,
                "posting_filter_field": posting_field,
                "posting_filter_condition": posting_condition,
                "posting_filter_value": posting_value,
                "corporate_route_field": route_field,
                "corporate_route_condition": route_condition,
                "corporate_route_value": route_value,
            }

        manifest["rules"] = current_rules
        self._save_manifest(manifest)
        return current_rules

    def auto_detect_slot(self, filename: str) -> Optional[str]:
        """Auto-detect target slot key based on uploaded filename."""
        name_lower = filename.lower()
        if "template" in name_lower or "templet" in name_lower:
            return "template"
        if "deduct" in name_lower or "easypay" in name_lower or "previous" in name_lower:
            return "previous_deduction"
        if "unbill" in name_lower:
            return "unbill_file"
        if "airtel" in name_lower or "local info" in name_lower or "local_info" in name_lower:
            return "airtel_roaming"
        if "auto" in name_lower and ("debit" in name_lower or "mandate" in name_lower):
            return "local_auto_debit"
        if "autodebit" in name_lower:
            return "local_auto_debit"
        if "roaming" in name_lower or "subscriber" in name_lower or "robi" in name_lower:
            return "roaming_subscribers"
        return None

    def select_best_sheet(self, sheet_names: List[str], slot_key: Optional[str] = None) -> str:
        """
        Select the most appropriate sheet from an Excel workbook.
        Prioritizes active roaming subscriber sheets over inactive / archive / cancelled sheets.
        """
        if not sheet_names:
            return ""
        if len(sheet_names) == 1:
            return sheet_names[0]

        def norm(name: str) -> str:
            return re.sub(r"[_\s\-]+", " ", str(name).lower()).strip()

        scores: List[Tuple[str, int]] = []
        for s in sheet_names:
            n = norm(s)
            # Heavy penalty for inactive / cancelled / missing sheets
            if any(neg in n for neg in ("inactive", "cancel", "doesn't exist", "doesnt exist", "unnamed")):
                scores.append((s, -100))
                continue

            score = 0
            if "roaming" in n and "active" in n:
                score += 1000
            elif "active" in n:
                score += 500
            elif "roaming" in n:
                score += 300
            elif "local" in n and ("bill" in n or "auto" in n or "info" in n):
                score += 200
            elif "easypay" in n or "deduct" in n:
                score += 400
            elif "sheet" in n:
                score += 10
            else:
                score += 50

            scores.append((s, score))

        scores.sort(key=lambda x: x[1], reverse=True)
        best = scores[0][0] if scores and scores[0][1] > 0 else sheet_names[0]
        return best

    def read_excel_all_sheets(
        self,
        file_path: Path,
        password: Optional[str] = None,
    ) -> Dict[str, pd.DataFrame]:
        """
        Read all sheets of an Excel workbook (supports encryption via msoffcrypto).
        Returns mapping of {sheet_name: DataFrame}.
        """
        file_path = Path(file_path)
        ext = file_path.suffix.lower()
        candidate_passwords: List[str] = []
        if password:
            candidate_passwords.append(str(password).strip())

        fname_lower = file_path.name.lower()
        if "robi" in fname_lower or "roaming" in fname_lower:
            robi_p = self.get_slot_password("roaming_subscribers")
            if robi_p and robi_p not in candidate_passwords:
                candidate_passwords.append(robi_p)
        elif "airtel" in fname_lower:
            airtel_p = self.get_slot_password("airtel_roaming")
            if airtel_p and airtel_p not in candidate_passwords:
                candidate_passwords.append(airtel_p)

        manifest = self.get_manifest()
        pwds_dict = manifest.get("excel_passwords", {})
        if isinstance(pwds_dict, dict):
            for p_val in pwds_dict.values():
                if p_val and str(p_val).strip() not in candidate_passwords:
                    candidate_passwords.append(str(p_val).strip())
        if manifest.get("excel_password") and manifest["excel_password"] not in candidate_passwords:
            candidate_passwords.append(str(manifest["excel_password"]).strip())

        magic = b""
        try:
            with open(file_path, "rb") as f_chk:
                magic = f_chk.read(8)
        except Exception:
            pass

        sheets_dict: Dict[str, pd.DataFrame] = {}

        if magic.startswith(b"\xd0\xcf\x11\xe0"):
            try:
                import msoffcrypto
                with open(file_path, "rb") as f_ole:
                    office = msoffcrypto.OfficeFile(f_ole)
                    if office.is_encrypted():
                        decrypted_stream: Optional[io.BytesIO] = None
                        for cand in candidate_passwords:
                            try:
                                d_stream = io.BytesIO()
                                office.load_key(password=cand)
                                office.decrypt(d_stream)
                                d_stream.seek(0)
                                decrypted_stream = d_stream
                                break
                            except Exception:
                                continue
                        if decrypted_stream:
                            for eng in ("openpyxl", "xlrd"):
                                try:
                                    decrypted_stream.seek(0)
                                    xls = pd.ExcelFile(decrypted_stream, engine=eng)
                                    for sname in xls.sheet_names:
                                        try:
                                            df_s = pd.read_excel(xls, sheet_name=sname)
                                            df_s = df_s.dropna(how="all").dropna(axis=1, how="all")
                                            if not df_s.empty:
                                                df_s.columns = [str(c).strip() for c in df_s.columns]
                                                sheets_dict[sname] = df_s
                                        except Exception:
                                            pass
                                    if sheets_dict:
                                        return sheets_dict
                                except Exception:
                                    pass
            except Exception:
                pass

            # Unencrypted .xls fallback
            try:
                xls = pd.ExcelFile(file_path, engine="xlrd")
                for sname in xls.sheet_names:
                    try:
                        df_s = pd.read_excel(xls, sheet_name=sname)
                        df_s = df_s.dropna(how="all").dropna(axis=1, how="all")
                        if not df_s.empty:
                            df_s.columns = [str(c).strip() for c in df_s.columns]
                            sheets_dict[sname] = df_s
                    except Exception:
                        pass
                if sheets_dict:
                    return sheets_dict
            except Exception:
                pass

        # Standard openpyxl
        for eng in ("openpyxl", "xlrd"):
            try:
                xls = pd.ExcelFile(file_path, engine=eng)
                for sname in xls.sheet_names:
                    try:
                        df_s = pd.read_excel(xls, sheet_name=sname)
                        df_s = df_s.dropna(how="all").dropna(axis=1, how="all")
                        if not df_s.empty:
                            df_s.columns = [str(c).strip() for c in df_s.columns]
                            sheets_dict[sname] = df_s
                    except Exception:
                        pass
                if sheets_dict:
                    return sheets_dict
            except Exception:
                pass

        # Fallback to single sheet
        single_df = self.read_dataframe(file_path, password=password)
        if not single_df.empty:
            sheets_dict["Sheet1"] = single_df
        return sheets_dict

    def read_dataframe(
        self,
        file_path: Path,
        password: Optional[str] = None,
        sheet_name: Optional[Any] = None,
    ) -> pd.DataFrame:
        """
        Ultra-resilient reader for Excel (.xlsx, .xls, .xlsm) and CSV/TXT files.
        Handles:
        - Password-protected encrypted Excel workbooks (using msoffcrypto-tool)
        - Older binary .xls files misnamed as .xlsx
        - HTML tables disguised as .xls
        - Varying encodings and telecom preamble header rows
        """
        file_path = Path(file_path)
        ext = file_path.suffix.lower()
        df: Optional[pd.DataFrame] = None
        last_error = None

        # Build candidate password list automatically
        candidate_passwords: List[str] = []
        if password:
            candidate_passwords.append(str(password).strip())

        fname_lower = file_path.name.lower()
        if "robi" in fname_lower or "roaming" in fname_lower:
            robi_p = self.get_slot_password("roaming_subscribers")
            if robi_p and robi_p not in candidate_passwords:
                candidate_passwords.append(robi_p)
        elif "airtel" in fname_lower:
            airtel_p = self.get_slot_password("airtel_roaming")
            if airtel_p and airtel_p not in candidate_passwords:
                candidate_passwords.append(airtel_p)

        manifest = self.get_manifest()
        pwds_dict = manifest.get("excel_passwords", {})
        if isinstance(pwds_dict, dict):
            for p_val in pwds_dict.values():
                if p_val and str(p_val).strip() not in candidate_passwords:
                    candidate_passwords.append(str(p_val).strip())
        if manifest.get("excel_password") and manifest["excel_password"] not in candidate_passwords:
            candidate_passwords.append(str(manifest["excel_password"]).strip())

        # Read first 8 bytes to identify format signature
        magic = b""
        try:
            with open(file_path, "rb") as f_chk:
                magic = f_chk.read(8)
        except Exception:
            pass

        # 1. OLE Compound Document Header (\xD0\xCF\x11\xE0)
        # Used by password-protected Office files AND legacy binary .xls (BIFF8)
        if magic.startswith(b"\xd0\xcf\x11\xe0"):
            try:
                import msoffcrypto
                with open(file_path, "rb") as f_ole:
                    office = msoffcrypto.OfficeFile(f_ole)
                    if office.is_encrypted():
                        if not candidate_passwords:
                            raise ValueError(
                                f"Excel file '{file_path.name}' is password-protected. "
                                "Please enter the password in the Robi or Airtel box and click Save."
                            )
                        decrypted_stream: Optional[io.BytesIO] = None
                        last_crypto_err = None
                        for cand in candidate_passwords:
                            try:
                                d_stream = io.BytesIO()
                                office.load_key(password=cand)
                                office.decrypt(d_stream)
                                d_stream.seek(0)
                                decrypted_stream = d_stream
                                break
                            except Exception as e_dec:
                                last_crypto_err = e_dec
                                continue

                        if decrypted_stream is None:
                            raise ValueError(
                                f"Incorrect password for '{file_path.name}'. "
                                f"Tried {len(candidate_passwords)} saved password(s). "
                                "Please verify the password in the Robi/Airtel box and click Save."
                            )

                        try:
                            xls = pd.ExcelFile(decrypted_stream, engine="openpyxl")
                            target_s = sheet_name or self.select_best_sheet(xls.sheet_names)
                            df = pd.read_excel(xls, sheet_name=target_s)
                        except Exception as e_opx:
                            decrypted_stream.seek(0)
                            try:
                                xls = pd.ExcelFile(decrypted_stream, engine="xlrd")
                                target_s = sheet_name or self.select_best_sheet(xls.sheet_names)
                                df = pd.read_excel(xls, sheet_name=target_s)
                            except Exception as e_xl:
                                raise ValueError(f"Decrypted successfully but failed to parse workbook: {e_opx} / {e_xl}")
            except ValueError:
                raise
            except ImportError as e_imp:
                raise ValueError(f"Python 'msoffcrypto-tool' or dependency missing ({e_imp}). Please verify installation.")
            except Exception as e_crypto:
                logger.debug(f"msoffcrypto check: {e_crypto}")

            # If not encrypted, it's a binary .xls file (even if named .xlsx)
            if df is None:
                try:
                    xls = pd.ExcelFile(file_path, engine="xlrd")
                    target_s = sheet_name or self.select_best_sheet(xls.sheet_names)
                    df = pd.read_excel(xls, sheet_name=target_s)
                except Exception as e_xlrd:
                    last_error = e_xlrd

        elif ext in (".xlsx", ".xlsm", ".xls") or magic.startswith(b"PK\x03\x04"):
            # Standard ZIP-based OpenXML (.xlsx)
            try:
                xls = pd.ExcelFile(file_path, engine="openpyxl")
                target_s = sheet_name or self.select_best_sheet(xls.sheet_names)
                df = pd.read_excel(xls, sheet_name=target_s)
            except Exception as e1:
                last_error = e1

            # Fallback to xlrd
            if df is None:
                try:
                    xls = pd.ExcelFile(file_path, engine="xlrd")
                    target_s = sheet_name or self.select_best_sheet(xls.sheet_names)
                    df = pd.read_excel(xls, sheet_name=target_s)
                except Exception as e2:
                    last_error = e2

        # 2. HTML table fallback (telecom exports disguised as .xls or .xlsx)
        if df is None and (
            ext in (".xlsx", ".xlsm", ".xls")
            or magic.startswith(b"<")
            or magic.startswith(b"\r")
            or magic.startswith(b"\n")
            or b"<html" in magic.lower()
        ):
            for flavor in ("lxml", "bs4", "html5lib"):
                try:
                    tables = pd.read_html(file_path, flavor=flavor)
                    if tables:
                        df = tables[0]
                        break
                except Exception as e3:
                    last_error = e3

        # 3. CSV fallback (ONLY if not binary OLE or ZIP)
        if (
            df is None
            and ext in (".csv", ".txt", ".tsv")
            and not magic.startswith(b"\xd0\xcf\x11\xe0")
            and not magic.startswith(b"PK\x03\x04")
        ):
            for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252", "utf-16"):
                try:
                    df = pd.read_csv(file_path, sep=None, engine="python", encoding=enc, low_memory=False)
                    break
                except Exception:
                    continue

            if df is None:
                for sep in (",", "\t", ";", "|"):
                    try:
                        df = pd.read_csv(file_path, sep=sep, encoding="latin-1", low_memory=False)
                        break
                    except Exception:
                        continue

        if df is None:
            if magic.startswith(b"\xd0\xcf\x11\xe0"):
                raise ValueError(
                    f"Could not open Excel file '{file_path.name}'. "
                    "If the file is password-protected, please enter the password in the top bar above and click Save."
                )
            raise ValueError(f"Could not parse file '{file_path.name}': {last_error}")

        df = df.dropna(how="all").dropna(axis=1, how="all")
        if df.empty:
            return df

        if len(df.columns) == 1 and "\t" in str(df.columns[0]):
            for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
                try:
                    df = pd.read_csv(file_path, sep="\t", encoding=enc, low_memory=False)
                    df = df.dropna(how="all").dropna(axis=1, how="all")
                    break
                except Exception:
                    continue

        # Auto-detect header if first row was a report title / preamble
        unnamed_count = sum(1 for c in df.columns if str(c).startswith("Unnamed:"))
        if unnamed_count >= len(df.columns) // 2:
            for row_idx in range(min(6, len(df))):
                row_vals = [str(v).strip() for v in df.iloc[row_idx].values]
                if any(
                    re.search(
                        r"(?:msisdn|phone|mobile|subscriber|service|number|acct|card|sl)",
                        v,
                        re.IGNORECASE,
                    )
                    for v in row_vals
                ):
                    df.columns = row_vals
                    df = df.iloc[row_idx + 1 :].reset_index(drop=True)
                    df = df.dropna(how="all")
                    break

        df.columns = [re.sub(r"^\ufeff", "", str(c)).strip() for c in df.columns]
        return df

    def upload_source(
        self,
        slot_key: str,
        file_obj: FileStorage,
        override_filename: Optional[str] = None,
        password: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save and inspect an incoming source file for a given slot."""
        if slot_key not in SLOT_DEFINITIONS:
            raise ValueError(f"Invalid slot key: {slot_key}")

        raw_filename = override_filename or file_obj.filename or f"{slot_key}.xlsx"
        clean_name = secure_filename(raw_filename) or f"{slot_key}.xlsx"
        ext = Path(raw_filename).suffix.lower()
        if ext not in (".xlsx", ".xls", ".xlsm", ".csv", ".txt"):
            raise ValueError(f"Format '{ext}' not supported. Please upload .xlsx, .xls, or .csv.")

        save_name = f"{slot_key}{ext}"
        target_dir = TEMPLATES_DIR if slot_key == "template" else SOURCES_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / save_name

        file_obj.save(str(target_path))
        file_size = target_path.stat().st_size

        target_pwd = password or self.get_slot_password(slot_key)
        df = self.read_dataframe(target_path, password=target_pwd)
        row_count = len(df)
        cols = list(df.columns)
        msisdn_col = _find_msisdn_col(cols, df)

        slot_meta = {
            "slot_key": slot_key,
            "original_filename": raw_filename,
            "stored_filename": save_name,
            "file_size": file_size,
            "row_count": row_count,
            "columns": cols,
            "msisdn_column": msisdn_col,
            "uploaded_at": datetime.now().isoformat(),
        }

        manifest = self.get_manifest()
        if slot_key == "template":
            manifest["template"] = slot_meta
            self._save_manifest(manifest)
        elif slot_key == "previous_deduction":
            # If Excel file has multiple sheets, prefer sheet named 'EASYPAY' or 'DEDUCTION'
            if ext in (".xlsx", ".xls", ".xlsm"):
                try:
                    wb = openpyxl.load_workbook(str(target_path), read_only=True)
                    snames = wb.sheetnames
                    easypay_sheet = next((s for s in snames if "easypay" in s.lower() or "deduct" in s.lower()), None)
                    if easypay_sheet:
                        df = pd.read_excel(str(target_path), sheet_name=easypay_sheet)
                except Exception:
                    pass

            records = self.parse_previous_deductions_records(df)
            deduct_csv = SOURCES_DIR / "previous_deduction.csv"
            df_save = pd.DataFrame(records) if records else pd.DataFrame(columns=["MSISDN", "Status", "Remarks", "Amount"])
            df_save.to_csv(deduct_csv, index=False)

            app_cnt = sum(1 for r in records if r.get("Status") == "Approved")
            dec_cnt = sum(1 for r in records if r.get("Status") == "Declined")

            slot_meta["stored_filename"] = "previous_deduction.csv"
            slot_meta["row_count"] = len(records)
            slot_meta["columns"] = list(df_save.columns)
            manifest["sources"][slot_key] = slot_meta
            manifest["previous_deductions_meta"] = {
                "loaded_count": len(records),
                "approved_count": app_cnt,
                "declined_count": dec_cnt,
                "source_type": "file",
                "original_filename": raw_filename,
                "updated_at": datetime.now().isoformat(),
            }
            self._save_manifest(manifest)
        elif slot_key == "unbill_file":
            # Immediately compute 4 KPI metrics on Daily Unbill upload
            kpi_metrics = compute_unbill_kpi_metrics(df)
            manifest["kpi_metrics"] = kpi_metrics
            slot_meta["kpi_metrics"] = kpi_metrics
            manifest["sources"][slot_key] = slot_meta
            
            # Export clean Daily Unbill Excel file
            try:
                REPORTS_DIR.mkdir(parents=True, exist_ok=True)
                clean_unbill_path = REPORTS_DIR / "Daily_Unbill_File.xlsx"
                self.export_clean_unbill_file(df, clean_unbill_path)
                slot_meta["daily_unbill_saved"] = True
            except Exception as e_exp:
                logger.warning(f"Could not save Daily_Unbill_File.xlsx: {e_exp}")

            self._save_manifest(manifest)
        else:
            manifest["sources"][slot_key] = slot_meta
            self._save_manifest(manifest)
            # Auto merge Robi + Airtel if either or both are uploaded
            if slot_key in ("roaming_subscribers", "airtel_roaming"):
                try:
                    db_res = self.merge_database()
                    slot_meta["database_updated"] = True
                    slot_meta["database_records"] = db_res.get("total_records", 0)
                except Exception as exc:
                    logger.warning(f"Auto-merge database after {slot_key} upload: {exc}")
                    slot_meta["database_updated"] = False
                    slot_meta["database_error"] = str(exc)

        return slot_meta

    def export_clean_unbill_file(self, df: pd.DataFrame, target_path: Path) -> Path:
        """Export standardized Daily Unbill file to Excel with clean styling."""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Daily_Unbill"

        cols = list(df.columns)
        ws.append(cols)

        header_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
        header_font = Font(name="Calibri", size=9, bold=True, color="000000")
        data_font = Font(name="Calibri", size=9)
        thin_border = Border(
            left=Side(style="thin", color="CCCCCC"),
            right=Side(style="thin", color="CCCCCC"),
            top=Side(style="thin", color="CCCCCC"),
            bottom=Side(style="thin", color="CCCCCC"),
        )
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        for row_vals in df.fillna("").values.tolist():
            ws.append([_clean_str(v) for v in row_vals])

        for row in ws.iter_rows(min_row=2, max_row=len(df) + 1):
            for cell in row:
                cell.border = thin_border
                cell.font = data_font
                cell.alignment = Alignment(vertical="center")

        wb.save(str(target_path))
        return target_path

    def parse_previous_deductions_records(self, df: pd.DataFrame) -> List[Dict[str, Any]]:
        """
        Extract structured records from previous deductions dataframe.
        Captures MSISDN, Status (Approved vs Declined), Amount, and Remarks.
        """
        records: List[Dict[str, Any]] = []
        if df.empty:
            return records

        cols = list(df.columns)
        status_col = _find_col_by_aliases(cols, [
            "txn stat", "txn_stat", "txnstatus", "txn_status",
            "transaction stat", "transaction status", "transaction_status",
            "status", "result", "state", "remark_status"
        ])
        remarks_col = _find_col_by_aliases(cols, ["remarks", "remark", "narration", "description", "details"])
        msisdn_col = _find_col_by_aliases(cols, ["msisdn", "mobile", "phone", "number", "account"])
        amount_col = _find_col_by_aliases(cols, ["txn amount", "amount", "dedusd", "usd", "bdt", "charge"])

        seen_msisdns = set()
        for _, row in df.iterrows():
            status = "Approved"
            if status_col:
                st = _clean_str(row.get(status_col)).lower()
                is_approved = any(ok in st for ok in ("approv", "success", "paid", "done", "complete"))
                is_declined = any(bad in st for bad in ("declin", "fail", "reject", "error", "cancel", "hold", "block"))
                if is_declined:
                    status = "Declined"
                elif is_approved:
                    status = "Approved"
                elif st:
                    status = st.capitalize()

            found_msisdn = None
            remarks_val = ""
            if remarks_col:
                remarks_val = _clean_str(row.get(remarks_col))
                found_msisdn = _extract_msisdn_from_remarks(remarks_val)

            if not found_msisdn and msisdn_col:
                m_raw = _clean_str(row.get(msisdn_col))
                found_msisdn = _extract_msisdn_from_remarks(m_raw) or _format_msisdn(m_raw)

            if not found_msisdn:
                for val in row.values:
                    candidate = _extract_msisdn_from_remarks(val)
                    if candidate:
                        found_msisdn = candidate
                        break

            amt_val = _clean_str(row.get(amount_col)) if amount_col else ""

            if found_msisdn and len(found_msisdn) == 13 and found_msisdn.startswith("880"):
                if found_msisdn not in seen_msisdns:
                    seen_msisdns.add(found_msisdn)
                    records.append({
                        "MSISDN": found_msisdn,
                        "Status": status,
                        "Remarks": remarks_val,
                        "Amount": amt_val,
                    })

        return records

    def save_pasted_deductions(self, text: str) -> Dict[str, Any]:
        """
        Parse raw pasted text into previous deductions with Approved vs Declined tracking.
        """
        if not text or not text.strip():
            raise ValueError("No text provided to save.")

        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        if not lines:
            raise ValueError("Pasted text is empty.")

        rows = []
        for line in lines:
            if "\t" in line:
                rows.append([c.strip() for c in line.split("\t")])
            elif "," in line:
                rows.append([c.strip() for c in line.split(",")])
            else:
                rows.append([line])

        df = pd.DataFrame(rows)
        first_row = [str(x).lower() for x in df.iloc[0].values]
        if any("msisdn" in x or "remark" in x or "phone" in x or "status" in x or "txn" in x for x in first_row):
            df.columns = [str(c).strip() for c in df.iloc[0].values]
            df = df.iloc[1:].reset_index(drop=True)

        records = self.parse_previous_deductions_records(df)
        if not records:
            raise ValueError("No valid MSISDNs found in pasted text.")

        SOURCES_DIR.mkdir(parents=True, exist_ok=True)
        deduct_file = SOURCES_DIR / "previous_deduction.csv"
        df_save = pd.DataFrame(records)
        df_save.to_csv(deduct_file, index=False)

        app_cnt = sum(1 for r in records if r["Status"] == "Approved")
        dec_cnt = sum(1 for r in records if r["Status"] == "Declined")

        manifest = self.get_manifest()
        manifest["sources"]["previous_deduction"] = {
            "slot_key": "previous_deduction",
            "original_filename": "Pasted_Easypay_Records.txt",
            "stored_filename": "previous_deduction.csv",
            "file_size": deduct_file.stat().st_size,
            "row_count": len(records),
            "columns": list(df_save.columns),
            "msisdn_column": "MSISDN",
            "uploaded_at": datetime.now().isoformat(),
        }
        manifest["previous_deductions_meta"] = {
            "loaded_count": len(records),
            "approved_count": app_cnt,
            "declined_count": dec_cnt,
            "source_type": "pasted_text",
            "original_filename": "Pasted Records",
            "updated_at": datetime.now().isoformat(),
        }
        self._save_manifest(manifest)
        return {
            "count": len(records),
            "approved": app_cnt,
            "declined": dec_cnt,
        }

    def parse_previous_deductions_from_df(self, df: pd.DataFrame) -> Set[str]:
        """Extract approved clean 13-digit MSISDNs from deduction dataframe."""
        records = self.parse_previous_deductions_records(df)
        return set(r["MSISDN"] for r in records if r["Status"] == "Approved")

    def get_loaded_previous_deductions(self) -> Set[str]:
        """
        Load set of previously deducted MSISDNs that should be EXCLUDED based on active rule mode:
        - 'approved_only' (Default): Only excludes Approved transactions. Declined are NOT in this set (eligible for retry).
        - 'all': Excludes every MSISDN in the list regardless of status.
        - 'disabled': Returns empty set (no exclusions from previous deductions).
        
        Also respects 'previous_deduction_scope':
        - 'irub_only' (Default): Only matches Unbill deductions (Remarks containing 'IRUB' or plain MSISDN).
          Explicitly ignores regular postpaid bill payments ('IRBILL'), credit bills ('ROBIIRCB', 'CIRCLEIRCB'),
          and prepaid charges ('PREPAID').
        - 'all': Matches any transaction type.
        """
        manifest = self.get_manifest()
        rules = manifest.get("rules", {})
        rule_mode = str(rules.get("previous_deduction_mode", "approved_only")).lower().strip()
        if rule_mode == "disabled":
            return set()

        prev_meta = manifest.get("sources", {}).get("previous_deduction")
        if not prev_meta or not prev_meta.get("stored_filename"):
            return set()

        fpath = SOURCES_DIR / prev_meta["stored_filename"]
        if not fpath.is_file():
            return set()

        deduction_scope = str(rules.get("previous_deduction_scope", "irub_only")).lower().strip()

        try:
            df = self.read_dataframe(fpath)
            records = self.parse_previous_deductions_records(df)

            non_unbill_tags = ("IRBILL", "ROBIIRCB", "CIRCLEIRCB", "PREPAID")
            filtered_records = []
            for r in records:
                rem_up = str(r.get("Remarks", "")).upper()
                if deduction_scope == "irub_only" and any(tag in rem_up for tag in non_unbill_tags):
                    continue
                filtered_records.append(r)

            if rule_mode == "all":
                return set(r["MSISDN"] for r in filtered_records)
            # Default: approved_only
            return set(r["MSISDN"] for r in filtered_records if r["Status"] == "Approved")
        except Exception as exc:
            logger.warning(f"Error reading previous deductions file: {exc}")
            return set()

    def get_previous_deductions_list(self) -> List[Dict[str, Any]]:
        """Return list of all previous deduction records with their Status."""
        manifest = self.get_manifest()
        prev_meta = manifest.get("sources", {}).get("previous_deduction")
        if not prev_meta or not prev_meta.get("stored_filename"):
            return []
        fpath = SOURCES_DIR / prev_meta["stored_filename"]
        if not fpath.is_file():
            return []
        try:
            df = self.read_dataframe(fpath)
            return self.parse_previous_deductions_records(df)
        except Exception:
            return []

    def update_previous_deduction_item(self, msisdn: str, new_status: str) -> bool:
        """Update status for a specific MSISDN in previous deductions (Approved <-> Declined)."""
        clean_m = _extract_msisdn_from_remarks(msisdn) or _format_msisdn(msisdn)
        items = self.get_previous_deductions_list()
        updated = False
        for item in items:
            if item["MSISDN"] == clean_m:
                item["Status"] = "Approved" if str(new_status).lower().startswith("app") else "Declined"
                updated = True
                break
        if updated:
            self._save_deduction_items(items)
        return updated

    def delete_previous_deduction_item(self, msisdn: str) -> bool:
        """Remove a specific MSISDN from previous deductions."""
        clean_m = _extract_msisdn_from_remarks(msisdn) or _format_msisdn(msisdn)
        items = self.get_previous_deductions_list()
        new_items = [it for it in items if it["MSISDN"] != clean_m]
        if len(new_items) != len(items):
            self._save_deduction_items(new_items)
            return True
        return False

    def add_manual_previous_deduction(self, msisdn: str, status: str = "Approved") -> bool:
        """Add a manual MSISDN to previous deductions."""
        clean_m = _extract_msisdn_from_remarks(msisdn) or _format_msisdn(msisdn)
        if not clean_m or len(clean_m) != 13:
            return False
        items = self.get_previous_deductions_list()
        # Remove existing if any
        items = [it for it in items if it["MSISDN"] != clean_m]
        items.append({
            "MSISDN": clean_m,
            "Status": "Approved" if str(status).lower().startswith("app") else "Declined",
            "Remarks": "Manual Entry",
            "Amount": "",
        })
        self._save_deduction_items(items)
        return True

    def _save_deduction_items(self, items: List[Dict[str, Any]]) -> None:
        SOURCES_DIR.mkdir(parents=True, exist_ok=True)
        deduct_file = SOURCES_DIR / "previous_deduction.csv"
        df_save = pd.DataFrame(items) if items else pd.DataFrame(columns=["MSISDN", "Status", "Remarks", "Amount"])
        df_save.to_csv(deduct_file, index=False)

        app_cnt = sum(1 for r in items if r["Status"] == "Approved")
        dec_cnt = sum(1 for r in items if r["Status"] == "Declined")

        manifest = self.get_manifest()
        manifest["previous_deductions_meta"] = {
            "loaded_count": len(items),
            "approved_count": app_cnt,
            "declined_count": dec_cnt,
            "source_type": manifest.get("previous_deductions_meta", {}).get("source_type") or "manual",
            "original_filename": manifest.get("previous_deductions_meta", {}).get("original_filename") or "Deduction Records",
            "updated_at": datetime.now().isoformat(),
        }
        self._save_manifest(manifest)

    def delete_source(self, slot_key: str) -> None:
        """Remove a source file or template and update manifest."""
        manifest = self.get_manifest()
        target_dir = TEMPLATES_DIR if slot_key == "template" else SOURCES_DIR

        if slot_key == "template":
            meta = manifest.get("template")
            manifest["template"] = None
        else:
            meta = manifest.get("sources", {}).get(slot_key)
            if slot_key in manifest.get("sources", {}):
                manifest["sources"][slot_key] = None
            if slot_key == "previous_deduction":
                manifest["previous_deductions_meta"] = {
                    "loaded_count": 0,
                    "approved_count": 0,
                    "declined_count": 0,
                    "source_type": None,
                    "original_filename": None,
                    "updated_at": None,
                }
            elif slot_key == "unbill_file":
                manifest["kpi_metrics"] = {
                    "total_msisdn": 0,
                    "total_current_balance": 0.0,
                    "total_unbilled_amount": 0.0,
                    "total_credit_exposure": 0.0,
                }
                manifest["reports"] = None

        if meta and meta.get("stored_filename"):
            fpath = target_dir / meta["stored_filename"]
            if fpath.exists():
                try:
                    fpath.unlink()
                except Exception as exc:
                    logger.warning(f"Could not delete file {fpath}: {exc}")

        # Also clean up unbill reports if unbill_file was deleted
        if slot_key == "unbill_file":
            for r_file in (
                "Working_File.xlsx",
                "Dont_Deduct_File.xlsx",
                "Card_Expiry_File.xlsx",
                "Daily_Unbill_File.xlsx",
                "Easy_Pay_Deduction.txt",
                "Easy_Pay_Deduction.csv",
                "Unbill_Consolidated_Report.xlsx",
            ):
                p = REPORTS_DIR / r_file
                if p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        pass

        self._save_manifest(manifest)

        # If Robi or Airtel was deleted, re-evaluate or update database
        if slot_key in ("roaming_subscribers", "airtel_roaming"):
            robi_has = bool(manifest.get("sources", {}).get("roaming_subscribers"))
            airtel_has = bool(manifest.get("sources", {}).get("airtel_roaming"))
            if robi_has or airtel_has:
                try:
                    self.merge_database()
                except Exception as e_m:
                    logger.warning(f"Re-merging database after delete: {e_m}")
            else:
                manifest["database"] = None
                self._save_manifest(manifest)
                for db_file in ("Database.xlsx", "Database.csv"):
                    p = DATABASE_DIR / db_file
                    if p.exists():
                        try:
                            p.unlink()
                        except Exception:
                            pass

    def merge_database(self) -> Dict[str, Any]:
        """
        Merge Roaming Subscribers (Robi) and Airtel IR Local Info into unified Database.xlsx.

        Strictly outputs the 8 columns requested by the user:
        1. MSISDN
        2. Master Account
        3. Company Name
        4. Account Number
        5. C. Holder Name
        6. Card No
        7. Expiry
        8. BANK
        """
        manifest = self.get_manifest()
        sources = manifest.get("sources", {})
        robi_meta = sources.get("roaming_subscribers")
        airtel_meta = sources.get("airtel_roaming")
        autodebit_meta = sources.get("local_auto_debit")

        if not robi_meta and not airtel_meta and not autodebit_meta:
            raise ValueError("Please upload at least one database source file (Robi, Airtel, or Local Auto Debit).")

        records: List[Dict[str, Any]] = []
        robi_count = 0
        airtel_count = 0
        autodebit_count = 0

        # Field alias maps
        field_aliases = {
            "Master Account": [
                "master account",
                "masteraccount",
                "master_account",
                "master acct",
                "master_acct",
                "master acc",
                "master_acc",
            ],
            "Company Name": [
                "company name",
                "companyname",
                "company_name",
                "company",
                "corp name",
                "corporate name",
                "corporate_name",
            ],
            "Account Number": [
                "account number",
                "account no",
                "account_no",
                "account",
                "acct_code",
                "acct no",
                "account_number",
            ],
            "C. Holder Name": [
                "c. holder name",
                "c holder name",
                "c.holder name",
                "card holder name",
                "cardholder name",
                "holder name",
                "c_holder_name",
                "card_holder_name",
                "customer name",
                "subscriber name",
            ],
            "Card No": [
                "card no",
                "card number",
                "card",
                "card_no",
                "card_number",
                "credit card no",
                "credit card",
                "credit_card_no",
            ],
            "Expiry": [
                "expiry",
                "exp",
                "exp date",
                "expiry date",
                "expiry_date",
                "exp_date",
                "expdate",
            ],
            "BANK": [
                "bank",
                "bank name",
                "bank_name",
                "issuing bank",
                "bankcode",
            ],
            "Card/Deduction Status": [
                "card/deduction status",
                "card status",
                "deduction status",
                "auto debit status",
                "autodebit status",
                "card_status",
                "card deduction status",
                "card/deduction_status",
            ],
        }

        def process_source_df(df_source: pd.DataFrame, brand: str) -> pd.DataFrame:
            if df_source.empty:
                return pd.DataFrame()
            cols = list(df_source.columns)
            msisdn_col = _find_msisdn_col(cols, df_source)
            if not msisdn_col or msisdn_col not in df_source.columns:
                return pd.DataFrame()

            raw_series = df_source[msisdn_col].fillna("").astype(str).str.strip()
            formatted = [_format_msisdn(x) for x in raw_series]

            data = {
                "MSISDN": formatted,
                "Brand": brand,
            }
            for target_col, aliases in field_aliases.items():
                matched = _find_col_by_aliases(cols, aliases)
                if matched and matched in df_source.columns:
                    data[target_col] = df_source[matched].fillna("").astype(str).str.strip().tolist()
                else:
                    data[target_col] = [""] * len(formatted)

            res_df = pd.DataFrame(data)
            return res_df[res_df["MSISDN"].notna() & (res_df["MSISDN"] != "")]

        def get_expiry_score(exp_val: Any) -> int:
            if not exp_val or pd.isna(exp_val):
                return 0
            s = _clean_str(exp_val)
            digits = re.sub(r"\D", "", s)
            if len(digits) == 4:
                m, y = int(digits[:2]), 2000 + int(digits[2:])
                if 1 <= m <= 12:
                    return y * 12 + m
                y2, m2 = 2000 + int(digits[:2]), int(digits[2:])
                if 1 <= m2 <= 12:
                    return y2 * 12 + m2
            return 0

        dfs: List[pd.DataFrame] = []

        # Process Robi
        if robi_meta and robi_meta.get("stored_filename"):
            p = SOURCES_DIR / robi_meta["stored_filename"]
            if p.is_file():
                robi_pwd = self.get_slot_password("roaming_subscribers")
                try:
                    sheets = self.read_excel_all_sheets(p, password=robi_pwd)
                    for sname, df_s in sheets.items():
                        sub = process_source_df(df_s, "Robi")
                        if not sub.empty:
                            s_low = str(sname).lower()
                            if "roaming" in s_low and "active" in s_low:
                                prio = 1000
                            elif "active" in s_low and "inactive" not in s_low:
                                prio = 500
                            elif "cancel" in s_low or "inactive" in s_low:
                                prio = 10
                            else:
                                prio = 50
                            sub["_sheet_prio"] = prio
                            sub["_sheet_name"] = sname
                            dfs.append(sub)
                    robi_count = sum(len(d) for d in dfs if d.get("Brand", pd.Series()).iloc[0] == "Robi" and d.get("_sheet_prio", pd.Series()).iloc[0] >= 500) if dfs else 0
                except Exception as exc:
                    logger.warning(f"Error reading Robi file: {exc}")
                    raise ValueError(f"Could not read Robi file '{robi_meta.get('original_filename', p.name)}': {exc}")

        # Process Airtel
        if airtel_meta and airtel_meta.get("stored_filename"):
            p = SOURCES_DIR / airtel_meta["stored_filename"]
            if p.is_file():
                airtel_pwd = self.get_slot_password("airtel_roaming")
                try:
                    sheets = self.read_excel_all_sheets(p, password=airtel_pwd)
                    airtel_dfs: List[pd.DataFrame] = []
                    for sname, df_s in sheets.items():
                        sub = process_source_df(df_s, "Airtel")
                        if not sub.empty:
                            s_low = str(sname).lower()
                            if "roaming" in s_low and "active" in s_low:
                                prio = 1000
                            elif "active" in s_low and "inactive" not in s_low:
                                prio = 500
                            elif "local" in s_low:
                                prio = 200
                            elif "cancel" in s_low or "inactive" in s_low:
                                prio = 10
                            else:
                                prio = 50
                            sub["_sheet_prio"] = prio
                            sub["_sheet_name"] = sname
                            airtel_dfs.append(sub)
                            dfs.append(sub)
                    airtel_count = sum(len(d) for d in airtel_dfs if d.get("_sheet_prio", pd.Series()).iloc[0] >= 500) if airtel_dfs else 0
                except Exception as exc:
                    logger.warning(f"Error reading Airtel file: {exc}")
                    raise ValueError(f"Could not read Airtel file '{airtel_meta.get('original_filename', p.name)}': {exc}")

        # Process Local Auto Debit
        if autodebit_meta and autodebit_meta.get("stored_filename"):
            p = SOURCES_DIR / autodebit_meta["stored_filename"]
            if p.is_file():
                try:
                    sheets = self.read_excel_all_sheets(p)
                    ad_dfs: List[pd.DataFrame] = []
                    for sname, df_s in sheets.items():
                        sub = process_source_df(df_s, "Local Auto Debit")
                        if not sub.empty:
                            sub["_sheet_prio"] = 150
                            sub["_sheet_name"] = sname
                            ad_dfs.append(sub)
                            dfs.append(sub)
                    autodebit_count = sum(len(d) for d in ad_dfs) if ad_dfs else 0
                except Exception as exc:
                    logger.warning(f"Error reading Local Auto Debit file: {exc}")
                    raise ValueError(f"Could not read Local Auto Debit file '{autodebit_meta.get('original_filename', p.name)}': {exc}")

        if not dfs:
            raise ValueError("No valid MSISDN subscriber records found in uploaded source files.")

        merged_df = pd.concat(dfs, ignore_index=True)

        # Smart deduplication: Rank records so that active non-expired cards take top precedence!
        merged_df["_has_card"] = merged_df["Card No"].apply(lambda c: 1 if len(re.sub(r"\D", "", _clean_str(c))) >= 12 else 0)
        merged_df["_is_expired"] = merged_df["Expiry"].apply(lambda e: 0 if not is_card_expired(e)[0] else 1)
        merged_df["_exp_score"] = merged_df["Expiry"].apply(get_expiry_score)

        merged_df = merged_df.sort_values(
            by=["_sheet_prio", "_is_expired", "_has_card", "_exp_score"],
            ascending=[False, True, False, False]
        )

        merged_df = merged_df.drop_duplicates(subset=["MSISDN"], keep="first")
        merged_df = merged_df.sort_values(by="MSISDN", ascending=True)

        for col_to_drop in ("_sheet_prio", "_sheet_name", "_has_card", "_is_expired", "_exp_score"):
            if col_to_drop in merged_df.columns:
                merged_df = merged_df.drop(columns=[col_to_drop])

        # Ensure canonical 8 columns + Brand
        final_cols = DATABASE_COLUMNS + ["Brand"]
        for c in final_cols:
            if c not in merged_df.columns:
                merged_df[c] = ""
        merged_df = merged_df[final_cols]

        db_xlsx = DATABASE_DIR / "Database.xlsx"
        db_csv = DATABASE_DIR / "Database.csv"

        # Styled Excel output
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Database"
        ws.append(final_cols)

        header_fill = PatternFill(start_color="FFF082", end_color="FFF082", fill_type="solid")
        header_font = Font(name="Calibri", size=9, bold=True, color="000000")
        data_font = Font(name="Calibri", size=9)
        thin_border = Border(
            left=Side(style="thin", color="CCCCCC"),
            right=Side(style="thin", color="CCCCCC"),
            top=Side(style="thin", color="CCCCCC"),
            bottom=Side(style="thin", color="CCCCCC"),
        )

        for col_num, cell in enumerate(ws[1], 1):
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        for row_vals in merged_df.values.tolist():
            ws.append([_clean_str(v) for v in row_vals])

        for row in ws.iter_rows(min_row=2, max_row=len(merged_df) + 1):
            for cell in row:
                cell.font = data_font

        wb.save(str(db_xlsx))
        merged_df.to_csv(str(db_csv), index=False, encoding="utf-8")

        total_records = len(merged_df)
        db_meta = {
            "filename": "Database.xlsx",
            "csv_filename": "Database.csv",
            "total_records": total_records,
            "robi_count": robi_count,
            "airtel_count": airtel_count,
            "autodebit_count": autodebit_count,
            "columns": final_cols,
            "file_size": db_xlsx.stat().st_size,
            "generated_at": datetime.now().isoformat(),
        }

        manifest["database"] = db_meta
        self._save_manifest(manifest)

        # If daily unbill file is already uploaded, re-process report automatically
        if manifest.get("sources", {}).get("unbill_file"):
            try:
                self.process_unbill_report()
            except Exception as e_rep:
                logger.warning(f"Auto-refreshing unbill report after database merge: {e_rep}")

        return db_meta

    def get_database_df(self) -> Optional[pd.DataFrame]:
        """Load merged database as DataFrame (cached by file path, mtime, and size)."""
        global _db_df_cache, _db_df_cache_sig
        db_csv = DATABASE_DIR / "Database.csv"
        if db_csv.is_file():
            sig = _db_file_sig(db_csv)
            if sig is not None and _db_df_cache is not None and _db_df_cache_sig == sig:
                return _db_df_cache
            try:
                df = pd.read_csv(db_csv, low_memory=False, dtype=str).fillna("")
                _db_df_cache = df
                _db_df_cache_sig = sig
                return df
            except Exception:
                pass
        db_xlsx = DATABASE_DIR / "Database.xlsx"
        if db_xlsx.is_file():
            sig = _db_file_sig(db_xlsx)
            if sig is not None and _db_df_cache is not None and _db_df_cache_sig == sig:
                return _db_df_cache
            try:
                df = pd.read_excel(db_xlsx, dtype=str).fillna("")
                _db_df_cache = df
                _db_df_cache_sig = sig
                return df
            except Exception:
                pass
        return None

    def get_database_dict(self) -> Dict[str, Dict[str, str]]:
        """Index database records by MSISDN for instant O(1) VLOOKUP."""
        df = self.get_database_df()
        if df is None or df.empty:
            return {}
        result: Dict[str, Dict[str, str]] = {}
        for _, row in df.iterrows():
            m = _format_msisdn(row.get("MSISDN"))
            if m:
                result[m] = {
                    "Master Account": _clean_str(row.get("Master Account")),
                    "Company Name": _clean_str(row.get("Company Name")),
                    "Account Number": _clean_str(row.get("Account Number")),
                    "C. Holder Name": _clean_str(row.get("C. Holder Name")),
                    "Card No": _clean_str(row.get("Card No")),
                    "Expiry": _clean_str(row.get("Expiry")),
                    "BANK": _clean_str(row.get("BANK")),
                    "Brand": _clean_str(row.get("Brand")),
                }
        return result

    def process_unbill_report(self, dollar_rate: Optional[float] = None) -> Dict[str, Any]:
        """
        Execute full business logic pipeline:
        1. Parse Daily Unbill File (SL, MSISDN, ACCT_CODE, ..., PERCENTAGE).
        2. Calculate 4 KPI metrics:
           - Total MSISDN count
           - Sum of ACCT_CUR_BALANCE
           - Sum of UNBILLED_AMOUNT
           - Sum of CREDIT_EXPOSURE
        3. Drop 'SL'. Formats 1st MSISDN with 880, retains 2nd MSISDN.
        4. VLOOKUP against Database for MasterAccount, Company Name, Card Holder Name, Card, Exp, Exp2, Bank, $$$.
           - Exp2 = =RIGHT(X2,2)&LEFT(X2,2)
           - $$$ = =ROUND(R2/<rate>, 2)
        5. Filter rows into:
           - Working File (Eligible for deduction)
           - Don't Deduct File (Excluded: No Card Number, Card Expired, Already Deducted in Previous Easypay)
        6. Export styled Excel files.
        """
        manifest = self.get_manifest()
        unbill_meta = manifest.get("sources", {}).get("unbill_file")
        if not unbill_meta or not unbill_meta.get("stored_filename"):
            raise ValueError("Daily Unbill File not uploaded. Please upload the unbill report first.")

        unbill_path = SOURCES_DIR / unbill_meta["stored_filename"]
        if not unbill_path.is_file():
            raise ValueError("Daily Unbill File is missing from storage.")

        rate = float(dollar_rate or manifest.get("dollar_rate") or 122.50)
        self.set_dollar_rate(rate)

        df_unbill = self.read_dataframe(unbill_path)
        if df_unbill.empty:
            raise ValueError("The uploaded Daily Unbill File contains no data rows.")

        cols = list(df_unbill.columns)

        # Drop 'SL' column if present
        sl_col = _find_col_by_aliases(cols, ["sl", "serial", "s/n", "s.no"])
        if sl_col and sl_col in df_unbill.columns:
            df_unbill = df_unbill.drop(columns=[sl_col])
            cols = list(df_unbill.columns)

        msisdn_col = _find_msisdn_col(cols, df_unbill)
        if not msisdn_col:
            raise ValueError("Could not detect MSISDN column in Daily Unbill File.")

        # Identify numeric KPI columns
        cur_bal_col = _find_col_by_aliases(cols, ["acct_cur_balance", "current_balance", "balance", "cur_balance"])
        unbilled_col = _find_col_by_aliases(cols, ["unbilled_amount", "unbilled", "unbill_amount"])
        exposure_col = _find_col_by_aliases(cols, ["credit_exposure", "exposure", "total_exposure"])

        def to_num(val: Any) -> float:
            try:
                s = re.sub(r"[^\d\.\-]", "", str(val))
                return float(s) if s else 0.0
            except Exception:
                return 0.0

        total_msisdn = len(df_unbill)
        total_cur_balance = float(df_unbill[cur_bal_col].apply(to_num).sum()) if cur_bal_col else 0.0
        total_unbilled = float(df_unbill[unbilled_col].apply(to_num).sum()) if unbilled_col else 0.0
        total_exposure = float(df_unbill[exposure_col].apply(to_num).sum()) if exposure_col else 0.0

        kpi_metrics = {
            "total_msisdn": total_msisdn,
            "total_current_balance": round(total_cur_balance, 2),
            "total_unbilled_amount": round(total_unbilled, 2),
            "total_credit_exposure": round(total_exposure, 2),
        }

        # Load Database lookup dictionary
        db_lookup = self.get_database_dict()

        # Load Rules and Overrides
        rules = manifest.get("rules", {})
        manual_dont_deduct = set(rules.get("manual_dont_deduct", []))
        manual_force_working = set(rules.get("manual_force_working", []))
        exclude_no_cards = rules.get("exclude_no_cards", True)
        exclude_expired_cards = rules.get("exclude_expired_cards", True)
        exclude_card_remarks = rules.get("exclude_card_remarks", True)
        custom_rules = rules.get("custom_rules", [])
        if not isinstance(custom_rules, list):
            custom_rules = []

        # Load Previous Deductions based on rule mode (approved_only / all / disabled)
        previous_deductions = self.get_loaded_previous_deductions()

        # Build Consolidated rows
        working_rows: List[List[Any]] = []
        dont_deduct_rows: List[List[Any]] = []
        card_expiry_rows: List[List[Any]] = []
        master_rows: List[List[Any]] = []

        no_card_count = 0
        expired_count = 0
        already_deducted_count = 0
        manual_rejected_count = 0
        negative_remarks_count = 0

        # Mapping for Unbill data columns (ACCT_CODE to PERCENTAGE)
        data_fields = [
            "ACCT_CODE",
            "ACCT_NAME",
            "MASTER_ACCT_CODE",
            "MASTER_NAME",
            "BILLCYCLE",
            "CUSTOMER_TYPE",
            "CREDIT_CLASS",
            "CREDIT_LIMIT",
            "DEPOSIT",
            "ACCT_CUR_BALANCE",
            "UNBILLED_AMOUNT",
            "AVAILABLE_CREDIT",
            "SUB_STATUS",
            "CREDIT_POLICY",
            "TOTAL_CREDIT_LIMIT",
            "CREDIT_EXPOSURE",
            "PERCENTAGE",
        ]

        data_field_map = {}
        for f in data_fields:
            data_field_map[f] = _find_col_by_aliases(cols, [f, f.lower(), f.replace("_", "")])

        for row_idx, (_, row) in enumerate(df_unbill.iterrows(), start=2):
            raw_msisdn = _clean_str(row.get(msisdn_col))
            msisdn_880 = _format_msisdn(raw_msisdn)

            # Look up in Database
            db_entry = db_lookup.get(msisdn_880, {})

            master_account = db_entry.get("Master Account", "")
            company_name = db_entry.get("Company Name", "")
            card_holder_name = db_entry.get("C. Holder Name", "")
            card_no = db_entry.get("Card No", "")
            exp_date = db_entry.get("Expiry", "")
            bank_name = db_entry.get("BANK", "")

            # Exp2 calculation
            exp_clean = re.sub(r"\D", "", exp_date)
            if len(exp_clean) >= 4:
                # Right 2 & Left 2
                exp2_val = exp_clean[-2:] + exp_clean[:2]
            else:
                exp2_val = exp_clean

            # Credit exposure & $$$
            exp_num = to_num(row.get(exposure_col)) if exposure_col else 0.0
            usd_val = round(exp_num / rate, 2) if rate > 0 else 0.0

            # Construct row values
            row_data: List[Any] = [
                msisdn_880,  # 1st MSISDN: prefixed with 880
                raw_msisdn,  # 2nd MSISDN: original
            ]
            for f in data_fields:
                matched_col = data_field_map.get(f)
                val = row.get(matched_col) if matched_col else ""
                row_data.append(_clean_str(val))

            row_data.extend(
                [
                    master_account,  # MasterAccount
                    company_name,  # Company Name
                    card_holder_name,  # Card Holder Name
                    card_no,  # Card
                    exp_date,  # Exp
                    exp2_val,  # Exp2 (formula layer writes Excel formula)
                    bank_name,  # Bank
                    usd_val,  # $$$ (formula layer writes Excel formula)
                ]
            )

            master_rows.append(row_data)

            # Rejection / Exclusion Checks in Strict Hierarchical Order:
            # 1. Manual Force Working Whitelist (Overrides all exclusions)
            if msisdn_880 in manual_force_working:
                working_rows.append(row_data)
                continue

            # 2. Manual Don't Deduct Blacklist (Explicit User Exclusion)
            if msisdn_880 in manual_dont_deduct:
                manual_rejected_count += 1
                dont_deduct_rows.append(row_data + ["Manual Exclusion (User Don't Deduct List)"])
                continue

            # 3. Previous Easypay Deductions Check
            # Crucial User Rule: ONLY Approved transactions are excluded into Don't Deduct.
            # If transaction was Declined, it is NOT in previous_deductions and remains eligible for retry.
            if msisdn_880 in previous_deductions:
                already_deducted_count += 1
                dont_deduct_rows.append(row_data + ["Already Deducted in Previous Easypay (Approved)"])
                continue

            # 4. No Card
            clean_card = re.sub(r"\D", "", card_no)
            if exclude_no_cards and (not card_no or not clean_card or len(clean_card) < 10 or card_no.lower() in ("0", "n/a", "none", "-")):
                no_card_count += 1
                dont_deduct_rows.append(row_data + ["No Card Number"])
                continue

            # 5. Negative Instruction, Remark or Note in Card field (e.g. "Bashundhara group ...", "FC Account", "don't deduct")
            card_has_letters = bool(re.search(r"[a-zA-Z]", card_no))
            card_lower = card_no.lower()
            negative_keywords = [
                "don't deduct", "dont deduct", "don’t deduct", "do not deduct",
                "cancel", "cancelled", "hold deduct", "stop charging", "need waiver",
                "fc account", "fcac", "fc ac", "account"
            ]
            if exclude_card_remarks and (card_has_letters or any(kw in card_lower for kw in negative_keywords)):
                negative_remarks_count += 1
                dont_deduct_rows.append(row_data + [f"Card Remark / Note Prefix in Card field ({card_no})"])
                continue

            # 6. Dynamic Custom Rules (User-Configured Rules)
            rule_matched = False
            for c_rule in custom_rules:
                if not c_rule.get("enabled", True):
                    continue
                filters = c_rule.get("filters")
                if not isinstance(filters, list) or not filters:
                    filters = [{"field": c_rule.get("field", "Card No"), "condition": c_rule.get("condition", "contains"), "value": c_rule.get("value", "")}]
                logic = str(c_rule.get("filters_logic", "AND")).upper()
                act = str(c_rule.get("action", "dont_deduct")).lower()
                r_reason = c_rule.get("reason") or c_rule.get("name") or "Custom Rule Match"
                account_number = _clean_str(row.get(data_field_map.get("ACCT_CODE"))) if data_field_map.get("ACCT_CODE") else ""
                field_values = {
                    "company name": company_name,
                    "master account": master_account,
                    "account number": account_number,
                    "c. holder name": card_holder_name,
                    "card no": card_no,
                    "bank": bank_name,
                    "msisdn": msisdn_880,
                    "usd amount": str(usd_val),
                }
                filter_results = []
                for condition_rule in filters:
                    fld = str(condition_rule.get("field", "")).strip().lower()
                    cond = str(condition_rule.get("condition", "contains")).lower()
                    val = str(condition_rule.get("value", "")).strip().casefold()
                    target_str = str(field_values.get(fld, ""))
                    target_str_low = target_str.casefold()
                    if cond == "has_letters":
                        is_hit = bool(re.search(r"[a-zA-Z]", target_str))
                    elif cond == "contains":
                        is_hit = bool(val and val in target_str_low)
                    elif cond == "equals":
                        is_hit = val == target_str_low
                    elif cond == "starts_with":
                        is_hit = target_str_low.startswith(val) if val else False
                    elif cond in ("less_than_equal", "<="):
                        try:
                            is_hit = float(target_str) <= float(val)
                        except (TypeError, ValueError):
                            is_hit = False
                    else:
                        is_hit = False
                    filter_results.append(is_hit)
                is_hit = bool(filter_results) and (any(filter_results) if logic == "OR" else all(filter_results))

                if is_hit:
                    rule_matched = True
                    if act == "dont_deduct":
                        dont_deduct_rows.append(row_data + [f"Custom Rule: {r_reason}"])
                        break
                    elif act == "working":
                        working_rows.append(row_data)
                        break

            if rule_matched:
                continue

            # 7. Expired Card
            if exclude_expired_cards:
                is_exp, exp_reason = is_card_expired(exp_date)
                if is_exp:
                    expired_count += 1
                    card_expiry_rows.append(row_data + [f"Card Expired ({exp_date})"])
                    dont_deduct_rows.append(row_data + [f"Card Expired ({exp_date})"])
                    continue

            # Eligible -> Working File
            working_rows.append(row_data)

        # Write output Excel workbooks
        thin_border = Border(
            left=Side(style="thin", color="CCCCCC"),
            right=Side(style="thin", color="CCCCCC"),
            top=Side(style="thin", color="CCCCCC"),
            bottom=Side(style="thin", color="CCCCCC"),
        )
        header_fill_main = PatternFill(start_color="FFF082", end_color="FFF082", fill_type="solid")
        header_fill_work = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        header_fill_reject = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        header_fill_expiry = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
        header_font = Font(name="Calibri", size=9, bold=True, color="000000")
        data_font = Font(name="Calibri", size=9)

        def save_workbook(path: Path, header_cols: List[str], data_rows: List[List[Any]], fill_type: PatternFill) -> None:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Report"
            ws.append(header_cols)
            for cell in ws[1]:
                cell.fill = fill_type
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.border = thin_border

            for r_idx, r_vals in enumerate(data_rows, start=2):
                ws.append(r_vals)
                # If template has Exp2 (col 25 / Y) and $$$ (col 27 / AA)
                if len(r_vals) >= 27:
                    # Exp2 formula =RIGHT(X{r_idx},2)&LEFT(X{r_idx},2)
                    ws.cell(row=r_idx, column=25).value = f"=RIGHT(X{r_idx},2)&LEFT(X{r_idx},2)"
                    # $$$ formula =ROUND(R{r_idx}/{rate},2)
                    ws.cell(row=r_idx, column=27).value = f"=ROUND(R{r_idx}/{rate},2)"

            for row in ws.iter_rows(min_row=2, max_row=len(data_rows) + 1):
                for cell in row:
                    cell.border = thin_border
                    cell.font = data_font
                    cell.alignment = Alignment(vertical="center")

            wb.save(str(path))

        working_path = REPORTS_DIR / "Working_File.xlsx"
        dont_deduct_path = REPORTS_DIR / "Dont_Deduct_File.xlsx"
        card_expiry_path = REPORTS_DIR / "Card_Expiry_File.xlsx"
        daily_unbill_path = REPORTS_DIR / "Daily_Unbill_File.xlsx"
        master_path = REPORTS_DIR / "Unbill_Consolidated_Report.xlsx"

        save_workbook(working_path, TEMPLATE_COLUMNS, working_rows, header_fill_work)
        save_workbook(dont_deduct_path, TEMPLATE_COLUMNS + ["Rejection_Reason"], dont_deduct_rows, header_fill_reject)
        save_workbook(card_expiry_path, TEMPLATE_COLUMNS + ["Rejection_Reason"], card_expiry_rows, header_fill_expiry)
        save_workbook(master_path, TEMPLATE_COLUMNS, master_rows, header_fill_main)
        
        # Ensure Daily_Unbill_File.xlsx exists
        if not daily_unbill_path.is_file() and not df_unbill.empty:
            self.export_clean_unbill_file(df_unbill, daily_unbill_path)

        # Generate Easy Pay Deduction Files (The user's primary goal)
        # TXT: NO header, zero spaces anywhere, comma-separated: <CardNo>,<Exp2>,<DedUSD>,<MSISDN>IRUB
        # CSV: Header "Credit CardNo,Card Expiry,DedUSD,MSISDN"
        easypay_txt_path = REPORTS_DIR / "Easy_Pay_Deduction.txt"
        easypay_csv_path = REPORTS_DIR / "Easy_Pay_Deduction.csv"

        txt_lines: List[str] = []
        csv_lines: List[str] = ["Credit CardNo,Card Expiry,DedUSD,MSISDN\n"]

        for r in working_rows:
            raw_card = str(r[22]).strip()
            # Gateway TXT requires pure card digits (Amex: 15, Visa/Mastercard: 16)
            clean_digits = re.sub(r"\D", "", raw_card)
            clean_card_no_space = clean_digits if 14 <= len(clean_digits) <= 19 else re.sub(r"\s+", "", raw_card)
            exp2_code = str(r[24]).strip()
            try:
                usd_amt = f"{float(r[26]):.2f}"
            except Exception:
                usd_amt = "0.00"
            msisdn_irub = f"{r[0]}IRUB"

            # Strict Gateway TXT: No header, zero spaces
            txt_lines.append(f"{clean_card_no_space},{exp2_code},{usd_amt},{msisdn_irub}\n")
            # Gateway CSV: Standard header, original card spacing
            csv_lines.append(f"{raw_card},{exp2_code},{usd_amt},{msisdn_irub}\n")

        with open(easypay_txt_path, "w", encoding="utf-8") as f:
            f.writelines(txt_lines)

        with open(easypay_csv_path, "w", encoding="utf-8") as f:
            f.writelines(csv_lines)

        # Also store dated copy
        date_str = datetime.now().strftime("%d_%m_%Y")
        dated_txt = REPORTS_DIR / f"Easy Pay deduction__{date_str}_1.txt"
        dated_csv = REPORTS_DIR / f"Easy Pay deduction__{date_str}_1.csv"
        try:
            with open(dated_txt, "w", encoding="utf-8") as f:
                f.writelines(txt_lines)
            with open(dated_csv, "w", encoding="utf-8") as f:
                f.writelines(csv_lines)
        except Exception as exc:
            logger.warning(f"Could not save dated Easy Pay files: {exc}")

        reports_meta = {
            "working_file": {
                "filename": "Working_File.xlsx",
                "count": len(working_rows),
                "file_size": working_path.stat().st_size if working_path.exists() else 0,
            },
            "dont_deduct_file": {
                "filename": "Dont_Deduct_File.xlsx",
                "count": len(dont_deduct_rows),
                "file_size": dont_deduct_path.stat().st_size if dont_deduct_path.exists() else 0,
                "reasons": {
                    "already_deducted": already_deducted_count,
                    "expired": expired_count,
                    "no_card": no_card_count,
                    "manual_excluded": manual_rejected_count,
                    "negative_remarks": negative_remarks_count,
                },
            },
            "card_expiry_file": {
                "filename": "Card_Expiry_File.xlsx",
                "count": len(card_expiry_rows),
                "file_size": card_expiry_path.stat().st_size if card_expiry_path.exists() else 0,
            },
            "daily_unbill_file": {
                "filename": "Daily_Unbill_File.xlsx",
                "count": total_msisdn,
                "file_size": daily_unbill_path.stat().st_size if daily_unbill_path.exists() else 0,
            },
            "easypay_deduction": {
                "filename_txt": "Easy_Pay_Deduction.txt",
                "filename_csv": "Easy_Pay_Deduction.csv",
                "display_name_txt": f"Easy Pay deduction__{date_str}_1.txt",
                "display_name_csv": f"Easy Pay deduction__{date_str}_1.csv",
                "count": len(working_rows),
                "file_size_txt": easypay_txt_path.stat().st_size if easypay_txt_path.exists() else 0,
                "file_size_csv": easypay_csv_path.stat().st_size if easypay_csv_path.exists() else 0,
            },
            "consolidated_master": {
                "filename": "Unbill_Consolidated_Report.xlsx",
                "count": len(master_rows),
                "file_size": master_path.stat().st_size if master_path.exists() else 0,
            },
            "dollar_rate": rate,
            "kpi_metrics": kpi_metrics,
            "generated_at": datetime.now().isoformat(),
        }

        manifest["reports"] = reports_meta
        manifest["kpi_metrics"] = kpi_metrics
        self._save_manifest(manifest)

        return reports_meta

    def search_records(
        self,
        target: str = "working",
        query: str = "",
        page: int = 1,
        page_size: int = 25,
    ) -> Dict[str, Any]:
        """Search records across working, dont_deduct, database, or unbill."""
        df: Optional[pd.DataFrame] = None
        target = target.lower()

        if target in ("working", "working_file"):
            p = REPORTS_DIR / "Working_File.xlsx"
            if p.is_file():
                df = self.read_dataframe(p)
        elif target in ("dont_deduct", "dont_deduct_file"):
            p = REPORTS_DIR / "Dont_Deduct_File.xlsx"
            if p.is_file():
                df = self.read_dataframe(p)
        elif target in ("card_expiry", "card_expiry_file", "expiry"):
            p = REPORTS_DIR / "Card_Expiry_File.xlsx"
            if p.is_file():
                df = self.read_dataframe(p)
        elif target in ("easypay", "easypay_txt", "easypay_csv"):
            p = REPORTS_DIR / "Easy_Pay_Deduction.csv"
            if p.is_file():
                try:
                    df = pd.read_csv(p, dtype=str)
                except Exception:
                    df = None
        elif target in ("posting", "rirsbill"):
            p = self.get_download_path("posting_xlsx") or self.get_download_path("posting_csv")
            if p and p.is_file():
                try:
                    df = self.read_dataframe(p)
                except Exception:
                    df = None
        elif target in ("decline", "decline_sms"):
            p = self.get_download_path("decline_sms_xlsx") or self.get_download_path("decline_sms_csv")
            if p and p.is_file():
                try:
                    if p.suffix.lower() == ".csv":
                        df = pd.read_csv(p, encoding="utf-8-sig", dtype=str)
                    else:
                        df = self.read_dataframe(p)
                except Exception:
                    df = None
        elif target in ("corp_mail", "corp", "corp_declined"):
            p = self.get_download_path("corp_mail_xlsx")
            if p and p.is_file():
                try:
                    df = self.read_dataframe(p)
                except Exception:
                    df = None
        elif target in ("ind_declined", "ind", "ind_declined_list"):
            p = self.get_download_path("ind_declined_xlsx")
            if p and p.is_file():
                try:
                    df = self.read_dataframe(p)
                except Exception:
                    df = None
        elif target == "database":
            df = self.get_database_df()
        elif target in ("unbill", "daily_unbill", "daily_unbill_file"):
            p_clean = REPORTS_DIR / "Daily_Unbill_File.xlsx"
            if p_clean.is_file():
                df = self.read_dataframe(p_clean)
            else:
                manifest = self.get_manifest()
                um = manifest.get("sources", {}).get("unbill_file")
                if um and um.get("stored_filename"):
                    p = SOURCES_DIR / um["stored_filename"]
                    if p.is_file():
                        df = self.read_dataframe(p)

        if df is None or df.empty:
            return {
                "target": target,
                "query": query,
                "total": 0,
                "page": page,
                "page_size": page_size,
                "total_pages": 1,
                "columns": [],
                "rows": [],
            }

        cols = list(df.columns)
        if query and query.strip():
            q = query.strip()
            q_digits = re.sub(r"\D", "", q)

            mask = pd.Series(False, index=df.index)

            # 1. MSISDN match
            m_col = _find_col_by_aliases(cols, ["msisdn", "mobile", "phone", "service_no"])
            if m_col and m_col in df.columns:
                mask |= df[m_col].astype(str).str.contains(q, case=False, na=False)
                if q_digits and len(q_digits) >= 4:
                    mask |= df[m_col].astype(str).apply(lambda v: q_digits in re.sub(r"\D", "", str(v)))

            # 2. Card No match (both FULL number and last 4 digits like ****1234 or 1234)
            card_col = _find_col_by_aliases(cols, ["card no", "card", "card_no", "card_number"])
            if card_col and card_col in df.columns:
                mask |= df[card_col].astype(str).str.contains(q, case=False, na=False)
                if q_digits:
                    if len(q_digits) == 4:
                        mask |= df[card_col].astype(str).apply(
                            lambda v: re.sub(r"\D", "", str(v)).endswith(q_digits) or q_digits in re.sub(r"\D", "", str(v))
                        )
                    elif len(q_digits) > 4:
                        mask |= df[card_col].astype(str).apply(
                            lambda v: q_digits in re.sub(r"\D", "", str(v))
                        )

            # 3. Expiry match (e.g. 0924, 1228)
            exp_col = _find_col_by_aliases(cols, ["expiry", "exp", "exp date", "exp_date"])
            if exp_col and exp_col in df.columns:
                mask |= df[exp_col].astype(str).str.contains(q, case=False, na=False)
                if q_digits:
                    mask |= df[exp_col].astype(str).apply(lambda v: q_digits in re.sub(r"\D", "", str(v)))

            # 4. Bank name match
            bank_col = _find_col_by_aliases(cols, ["bank", "bank name", "bank_name"])
            if bank_col and bank_col in df.columns:
                mask |= df[bank_col].astype(str).str.contains(q, case=False, na=False)

            # 5. Global text match across all other columns (Company Name, Master Account, etc.)
            for c in cols:
                if c not in (m_col, card_col, exp_col, bank_col):
                    mask |= df[c].astype(str).str.contains(q, case=False, na=False)

            df = df[mask]

        total_rows = len(df)
        total_pages = max(1, math.ceil(total_rows / page_size))
        page = max(1, min(page, total_pages))

        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        slice_df = df.iloc[start_idx:end_idx].fillna("")

        return {
            "target": target,
            "query": query,
            "total": total_rows,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "columns": cols,
            "rows": slice_df.to_dict(orient="records"),
        }

    def store_kam_mapping(self, dataframe: pd.DataFrame) -> Path:
        """Persist a validated corporate account-to-KAM/RAM mapping workbook."""
        account_col = next((col for col in dataframe.columns if str(col).strip().casefold() == "account"), None)
        if account_col is None:
            raise ValueError("Mapping file must include an ACCOUNT column.")
        if dataframe.empty:
            raise ValueError("Mapping file contains no account mappings.")
        global _kam_cache, _kam_cache_mtime
        IR_UNBILL_DIR.mkdir(parents=True, exist_ok=True)
        target = IR_UNBILL_DIR / "kam_mapping.xlsx"
        clean = dataframe.copy()
        if account_col != "ACCOUNT":
            clean = clean.rename(columns={account_col: "ACCOUNT"})
        clean["ACCOUNT"] = clean["ACCOUNT"].fillna("").astype(str).str.strip()
        clean = clean[clean["ACCOUNT"].ne("")]
        if clean.empty:
            raise ValueError("Mapping file contains no non-empty ACCOUNT values.")
        clean.to_excel(target, index=False)
        _kam_cache = None
        _kam_cache_mtime = 0.0
        return target

    def _load_kam_mapping(self) -> Dict[str, Dict[str, Any]]:
        """Load Master Account wise KAM, ERM, TEAM_LEAD mapping table."""
        global _kam_cache, _kam_cache_mtime
        candidate_paths = [
            IR_UNBILL_DIR / "kam_mapping.xlsx",
            DATA_DIR / "ir_unbill" / "kam_mapping.xlsx",
            Path("data/ir_unbill/kam_mapping.xlsx"),
            Path("ubill_test_data/Corporate Postpaid Master Account wise KAM mapping Nov_2026.xlsx"),
            Path("c:/Users/HP/Desktop/Unbill all file/Corporate Postpaid Master Account wise KAM mapping Nov_2026.xlsx"),
            Path("c:/Users/HP/Desktop/All file/Update corporate AC Mapping_ Dec22.xlsx"),
        ]
        target_path: Optional[Path] = None
        for cp in candidate_paths:
            if cp.is_file():
                target_path = cp
                break

        if not target_path:
            return {}

        try:
            mtime = target_path.stat().st_mtime
            if _kam_cache is not None and mtime == _kam_cache_mtime:
                return _kam_cache

            df = pd.read_excel(target_path, dtype=str)
            if "ACCOUNT" in df.columns:
                df["clean_acc"] = df["ACCOUNT"].astype(str).str.strip()
                df = df[df["clean_acc"].str.len() > 0]
                _kam_cache = df.set_index("clean_acc").to_dict(orient="index")
                _kam_cache_mtime = mtime
                return _kam_cache
        except Exception as exc:
            logger.warning(f"Error loading KAM mapping: {exc}")
        return {}

    def generate_step2_deliverables(
        self,
        date_str: Optional[str] = None,
        batch_seq: str = "01",
        pasted_text: Optional[str] = None,
        uploaded_file_path: Optional[Union[str, Path]] = None,
        source_records: Optional[List[Dict[str, Any]]] = None,
        unbill_scope_only: bool = False,
    ) -> Dict[str, Any]:
        """
        Step 2: Process settlement results from EasyPay after card deduction.
        Generates:
          1. Billing Posting File: RIRSBILL _<YYYYMMDD>_01.xlsx and .csv (for Approved transactions)
          2. Decline SMS File: Decline_SMS_<YYYYMMDD>_01.csv and .xlsx (for Declined transactions)
          3. Corporate Declined Mail Report: Corp Mail_DD_MM_YY.xlsx (KAM, ERM, TEAM_LEAD, ERM Mail)
          4. Individual Declined List: Ind declined list_DD_MM_YY.xlsx
        """
        manifest = self.get_manifest()
        raw_rows: List[Dict[str, Any]] = []
        settlement_filename: Optional[str] = None
        settlement_source_type: Optional[str] = None

        # 1. Resolve source data
        if pasted_text and pasted_text.strip():
            raw_rows = self._parse_settlement_text(pasted_text)
            settlement_filename = f"Pasted_Settlement_{datetime.now().strftime('%H%M%S')}.csv"
            settlement_source_type = "pasted"
            try:
                if raw_rows:
                    pd.DataFrame(raw_rows).to_csv(SOURCES_DIR / "step2_settlement.csv", index=False)
            except Exception as e_save:
                logger.warning(f"Failed to persist pasted settlement: {e_save}")
        elif uploaded_file_path:
            p_up = Path(uploaded_file_path)
            if p_up.is_file():
                settlement_filename = p_up.name
                settlement_source_type = "uploaded"
                if p_up.suffix.lower() in (".xlsx", ".xls", ".xlsm"):
                    try:
                        all_sheets = self.read_excel_all_sheets(p_up)
                        found_sheet = None
                        for sname, s_df in all_sheets.items():
                            sname_upper = sname.upper()
                            if "EASYPAY" in sname_upper or "DEDUCTION" in sname_upper or "SETTLEMENT" in sname_upper:
                                found_sheet = s_df
                                break
                        if found_sheet is None:
                            for sname, s_df in all_sheets.items():
                                s_cols_upper = [str(c).upper().strip() for c in s_df.columns]
                                if any(c in ("TXN STAT", "TRANSACTION STATUS", "TXN STATUS", "TXN STAT.") or "A. CODE" in c for c in s_cols_upper):
                                    found_sheet = s_df
                                    break
                        df_up = found_sheet if found_sheet is not None else self.read_dataframe(p_up)
                    except Exception:
                        df_up = self.read_dataframe(p_up)
                else:
                    for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
                        try:
                            txt = p_up.read_text(encoding=enc)
                            parsed = self._parse_settlement_text(txt)
                            if parsed:
                                raw_rows = parsed
                                break
                        except Exception:
                            continue
                    if not raw_rows:
                        df_up = self.read_dataframe(p_up)
                        raw_rows = df_up.to_dict(orient="records")
                if not raw_rows and 'df_up' in locals():
                    raw_rows = df_up.to_dict(orient="records")
                try:
                    dest_file = SOURCES_DIR / f"step2_settlement{p_up.suffix.lower()}"
                    shutil.copy2(p_up, dest_file)
                except Exception as e_cp:
                    logger.warning(f"Failed to copy uploaded settlement: {e_cp}")
        elif source_records is not None and len(source_records) > 0:
            raw_rows = list(source_records)
            settlement_filename = "In-memory records"
            settlement_source_type = "memory"
        else:
            # 1. Check dedicated step2_settlement file first
            p_s2_xlsx = SOURCES_DIR / "step2_settlement.xlsx"
            p_s2_csv = SOURCES_DIR / "step2_settlement.csv"
            if p_s2_xlsx.is_file():
                try:
                    all_sheets = self.read_excel_all_sheets(p_s2_xlsx)
                    found_sheet = None
                    for sname, s_df in all_sheets.items():
                        sname_upper = sname.upper()
                        if "EASYPAY" in sname_upper or "DEDUCTION" in sname_upper or "SETTLEMENT" in sname_upper:
                            found_sheet = s_df
                            break
                    if found_sheet is None:
                        for sname, s_df in all_sheets.items():
                            s_cols_upper = [str(c).upper().strip() for c in s_df.columns]
                            if any(c in ("TXN STAT", "TRANSACTION STATUS", "TXN STATUS", "TXN STAT.") or "A. CODE" in c for c in s_cols_upper):
                                found_sheet = s_df
                                break
                    df_s2 = found_sheet if found_sheet is not None else pd.read_excel(p_s2_xlsx)
                    raw_rows = df_s2.to_dict(orient="records")
                    settlement_filename = "step2_settlement.xlsx"
                    settlement_source_type = "saved"
                except Exception:
                    raw_rows = []
            elif p_s2_csv.is_file():
                try:
                    df_s2 = pd.read_csv(p_s2_csv)
                    raw_rows = df_s2.to_dict(orient="records")
                    settlement_filename = "step2_settlement.csv"
                    settlement_source_type = "saved"
                except Exception:
                    raw_rows = []

            # 2. Fallback to Card 4 (previous_deduction)
            if not raw_rows:
                p_csv = SOURCES_DIR / "previous_deduction.csv"
                p_xlsx = SOURCES_DIR / "previous_deduction.xlsx"
                if p_xlsx.is_file():
                    try:
                        all_sheets = self.read_excel_all_sheets(p_xlsx)
                        found_sheet = None
                        for sname, s_df in all_sheets.items():
                            sname_upper = sname.upper()
                            if "EASYPAY" in sname_upper or "DEDUCTION" in sname_upper or "SETTLEMENT" in sname_upper:
                                found_sheet = s_df
                                break
                        if found_sheet is None:
                            for sname, s_df in all_sheets.items():
                                s_cols_upper = [str(c).upper().strip() for c in s_df.columns]
                                if any(c in ("TXN STAT", "TRANSACTION STATUS", "TXN STATUS", "TXN STAT.") or "A. CODE" in c for c in s_cols_upper):
                                    found_sheet = s_df
                                    break
                        df_prev = found_sheet if found_sheet is not None else pd.read_excel(p_xlsx)
                        raw_rows = df_prev.to_dict(orient="records")
                        settlement_filename = manifest.get("sources", {}).get("previous_deduction", {}).get("original_filename") or "previous_deduction.xlsx"
                        settlement_source_type = "previous_deduction"
                    except Exception:
                        raw_rows = []
                elif p_csv.is_file():
                    try:
                        df_prev = pd.read_csv(p_csv)
                        raw_rows = df_prev.to_dict(orient="records")
                        settlement_filename = manifest.get("sources", {}).get("previous_deduction", {}).get("original_filename") or "previous_deduction.csv"
                        settlement_source_type = "previous_deduction"
                    except Exception:
                        raw_rows = []

        if not raw_rows:
            raise ValueError("No settlement data available. Please paste EasyPay results or upload an Excel/CSV file.")

        # 2. Extract database map and daily unbill exposure map
        db_map = self.get_database_dict()
        manifest = self.get_manifest()
        dollar_rate = float(manifest.get("dollar_rate", 124.7) or 124.7)

        unbill_map: Dict[str, float] = {}
        unbill_info_map: Dict[str, Dict[str, Any]] = {}
        daily_path = self.get_download_path("daily_unbill")
        df_ub = None
        if daily_path and daily_path.is_file():
            try:
                df_ub = self.read_dataframe(daily_path)
                for _, row in df_ub.iterrows():
                    m = _format_msisdn(row.get("MSISDN"))
                    if m:
                        try:
                            exp_val = float(row.get("CREDIT_EXPOSURE", 0.0) or 0.0)
                            unbill_map[m] = exp_val
                        except Exception:
                            pass
                        try:
                            unbill_info_map[m] = {
                                "cb": float(row.get("ACCT_CUR_BALANCE", 0.0) or 0.0),
                                "ub": float(row.get("UNBILLED_AMOUNT", 0.0) or 0.0),
                                "limit": float(row.get("CREDIT_LIMIT", 5000.0) or 5000.0),
                                "master_acct": str(row.get("MASTER_ACCT_CODE", "") or "").strip(),
                                "comp_name": str(row.get("MASTER_NAME") or row.get("ACCT_NAME") or "").strip(),
                            }
                        except Exception:
                            pass
            except Exception:
                pass

        # 3. Parse settlement records
        parsed_approved: List[Dict[str, Any]] = []
        parsed_declined: List[Dict[str, Any]] = []
        detected_date_str = ""

        for row in raw_rows:
            # Find status
            stat_val = ""
            for k in ("TXN STAT", "Status", "stat", "Transaction Status", "STATUS", "Result"):
                if k in row and row[k] is not None and not pd.isna(row[k]):
                    stat_val = str(row[k]).strip()
                    break

            if not stat_val:
                continue

            stat_upper = stat_val.upper()
            phase2 = self.get_rules().get("phase2_rules", {})
            approved_terms = phase2.get("approved_status_terms", ["APPROV", "SUCCESS"])
            declined_terms = phase2.get("declined_status_terms", ["DECLIN", "FAIL", "REJECT"])
            is_approved = any(str(term).upper() in stat_upper for term in approved_terms if str(term).strip())
            is_declined = any(str(term).upper() in stat_upper for term in declined_terms if str(term).strip())

            if is_approved == is_declined:
                continue

            # Find MSISDN (from REMARK, MSISDN, Customer Ref)
            raw_remark = ""
            for k in ("REMARK", "Remark", "MSISDN", "msisdn", "CUSTOMER REF", "Customer Ref", "CustomerRef"):
                if k in row and row[k] is not None and not pd.isna(row[k]):
                    raw_remark = str(row[k]).strip()
                    break

            clean_m = ""
            m_match = re.search(r"8801\d{9}", raw_remark)
            if m_match:
                clean_m = m_match.group(0)
            else:
                digits_only = re.sub(r"\D", "", raw_remark)
                if len(digits_only) == 13 and digits_only.startswith("8801"):
                    clean_m = digits_only
                elif len(digits_only) == 11 and digits_only.startswith("01"):
                    clean_m = f"88{digits_only}"

            if not clean_m:
                continue

            # Scope filtering if requested
            if unbill_scope_only:
                is_in_unbill = (clean_m in unbill_map) or ("IRUB" in raw_remark.upper())
                if not is_in_unbill:
                    continue

            # Card No
            card_no = ""
            for k in ("CARD NO", "Card No", "Credit CardNo", "CardNo", "CARD_NO"):
                if k in row and row[k] is not None and not pd.isna(row[k]):
                    card_no = str(row[k]).strip()
                    break

            # Auth / Approval Code
            auth_code = ""
            for k in ("A. CODE", "A_CODE", "AuthCode", "Approval Code", "Auth Code", "Approval"):
                if k in row and row[k] is not None and not pd.isna(row[k]):
                    val = str(row[k]).strip()
                    if val.endswith(".0"):
                        val = val[:-2]
                    auth_code = val
                    break

            # USD Amount
            txn_amt_usd = 0.0
            for k in ("TXN AMOUNT", "DedUSD", "Amount", "TXN_AMOUNT", "AMOUNT"):
                if k in row and row[k] is not None and not pd.isna(row[k]):
                    try:
                        txn_amt_usd = float(row[k])
                    except Exception:
                        pass
                    break

            # Date
            txn_date_raw = ""
            for k in ("TXN DATE", "Date", "TXN_DATE", "Transaction Date"):
                if k in row and row[k] is not None and not pd.isna(row[k]):
                    txn_date_raw = str(row[k]).strip()
                    break

            if txn_date_raw and not detected_date_str:
                d_digits = re.sub(r"\D", "", txn_date_raw)
                if len(d_digits) >= 8:
                    if txn_date_raw.startswith("202"):
                        detected_date_str = d_digits[:8]
                    else:
                        # DDMMYYYY -> YYYYMMDD
                        detected_date_str = f"{d_digits[4:8]}{d_digits[2:4]}{d_digits[:2]}"

            item_payload = {
                "msisdn": clean_m,
                "card_no": card_no,
                "auth_code": auth_code,
                "txn_amt_usd": txn_amt_usd,
                "raw_remark": raw_remark,
                "status": stat_val,
            }

            if is_approved:
                parsed_approved.append(item_payload)
            else:
                parsed_declined.append(item_payload)

        # 4. Finalize Date Strings
        final_date_str = date_str or detected_date_str or datetime.now().strftime("%Y%m%d")
        if len(final_date_str) == 8:
            yyyy, mm, dd = final_date_str[:4], final_date_str[4:6], final_date_str[6:8]
        else:
            now = datetime.now()
            yyyy, mm, dd = now.strftime("%Y"), now.strftime("%m"), now.strftime("%d")
            final_date_str = f"{yyyy}{mm}{dd}"

        formatted_dd_mm_yyyy = f"{dd}.{mm}.{yyyy}"

        # 5. Build Billing Posting DataFrame (14 columns)
        POSTING_COLUMNS = [
            "MSISDN",
            "Account Type",
            "Payment Method",
            "Payment Amount",
            "Remarks",
            "Reason Code",
            "Bank Name",
            "Bank Branch Name",
            "Card Holder Name",
            "Card Type",
            "Credit Card Number",
            "Check Number",
            "Check Date",
            "Account Holder Name",
        ]

        posting_rows: List[Dict[str, Any]] = []
        phase2 = self.get_rules().get("phase2_rules", {})

        def matches_posting_filter(item: Dict[str, Any]) -> bool:
            if not phase2.get("posting_filter_enabled", False):
                return True
            targets = {
                "status": str(item.get("status", "")),
                "remarks": str(item.get("raw_remark", "")),
                "msisdn": str(item.get("msisdn", "")),
            }
            target = targets.get(phase2.get("posting_filter_field", "remarks"), "").strip().casefold()
            value = str(phase2.get("posting_filter_value", "")).strip().casefold()
            condition = phase2.get("posting_filter_condition", "contains")
            if condition == "exists":
                return bool(target)
            if condition == "contains":
                return value in target
            if condition == "equals":
                return target == value
            if condition == "not_contains":
                return bool(target) and value not in target
            return False

        for item in parsed_approved if phase2.get("post_approved", True) else []:
            if not matches_posting_filter(item):
                continue
            m = item["msisdn"]
            db_rec = db_map.get(m, {})

            raw_holder = str(db_rec.get("C. Holder Name", "") or "").strip()
            holder_name = raw_holder.split("/")[0].strip() if "/" in raw_holder else raw_holder
            if not holder_name:
                holder_name = "ROAMING SUBSCRIBER"

            db_bank = str(db_rec.get("BANK", "") or "").strip()
            if db_bank.upper() == "SOUTH EAST":
                branch = "South East CR"
            elif db_bank.upper() == "SOUTH EAST BANK LTD":
                branch = "South East Bank Ltd CR"
            elif db_bank.upper().endswith("CR"):
                branch = db_bank
            elif db_bank:
                branch = f"{db_bank}CR"
            else:
                branch = "CITYCR"

            if m in unbill_map and unbill_map[m] > 0:
                payment_amount = round(unbill_map[m], 2)
            elif item["txn_amt_usd"] > 0:
                payment_amount = round(item["txn_amt_usd"] * dollar_rate, 2)
            else:
                payment_amount = 0.0

            check_num = item["auth_code"] or "0"
            reason_code = f"Auth_{check_num}"

            posting_rows.append({
                "MSISDN": int(m) if m.isdigit() else m,
                "Account Type": "Roaming",
                "Payment Method": 2001,
                "Payment Amount": payment_amount,
                "Remarks": None,
                "Reason Code": reason_code,
                "Bank Name": "HSBC",
                "Bank Branch Name": branch,
                "Card Holder Name": holder_name,
                "Card Type": "Credit Card",
                "Credit Card Number": item["card_no"],
                "Check Number": int(check_num) if check_num.isdigit() else check_num,
                "Check Date": int(final_date_str) if final_date_str.isdigit() else final_date_str,
                "Account Holder Name": holder_name,
            })

        # 6. Build Decline SMS DataFrame (2 columns)
        DECLINE_MSG = "প্রিয় গ্রাহক, আপনার প্রদত্ত ক্রেডিট কার্ডটি রোমিং বিল কর্তনে অসফল হয়েছে। অনুগ্রহ পূর্বক কার্ডটি লেনদেন উপযোগী করে নিরবচ্ছিন্ন সেবা গ্রহন করুন। বিস্তারিত ০১৮৪৪১৭০৩৫৫"
        decline_rows: List[Dict[str, Any]] = []
        for item in parsed_declined:
            m = item["msisdn"]
            decline_rows.append({
                "MSISDN": int(m) if m.isdigit() else m,
                "Message": DECLINE_MSG,
            })

        # Always append configured fixed decline recipient numbers (e.g. internal test/monitoring numbers)
        rules = manifest.get("rules", {})
        fixed_decline_list = rules.get("fixed_decline_msisdn")
        if fixed_decline_list is None:
            fixed_decline_list = ["8801844170355", "8801817182525"]

        existing_declined_msisdns = {str(item["MSISDN"]) for item in decline_rows}
        for fix_num in fixed_decline_list:
            clean_fix = _format_msisdn(fix_num)
            if clean_fix and clean_fix not in existing_declined_msisdns:
                decline_rows.append({
                    "MSISDN": int(clean_fix) if clean_fix.isdigit() else clean_fix,
                    "Message": DECLINE_MSG,
                })
                existing_declined_msisdns.add(clean_fix)

        # 7. Write output files
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        ubill_test_dir = Path("ubill_test_data")

        # Deliverable 1: Posting Excel & CSV
        posting_xlsx_name = f"RIRSBILL _{final_date_str}_{batch_seq}.xlsx"
        posting_csv_name = f"RIRSBILL _{final_date_str}_{batch_seq}.csv"

        df_posting = pd.DataFrame(posting_rows, columns=POSTING_COLUMNS)
        with pd.ExcelWriter(REPORTS_DIR / posting_xlsx_name, engine="openpyxl") as writer:
            df_posting.to_excel(writer, sheet_name="RIRSBILL", index=False)
        df_posting.to_csv(REPORTS_DIR / posting_csv_name, index=False)

        # Copy posting to ubill_test_data
        if ubill_test_dir.is_dir():
            try:
                shutil.copy2(REPORTS_DIR / posting_xlsx_name, ubill_test_dir / posting_xlsx_name)
                shutil.copy2(REPORTS_DIR / posting_csv_name, ubill_test_dir / posting_csv_name)
            except Exception:
                pass

        # Deliverable 2: Decline SMS CSV & Excel
        decline_sms_csv_name = f"Decline_SMS_{final_date_str}_{batch_seq}.csv"
        decline_sms_xlsx_name = f"Decline_SMS_{final_date_str}_{batch_seq}.xlsx"
        decline_display_xlsx_name = f"Robi_Airtel_IR_Unbilled_Declined__{formatted_dd_mm_yyyy}.xlsx"

        df_decline = pd.DataFrame(decline_rows, columns=["MSISDN", "Message"])
        df_decline.to_csv(REPORTS_DIR / decline_sms_csv_name, index=False, encoding="utf-8-sig")
        with pd.ExcelWriter(REPORTS_DIR / decline_sms_xlsx_name, engine="openpyxl") as writer:
            df_decline.to_excel(writer, sheet_name="Sheet1", index=False)
        with pd.ExcelWriter(REPORTS_DIR / decline_display_xlsx_name, engine="openpyxl") as writer:
            df_decline.to_excel(writer, sheet_name="Sheet1", index=False)

        # Copy decline files to ubill_test_data
        if ubill_test_dir.is_dir():
            try:
                shutil.copy2(REPORTS_DIR / decline_sms_csv_name, ubill_test_dir / decline_sms_csv_name)
                shutil.copy2(REPORTS_DIR / decline_sms_xlsx_name, ubill_test_dir / decline_sms_xlsx_name)
                shutil.copy2(REPORTS_DIR / decline_display_xlsx_name, ubill_test_dir / decline_display_xlsx_name)
            except Exception:
                pass

        # Deliverable 3: Corporate Declined Mail Report (Corp Mail_DD_MM_YY.xlsx)
        # Deliverable 4: Individual Declined List (Ind declined list_DD_MM_YY.xlsx)
        kam_map = self._load_kam_mapping()
        corp_mail_rows: List[Dict[str, Any]] = []
        ind_declined_rows: List[Dict[str, Any]] = []

        d_str_2digit = f"{dd}_{mm}_{yyyy[2:]}"
        corp_mail_xlsx_name = f"Corp Mail_{d_str_2digit}.xlsx"
        ind_declined_xlsx_name = f"Ind declined list_{d_str_2digit}.xlsx"

        for item in parsed_declined:
            m = item["msisdn"]
            db_rec = db_map.get(m, {})
            ub_rec = unbill_info_map.get(m, {})

            # 1. Master account check
            ma = str(db_rec.get("Master Account", "") or ub_rec.get("master_acct", "") or "").strip()
            if ma in ("0", "nan", "None", "-", ""):
                ma = ""

            # 2. Company Name
            comp = str(db_rec.get("Company Name", "") or ub_rec.get("comp_name", "") or "").strip()

            # 3. Card No masked
            raw_card = str(item.get("card_no") or db_rec.get("Card No", "") or "").strip()
            if len(raw_card) >= 4:
                masked_card = f"********{raw_card[-4:]}"
            else:
                masked_card = raw_card

            bank_name = str(db_rec.get("BANK", "") or "").strip()
            expiry_val = str(db_rec.get("Expiry", "") or "").strip()

            # 4. Financial fields
            cb = ub_rec.get("cb", 0.0)
            ub = ub_rec.get("ub", 0.0)
            if cb == 0.0 and ub == 0.0 and item["txn_amt_usd"] > 0:
                ub = round(item["txn_amt_usd"] * dollar_rate, 2)

            total_bill_bdt = round(cb + ub, 2)
            usd_bill = round(total_bill_bdt / dollar_rate, 2) if dollar_rate > 0 else round(item["txn_amt_usd"], 2)
            limit_val = ub_rec.get("limit", 5000.0)

            route_field = phase2.get("corporate_route_field", "master_account")
            route_condition = phase2.get("corporate_route_condition", "exists")
            route_value = str(phase2.get("corporate_route_value", "")).casefold()
            route_targets = {
                "status": str(item.get("status", "")),
                "remarks": str(item.get("raw_remark", "")),
                "master_account": ma,
                "company_name": comp,
            }
            route_target = route_targets.get(route_field, ma).casefold()
            if route_condition == "exists":
                route_corporate = bool(route_target.strip())
            elif route_condition == "contains":
                route_corporate = route_value in route_target
            elif route_condition == "equals":
                route_corporate = route_target.strip() == route_value
            elif route_condition == "not_contains":
                route_corporate = bool(route_target.strip()) and route_value not in route_target
            else:
                route_corporate = bool(ma)

            if route_corporate:
                # Corporate: VLOOKUP KAM, ERM, TEAM_LEAD
                kam_info = kam_map.get(ma, {})
                kam_u = kam_info.get("USER_NAME") or kam_info.get("KAM_CODE") or ""
                erm_u = kam_info.get("ERM") or kam_info.get("ERM_USER") or ""
                lead_u = kam_info.get("TEAM_LEAD") or ""
                erm_mail = ERM_EMAIL_MAP.get(erm_u, "")

                corp_mail_rows.append({
                    "MSISDN": int(m) if m.isdigit() else m,
                    "Master Account": int(ma) if ma.isdigit() else ma,
                    "Company Name": comp,
                    "Card No": masked_card,
                    "Expiry": expiry_val,
                    "BANK": bank_name,
                    "LIMIT": limit_val,
                    "IR CB ": cb,
                    " IR UB ": ub,
                    "TOTAL IR BILL ": total_bill_bdt,
                    "US $": usd_bill,
                    "Card Status": "Declined",
                    "KAM": kam_u,
                    "ERM ": erm_u,
                    "TEAM_LEAD": lead_u,
                    "ERM Mail": erm_mail,
                })
            else:
                # Individual: Ind declined list
                eqv_bdt = total_bill_bdt if total_bill_bdt > 0 else round(item["txn_amt_usd"] * dollar_rate, 2)
                charge_usd = usd_bill if usd_bill > 0 else round(item["txn_amt_usd"], 2)
                ind_declined_rows.append({
                    "MSISDN": int(m) if m.isdigit() else m,
                    "Card No": masked_card,
                    "Bank Name": bank_name,
                    "EQV BDT ": eqv_bdt,
                    "Attempt to charge US$": charge_usd,
                    "Transaction Status": "Declined.",
                })

        # Save Corp Mail Excel
        CORP_MAIL_COLUMNS = [
            "MSISDN", "Master Account", "Company Name", "Card No", "Expiry", "BANK", "LIMIT",
            "IR CB ", " IR UB ", "TOTAL IR BILL ", "US $", "Card Status", "KAM", "ERM ", "TEAM_LEAD", "ERM Mail"
        ]
        df_corp = pd.DataFrame(corp_mail_rows, columns=CORP_MAIL_COLUMNS)
        with pd.ExcelWriter(REPORTS_DIR / corp_mail_xlsx_name, engine="openpyxl") as writer:
            df_corp.to_excel(writer, sheet_name="CORP", index=False)
        corp_mail_alias = f"Corp_Mail_{final_date_str}_{batch_seq}.xlsx"
        try:
            shutil.copy2(REPORTS_DIR / corp_mail_xlsx_name, REPORTS_DIR / corp_mail_alias)
        except Exception:
            pass

        # Save Ind Declined Excel
        IND_DECLINED_COLUMNS = [
            "MSISDN", "Card No", "Bank Name", "EQV BDT ", "Attempt to charge US$", "Transaction Status"
        ]
        df_ind = pd.DataFrame(ind_declined_rows, columns=IND_DECLINED_COLUMNS)
        with pd.ExcelWriter(REPORTS_DIR / ind_declined_xlsx_name, engine="openpyxl") as writer:
            df_ind.to_excel(writer, sheet_name="IND.", index=False)
        ind_declined_alias = f"Ind_Declined_{final_date_str}_{batch_seq}.xlsx"
        try:
            shutil.copy2(REPORTS_DIR / ind_declined_xlsx_name, REPORTS_DIR / ind_declined_alias)
        except Exception:
            pass

        # Copy Corp Mail & Ind Declined to ubill_test_data
        if ubill_test_dir.is_dir():
            try:
                shutil.copy2(REPORTS_DIR / corp_mail_xlsx_name, ubill_test_dir / corp_mail_xlsx_name)
                shutil.copy2(REPORTS_DIR / ind_declined_xlsx_name, ubill_test_dir / ind_declined_xlsx_name)
            except Exception:
                pass

        # 8. Update manifest with step2 metadata
        manifest["step2"] = {
            "generated_at": datetime.now().isoformat(),
            "date_str": final_date_str,
            "batch_seq": batch_seq,
            "approved_count": len(posting_rows),
            "declined_count": len(decline_rows),
            "corp_declined_count": len(corp_mail_rows),
            "ind_declined_count": len(ind_declined_rows),
            "total_settled": len(parsed_approved) + len(parsed_declined),
            "settlement_filename": settlement_filename or manifest.get("step2", {}).get("settlement_filename") or "EasyPay Settlement",
            "settlement_source_type": settlement_source_type or manifest.get("step2", {}).get("settlement_source_type") or "existing",
            "settlement_rows_loaded": len(raw_rows),
            "posting_xlsx": posting_xlsx_name,
            "posting_csv": posting_csv_name,
            "decline_sms_csv": decline_sms_csv_name,
            "decline_sms_xlsx": decline_sms_xlsx_name,
            "decline_display_xlsx": decline_display_xlsx_name,
            "corp_mail_xlsx": corp_mail_xlsx_name,
            "ind_declined_xlsx": ind_declined_xlsx_name,
        }
        self._save_manifest(manifest)

        return {
            "success": True,
            "date_str": final_date_str,
            "batch_seq": batch_seq,
            "approved_count": len(posting_rows),
            "declined_count": len(decline_rows),
            "corp_declined_count": len(corp_mail_rows),
            "ind_declined_count": len(ind_declined_rows),
            "total_settled": len(parsed_approved) + len(parsed_declined),
            "files": {
                "posting_xlsx": posting_xlsx_name,
                "posting_csv": posting_csv_name,
                "decline_sms_csv": decline_sms_csv_name,
                "decline_sms_xlsx": decline_sms_xlsx_name,
                "decline_display_xlsx": decline_display_xlsx_name,
                "corp_mail_xlsx": corp_mail_xlsx_name,
                "ind_declined_xlsx": ind_declined_xlsx_name,
            },
            "posting_sample": posting_rows[:15],
            "decline_sample": decline_rows[:15],
            "corp_mail_sample": corp_mail_rows[:15],
            "ind_declined_sample": ind_declined_rows[:15],
        }

    def _parse_settlement_text(self, text: str) -> List[Dict[str, Any]]:
        """Parse raw pasted table text (TSV/CSV/whitespace) from EasyPay portal."""
        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        if not lines:
            return []

        # Detect delimiter
        first_line = lines[0]
        delim = "\t" if "\t" in first_line else ("," if "," in first_line else None)

        rows: List[Dict[str, Any]] = []
        if delim:
            import csv, io
            reader = csv.reader(io.StringIO(text), delimiter=delim)
            raw_data = list(reader)
            if not raw_data:
                return []
            header = [c.strip() for c in raw_data[0]]
            has_stat_header = any("STAT" in h.upper() or "STATUS" in h.upper() for h in header)
            start_idx = 1 if has_stat_header else 0
            keys = header if has_stat_header else [f"col_{i}" for i in range(len(raw_data[0]))]

            for r in raw_data[start_idx:]:
                if not r or not any(c.strip() for c in r):
                    continue
                d = {keys[i]: r[i].strip() if i < len(r) else "" for i in range(len(keys))}
                rows.append(d)
        else:
            # Fallback regex whitespace parser
            for line in lines:
                parts = re.split(r"\s{2,}|\t", line)
                if len(parts) >= 2:
                    rows.append({f"col_{i}": parts[i].strip() for i in range(len(parts))})
        return rows

    def get_step2_status(self) -> Dict[str, Any]:
        """Return Step 2 execution state, counters, and file availability."""
        manifest = self.get_manifest()
        step2_meta = manifest.get("step2", {})
        has_run = bool(step2_meta and step2_meta.get("approved_count") is not None)
        settlement_fn = step2_meta.get("settlement_filename")
        if not settlement_fn:
            if (SOURCES_DIR / "step2_settlement.xlsx").exists() or (SOURCES_DIR / "step2_settlement.csv").exists():
                settlement_fn = "step2_settlement (Saved)"
            elif (SOURCES_DIR / "previous_deduction.xlsx").exists() or (SOURCES_DIR / "previous_deduction.csv").exists():
                settlement_fn = manifest.get("sources", {}).get("previous_deduction", {}).get("original_filename", "previous_deduction")

        return {
            "has_run": has_run,
            "meta": step2_meta,
            "settlement_filename": settlement_fn or "None",
            "settlement_rows": step2_meta.get("settlement_rows_loaded", step2_meta.get("total_settled", 0)),
            "files": {
                "posting_xlsx": bool(self.get_download_path("posting_xlsx")),
                "posting_csv": bool(self.get_download_path("posting_csv")),
                "decline_sms_csv": bool(self.get_download_path("decline_sms_csv")),
                "decline_sms_xlsx": bool(self.get_download_path("decline_sms_xlsx")),
                "corp_mail_xlsx": bool(self.get_download_path("corp_mail_xlsx")),
                "ind_declined_xlsx": bool(self.get_download_path("ind_declined_xlsx")),
            },
        }

    def get_step2_content(self, target: str = "posting", limit: int = 200) -> Dict[str, Any]:
        """Return preview rows and 1-click clipboard TSV string for Posting or Decline SMS."""
        target_lower = target.lower()
        if target_lower in ("posting", "rirsbill"):
            p = self.get_download_path("posting_xlsx") or self.get_download_path("posting_csv")
            if not p or not p.is_file():
                return {"columns": [], "rows": [], "tsv_text": "", "count": 0}
            df = self.read_dataframe(p)
            cols = list(df.columns)
            rows = df.head(limit).to_dict(orient="records")
            tsv_lines = ["\t".join(str(c) for c in cols)]
            for _, r in df.iterrows():
                tsv_lines.append("\t".join(str(r.get(c, "") if not pd.isna(r.get(c)) else "") for c in cols))
            return {
                "columns": cols,
                "rows": rows,
                "tsv_text": "\n".join(tsv_lines),
                "count": len(df),
            }
        elif target_lower in ("corp_mail", "corp", "corp_declined"):
            p = self.get_download_path("corp_mail_xlsx")
            if not p or not p.is_file():
                return {"columns": [], "rows": [], "tsv_text": "", "count": 0}
            df = self.read_dataframe(p)
            cols = list(df.columns)
            rows = df.head(limit).to_dict(orient="records")
            tsv_lines = ["\t".join(str(c) for c in cols)]
            for _, r in df.iterrows():
                tsv_lines.append("\t".join(str(r.get(c, "") if not pd.isna(r.get(c)) else "") for c in cols))
            return {
                "columns": cols,
                "rows": rows,
                "tsv_text": "\n".join(tsv_lines),
                "count": len(df),
            }
        elif target_lower in ("ind_declined", "ind", "ind_declined_list"):
            p = self.get_download_path("ind_declined_xlsx")
            if not p or not p.is_file():
                return {"columns": [], "rows": [], "tsv_text": "", "count": 0}
            df = self.read_dataframe(p)
            cols = list(df.columns)
            rows = df.head(limit).to_dict(orient="records")
            tsv_lines = ["\t".join(str(c) for c in cols)]
            for _, r in df.iterrows():
                tsv_lines.append("\t".join(str(r.get(c, "") if not pd.isna(r.get(c)) else "") for c in cols))
            return {
                "columns": cols,
                "rows": rows,
                "tsv_text": "\n".join(tsv_lines),
                "count": len(df),
            }
        else:
            p = self.get_download_path("decline_sms_xlsx") or self.get_download_path("decline_sms_csv")
            if not p or not p.is_file():
                return {"columns": [], "rows": [], "tsv_text": "", "count": 0}
            df = self.read_dataframe(p)
            cols = [re.sub(r"^\ufeff", "", str(c)).strip() for c in df.columns]
            df.columns = cols
            rows = df.head(limit).to_dict(orient="records")
            tsv_lines = ["\t".join(str(c) for c in cols)]
            for _, r in df.iterrows():
                m_val = str(r.get("MSISDN", "") or "").strip()
                msg_val = str(r.get("Message", "") or "").strip()
                tsv_lines.append(f"{m_val}\t{msg_val}")
            return {
                "columns": cols,
                "rows": rows,
                "tsv_text": "\n".join(tsv_lines),
                "count": len(df),
            }

    def get_download_path(self, target: str) -> Optional[Path]:
        """Resolve download path for reports and datasets."""
        target = target.lower()
        if target in ("easypay", "easypay_txt", "easypay-txt", "txt"):
            p = REPORTS_DIR / "Easy_Pay_Deduction.txt"
            return p if p.is_file() else None
        if target in ("easypay_csv", "easypay-csv", "csv"):
            p = REPORTS_DIR / "Easy_Pay_Deduction.csv"
            return p if p.is_file() else None
        if target == "database":
            p = DATABASE_DIR / "Database.xlsx"
            return p if p.is_file() else None
        if target in ("working", "working_file"):
            p = REPORTS_DIR / "Working_File.xlsx"
            return p if p.is_file() else None
        if target in ("posting_xlsx", "rirsbill_xlsx", "rirsbill", "posting"):
            manifest = self.get_manifest()
            step2_meta = manifest.get("step2", {})
            fn = step2_meta.get("posting_xlsx")
            if fn and (REPORTS_DIR / fn).is_file():
                return REPORTS_DIR / fn
            matches = sorted(REPORTS_DIR.glob("RIRSBILL*.xlsx"), key=os.path.getmtime, reverse=True)
            if matches:
                return matches[0]
            test_matches = sorted(Path("ubill_test_data").glob("RIRSBILL*.xlsx"), key=os.path.getmtime, reverse=True)
            if test_matches:
                return test_matches[0]
            return None

        if target in ("posting_csv", "rirsbill_csv"):
            manifest = self.get_manifest()
            step2_meta = manifest.get("step2", {})
            fn = step2_meta.get("posting_csv")
            if fn and (REPORTS_DIR / fn).is_file():
                return REPORTS_DIR / fn
            matches = sorted(REPORTS_DIR.glob("RIRSBILL*.csv"), key=os.path.getmtime, reverse=True)
            return matches[0] if matches else None

        if target in ("decline_sms_csv", "decline_csv", "decline_sms", "decline"):
            manifest = self.get_manifest()
            step2_meta = manifest.get("step2", {})
            fn = step2_meta.get("decline_sms_csv")
            if fn and (REPORTS_DIR / fn).is_file():
                return REPORTS_DIR / fn
            matches = sorted(REPORTS_DIR.glob("Decline_SMS*.csv"), key=os.path.getmtime, reverse=True)
            return matches[0] if matches else None

        if target in ("decline_sms_xlsx", "decline_xlsx", "decline_robi_airtel_xlsx"):
            manifest = self.get_manifest()
            step2_meta = manifest.get("step2", {})
            fn = step2_meta.get("decline_sms_xlsx")
            if fn and (REPORTS_DIR / fn).is_file():
                return REPORTS_DIR / fn
            matches = sorted(REPORTS_DIR.glob("Decline_SMS*.xlsx"), key=os.path.getmtime, reverse=True)
            if matches:
                return matches[0]
            declined_wb = sorted(REPORTS_DIR.glob("*Declined*.xlsx"), key=os.path.getmtime, reverse=True)
            return declined_wb[0] if declined_wb else None

        if target in ("corp_mail_xlsx", "corp_mail", "corp", "corp_declined"):
            manifest = self.get_manifest()
            step2_meta = manifest.get("step2", {})
            fn = step2_meta.get("corp_mail_xlsx")
            if fn and (REPORTS_DIR / fn).is_file():
                return REPORTS_DIR / fn
            matches = sorted(REPORTS_DIR.glob("Corp Mail*.xlsx"), key=os.path.getmtime, reverse=True)
            if matches:
                return matches[0]
            matches2 = sorted(REPORTS_DIR.glob("Corp_Mail*.xlsx"), key=os.path.getmtime, reverse=True)
            if matches2:
                return matches2[0]
            test_matches = sorted(Path("ubill_test_data").glob("Corp Mail*.xlsx"), key=os.path.getmtime, reverse=True)
            if test_matches:
                return test_matches[0]
            return None

        if target in ("ind_declined_xlsx", "ind_declined", "ind", "ind_declined_list"):
            manifest = self.get_manifest()
            step2_meta = manifest.get("step2", {})
            fn = step2_meta.get("ind_declined_xlsx")
            if fn and (REPORTS_DIR / fn).is_file():
                return REPORTS_DIR / fn
            matches = sorted(REPORTS_DIR.glob("Ind declined list*.xlsx"), key=os.path.getmtime, reverse=True)
            if matches:
                return matches[0]
            matches2 = sorted(REPORTS_DIR.glob("Ind_Declined*.xlsx"), key=os.path.getmtime, reverse=True)
            if matches2:
                return matches2[0]
            test_matches = sorted(Path("ubill_test_data").glob("Ind declined list*.xlsx"), key=os.path.getmtime, reverse=True)
            if test_matches:
                return test_matches[0]
            return None

        if target in ("dont_deduct", "dont_deduct_file"):
            p = REPORTS_DIR / "Dont_Deduct_File.xlsx"
            return p if p.is_file() else None
        if target in ("card_expiry", "card_expiry_file", "expiry"):
            p = REPORTS_DIR / "Card_Expiry_File.xlsx"
            return p if p.is_file() else None
        if target in ("unbill", "daily_unbill", "daily_unbill_file"):
            p_clean = REPORTS_DIR / "Daily_Unbill_File.xlsx"
            if p_clean.is_file():
                return p_clean
            manifest = self.get_manifest()
            um = manifest.get("sources", {}).get("unbill_file")
            if um and um.get("stored_filename"):
                p_src = SOURCES_DIR / um["stored_filename"]
                if p_src.is_file():
                    return p_src
            return None
        if target in ("consolidated", "master"):
            p = REPORTS_DIR / "Unbill_Consolidated_Report.xlsx"
            return p if p.is_file() else None
        if target == "template":
            p = TEMPLATES_DIR / "unbill_template.xlsx"
            return p if p.is_file() else None

        manifest = self.get_manifest()
        slot_meta = manifest.get("sources", {}).get(target)
        if slot_meta and slot_meta.get("stored_filename"):
            p = SOURCES_DIR / slot_meta["stored_filename"]
            return p if p.is_file() else None
        return None
