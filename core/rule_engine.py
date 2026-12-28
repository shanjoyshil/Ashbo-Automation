"""
Dynamic Rule Engine and Report Configurator.

Allows operations users to define, modify, test, and execute custom filtering
and transformation rules for telecom operational reports without touching code.

Persists rules in data/report_rules.json.
"""

import os
import re
import json
import zipfile
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union
import pandas as pd

from core.config import DATA_DIR
from core.storage import atomic_write_json
from core.rule_evaluator import (
    normalize_msisdn_variants,
    extract_filter_msisdns,
    filter_dataframe_by_msisdns,
    match_template_and_report,
)
from core.report_generators import (
    _load_dataframe,
    format_display_value,
    prepare_numeric_dataframe,
    write_styled_excel,
)

logger = logging.getLogger(__name__)

RULES_FILE = DATA_DIR / "report_rules.json"
OUTPUT_DIR = DATA_DIR / "generated_reports"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def get_rule_source_slots(rule: Dict[str, Any]) -> List[str]:
    """Return deduplicated non-empty source slot keys for a rule (backwards-compatible)."""
    slots: List[str] = []
    raw_slots = rule.get("source_slots")
    if isinstance(raw_slots, str):
        raw_slots = [s.strip() for s in raw_slots.split(",") if s.strip()]
    if isinstance(raw_slots, (list, tuple)):
        for s in raw_slots:
            sk = str(s or "").strip()
            if sk and sk not in slots:
                slots.append(sk)
    primary = str(rule.get("source_slot") or "").strip()
    if primary and primary not in slots:
        if not slots:
            slots.append(primary)
    if not slots:
        slots.append("prebar")
    return slots

# Supported Filter Operators
OPERATORS = [
    {"key": "equals", "label": "Equals (=)", "needs_value": True},
    {"key": "not_equals", "label": "Not Equals (≠)", "needs_value": True},
    {"key": "contains", "label": "Contains", "needs_value": True},
    {"key": "not_contains", "label": "Does Not Contain", "needs_value": True},
    {"key": "starts_with", "label": "Starts With", "needs_value": True},
    {"key": "ends_with", "label": "Ends With", "needs_value": True},
    {"key": "not_ends_with", "label": "Does Not End With", "needs_value": True},
    {"key": "greater_than", "label": "Greater Than (>)", "needs_value": True},
    {"key": "greater_equal", "label": "Greater Than or Equal (≥)", "needs_value": True},
    {"key": "less_than", "label": "Less Than (<)", "needs_value": True},
    {"key": "less_equal", "label": "Less Than or Equal (≤)", "needs_value": True},
    {"key": "is_null", "label": "Is Null / Empty", "needs_value": False},
    {"key": "is_not_null", "label": "Is Not Null / Not Empty", "needs_value": False},
    {"key": "in_list", "label": "In List (comma separated)", "needs_value": True},
    {"key": "not_in_list", "label": "Not In List (comma separated)", "needs_value": True},
]

# Default seed rules covering all operational telecom reports
DEFAULT_RULES = [
    # 1. Prebar Reports
    {
        "id": "prebar_null_to_ind",
        "title": "Taxing_Type_Class_Change — Null to IND",
        "description": "Extracts records where customer type is Null and formats for CPS Taxing Class Change (MSISDN with 880 prefix, Robi Standard CPS, Individual).",
        "category": "Prebar Reports",
        "source_slot": "prebar",
        "output_filename_prefix": "Taxing_Type_Class_Change_Null_to_IND",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "is_null", "value": ""}
        ],
        "output_columns_mode": "select",
        "selected_columns": ["MSISDN", "TAXING Model", "Account SUB Type", "Customer Class"],
        "custom_columns": [
            {"name": "TAXING Model", "value": "Robi Standard CPS"},
            {"name": "Account SUB Type", "value": "Individual"},
            {"name": "Customer Class", "value": "Individual"}
        ],
        "format_msisdn_880": True,
        "is_active": True,
        "badge": "From Prebar",
        "frequency": "Daily",
        "icon": "fa-file-code"
    },
    {
        "id": "prebar_null_account",
        "title": "Pre Bar Report of Null Account",
        "description": "Extracts all records where customer type is Null while keeping all original columns intact.",
        "category": "Prebar Reports",
        "source_slot": "prebar",
        "output_filename_prefix": "Pre_Bar_Report_of_Null_Account",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "is_null", "value": ""}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "From Prebar",
        "frequency": "Daily",
        "icon": "fa-file-circle-exclamation"
    },
    {
        "id": "prebar_billcycle",
        "title": "Pre Bar Report of Individual account are BillCycle",
        "description": "Extracts records where customer type is Individual and credit class is BillCycle.",
        "category": "Prebar Reports",
        "source_slot": "prebar",
        "output_filename_prefix": "Pre_Bar_Report_of_Individual_account_are_BillCycle",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "equals", "value": "Individual"},
            {"column": "credit_class", "operator": "equals", "value": "billcycle"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "From Prebar",
        "frequency": "Daily",
        "icon": "fa-calendar-check"
    },

    # 2. Credit Limit Enhancement Reports
    {
        "id": "enhancement_daily_activation_ind",
        "title": "Daily Activation Report of Individual A/C",
        "description": "CUSTOMER_TYPE is Individual, NEW_LIMIT > 200, and ACCT_CODE does not end with .IR.",
        "category": "Enhancement Reports",
        "source_slot": "credit_limit_enhancement",
        "output_filename_prefix": "Daily_Activation_Report_of_Individual_AC",
        "filters_logic": "AND",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Individual"},
            {"column": "NEW_LIMIT", "operator": "greater_than", "value": "200"},
            {"column": "ACCT_CODE", "operator": "not_ends_with", "value": ".IR"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "From Enhancement",
        "frequency": "Daily",
        "icon": "fa-user-check"
    },
    {
        "id": "enhancement_corporate_ind",
        "title": "Credit limit enhancement Corporate Individual A/C",
        "description": "CUSTOMER_TYPE is Corporate Individual and NEW_LIMIT > 5000.",
        "category": "Enhancement Reports",
        "source_slot": "credit_limit_enhancement",
        "output_filename_prefix": "Credit_limit_enhancement_Corporate_Individual_AC",
        "filters_logic": "AND",
        "filters": [
            {"column": "CUSTOMER_TYPE", "operator": "equals", "value": "Corporate Individual"},
            {"column": "NEW_LIMIT", "operator": "greater_than", "value": "5000"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "From Enhancement",
        "frequency": "Daily",
        "icon": "fa-building-columns"
    },

    # 3. Welcome Call Report
    {
        "id": "welcome_call_corporate",
        "title": "Daily activation report of corporate A/C",
        "description": "customer_type is Corporate Individual, credit_limit > 300, and STATUS is Active.",
        "category": "Welcome Call",
        "source_slot": "welcome_call",
        "output_filename_prefix": "Daily_activation_report_of_corporate_AC",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "equals", "value": "Corporate Individual"},
            {"column": "credit_limit", "operator": "greater_than", "value": "300"},
            {"column": "STATUS", "operator": "equals", "value": "Active"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "From Welcome Call",
        "frequency": "Daily",
        "icon": "fa-phone-volume"
    },

    # 4. Dunning Class Audit Reports (10 Standard Checks)
    {
        "id": "dunning_master_account_ind",
        "title": "Dunning Audit: Master A/C on Individual",
        "description": "Individual connections incorrectly configured with a master account number.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Master_Account_Individual",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "equals", "value": "Individual"},
            {"column": "master_account", "operator": "is_not_null", "value": ""}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-triangle-exclamation"
    },
    {
        "id": "dunning_corp_tagged_ind",
        "title": "Dunning Audit: Corporate Tagged as Individual",
        "description": "Corporate lines incorrectly assigned an individual customer classification.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_corporate",
        "output_filename_prefix": "Dunning_Corporate_Tagged_Individual",
        "filters_logic": "AND",
        "filters": [
            {"column": "customer_type", "operator": "equals", "value": "Individual"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-id-card-clip"
    },
    {
        "id": "dunning_without_dunning_class",
        "title": "Dunning Audit: Without Dunning Class",
        "description": "Individual subscriber connections missing an assigned dunning class.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Without_Dunning_Class",
        "filters_logic": "AND",
        "filters": [
            {"column": "dunning_class", "operator": "is_null", "value": ""}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-circle-xmark"
    },
    {
        "id": "dunning_incorrect_dunning_class",
        "title": "Dunning Audit: Incorrect Class (Must be 90 days)",
        "description": "Individual connections where dunning class is not configured as 90 days.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Incorrect_Class_Not_90_Days",
        "filters_logic": "AND",
        "filters": [
            {"column": "dunning_class", "operator": "not_contains", "value": "90"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-clock-rotate-left"
    },
    {
        "id": "dunning_paper_bill_ind",
        "title": "Dunning Audit: Paper Bill on Individual",
        "description": "Individual connections billed via paper bill instead of mandated e-bill.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Paper_Bill_On_Individual",
        "filters_logic": "AND",
        "filters": [
            {"column": "bill_medium", "operator": "not_contains", "value": "e-bill"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-envelope-open-text"
    },
    {
        "id": "dunning_staff_billcycle_ind",
        "title": "Dunning Audit: G4 Staff Cycle on Retail",
        "description": "Standard retail accounts incorrectly assigned the G4 staff billing cycle.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Staff_Cycle_G4_On_Retail",
        "filters_logic": "AND",
        "filters": [
            {"column": "billing_cycle", "operator": "equals", "value": "G4"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-user-gear"
    },
    {
        "id": "dunning_auto_debit_discount",
        "title": "Dunning Audit: 5% Auto-Debit Discount",
        "description": "Accounts receiving 5% auto-debit discount without qualifying payment criteria.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Incorrect_Auto_Debit_Discount",
        "filters_logic": "AND",
        "filters": [
            {"column": "discount_type", "operator": "contains", "value": "5%"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-percent"
    },
    {
        "id": "dunning_auto_bills_pay",
        "title": "Dunning Audit: Auto Debit / Bills Pay Class",
        "description": "Accounts tagged with auto debit payment class lacking active gateway credentials.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Incorrect_Auto_Bills_Pay_Class",
        "filters_logic": "AND",
        "filters": [
            {"column": "payment_type", "operator": "contains", "value": "auto"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-credit-card"
    },
    {
        "id": "dunning_policy_mismatch",
        "title": "Dunning Audit: Credit Policy & Dunning Mismatch",
        "description": "Inconsistencies between configured credit limit policy and dunning escalation.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_Credit_Policy_Mismatch",
        "filters_logic": "AND",
        "filters": [
            {"column": "policy_status", "operator": "contains", "value": "mismatch"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-scale-unbalanced"
    },
    {
        "id": "dunning_no_barring_facility",
        "title": "Dunning Audit: No Barring Facility on Retail",
        "description": "Standard retail lines granted permanent no-barring facility.",
        "category": "Dunning Class Audits",
        "source_slot": "dunning_class_individual",
        "output_filename_prefix": "Dunning_No_Barring_Facility_Retail",
        "filters_logic": "AND",
        "filters": [
            {"column": "barring_facility", "operator": "contains", "value": "no-bar"}
        ],
        "output_columns_mode": "all",
        "selected_columns": [],
        "custom_columns": [],
        "is_active": True,
        "badge": "Audit Check",
        "frequency": "Daily",
        "icon": "fa-shield-halved"
    }
]


# Pure MSISDN filtering & template matching helpers are in core.rule_evaluator
# and re-exported above for backward compatibility.

class RuleEngineManager:
    """Manages the persistence, customization, and execution of dynamic report rules."""

    def __init__(self, rules_path: Path = RULES_FILE):
        self.rules_path = rules_path
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        """Create storage directory and seed default rules if missing."""
        self.rules_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.rules_path.exists():
            self.save_all_rules(DEFAULT_RULES)

    def load_rules(self) -> List[Dict[str, Any]]:
        """Load all configured report rules."""
        try:
            with open(self.rules_path, "r", encoding="utf-8") as f:
                rules = json.load(f)
                return rules if isinstance(rules, list) else DEFAULT_RULES
        except Exception as e:
            logger.error(f"Error reading rules from {self.rules_path}: {e}")
            return list(DEFAULT_RULES)

    def save_all_rules(self, rules: List[Dict[str, Any]]) -> None:
        """Persist entire rules list to JSON."""
        atomic_write_json(self.rules_path, rules, indent=2, ensure_ascii=False)

    def get_rule(self, rule_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a specific rule by its unique ID."""
        rules = self.load_rules()
        for r in rules:
            if r.get("id") == rule_id:
                return r
        return None

    def upsert_rule(self, rule_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update a report rule."""
        rules = self.load_rules()
        rule_id = str(rule_data.get("id") or "").strip()
        if not rule_id:
            # Generate slug from title
            raw_title = str(rule_data.get("title") or "custom_report")
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", raw_title).strip("_").lower()
            rule_id = f"{slug}_{datetime.now().strftime('%M%S')}"
            rule_data["id"] = rule_id

        # Clean fields
        rule_data["title"] = str(rule_data.get("title") or "Untitled Report").strip()
        rule_data["category"] = str(rule_data.get("category") or "Custom Reports").strip()
        cleaned_slots = get_rule_source_slots(rule_data)
        rule_data["source_slots"] = cleaned_slots
        rule_data["source_slot"] = cleaned_slots[0]
        rule_data["output_filename_prefix"] = str(
            rule_data.get("output_filename_prefix") or rule_id
        ).strip()
        rule_data["filters_logic"] = str(rule_data.get("filters_logic") or "AND").upper()
        raw_filters = rule_data.get("filters") or []
        cleaned_filters = []
        for f in raw_filters:
            col = str(f.get("column") or "").strip()
            if not col:
                continue
            op = str(f.get("operator") or "equals").strip().lower()
            val = str(f.get("value") or "").strip()
            conn = str(f.get("conjunction") or rule_data["filters_logic"]).strip().upper()
            if conn not in ("AND", "OR"):
                conn = "AND"
            gid = f.get("group", 1)
            try:
                gid = int(gid)
            except (ValueError, TypeError):
                gid = 1
            entry = {
                "column": col,
                "operator": op,
                "value": val,
                "conjunction": conn,
                "group": gid,
            }
            slot_scope = str(f.get("slot") or "").strip()
            if slot_scope and slot_scope.lower() != "all":
                entry["slot"] = slot_scope
            cleaned_filters.append(entry)
        rule_data["filters"] = cleaned_filters
        rule_data["output_columns_mode"] = str(rule_data.get("output_columns_mode") or "all").lower()
        rule_data["selected_columns"] = rule_data.get("selected_columns") or []
        rule_data["custom_columns"] = rule_data.get("custom_columns") or []
        rule_data["format_msisdn_880"] = bool(rule_data.get("format_msisdn_880", False))
        rule_data["is_active"] = bool(rule_data.get("is_active", True))
        rule_data["icon"] = str(rule_data.get("icon") or "fa-file-lines")
        rule_data["badge"] = str(rule_data.get("badge") or "Custom Rule")
        rule_data["frequency"] = str(rule_data.get("frequency") or "On Demand")

        found_index = -1
        for idx, existing in enumerate(rules):
            if existing.get("id") == rule_id:
                found_index = idx
                break

        if found_index >= 0:
            rules[found_index] = rule_data
        else:
            rules.append(rule_data)

        self.save_all_rules(rules)
        return rule_data

    def delete_rule(self, rule_id: str) -> bool:
        """Remove a rule by ID."""
        rules = self.load_rules()
        initial_len = len(rules)
        rules = [r for r in rules if r.get("id") != rule_id]
        if len(rules) < initial_len:
            self.save_all_rules(rules)
            return True
        return False

    def duplicate_rule(self, rule_id: str, new_title: Optional[str] = None) -> Dict[str, Any]:
        """Duplicate an existing report rule with a new unique ID and title."""
        original = self.get_rule(rule_id)
        if not original:
            raise ValueError(f"Rule '{rule_id}' not found.")

        import uuid
        base_id = re.sub(r"_[0-9a-f]{6,}$", "", rule_id)
        short_id = uuid.uuid4().hex[:6]
        new_id = f"{base_id}_copy_{short_id}"

        new_rule = json.loads(json.dumps(original))
        new_rule["id"] = new_id
        new_rule["title"] = new_title or f"Copy of {original.get('title', rule_id)}"
        new_rule["is_system_default"] = False
        new_rule["created_at"] = datetime.now().isoformat()

        return self.upsert_rule(new_rule)

    def reset_to_defaults(self) -> None:
        """Reset all rules back to the system defaults."""
        self.save_all_rules(DEFAULT_RULES)

    # =========================================================================
    # RULE EVALUATION & EXECUTION
    # =========================================================================

    def _find_column_in_df(self, df: pd.DataFrame, target_name: str) -> Optional[str]:
        """Find the matching column in dataframe with case-insensitivity, normalization, and alias matching."""
        target_norm = str(target_name).strip().lower()
        # 1. Exact match (case insensitive)
        for col in df.columns:
            if str(col).strip().lower() == target_norm:
                return str(col)

        # 2. Normalized match (without non-alphanumeric chars)
        clean_target = re.sub(r'[^a-z0-9]', '', target_norm)
        for col in df.columns:
            clean_col = re.sub(r'[^a-z0-9]', '', str(col).strip().lower())
            if clean_col == clean_target:
                return str(col)

        # 3. Common telecom aliases
        synonyms = {
            "master_account": ["master_acct_code", "master_acct", "master_code", "parent_acct"],
            "master_acct_code": ["master_account", "master_acct", "master_code"],
            "customer_type": ["cust_type", "customer_class", "customertype"],
            "dunning_class": ["dunning_schedule", "dunn_class", "dunning"],
            "bill_medium": ["bill_delivery_mode", "medium", "billing_medium"],
            "billing_cycle": ["billcycle", "bill_cycle", "cycle"],
            "billcycle": ["billing_cycle", "bill_cycle", "cycle"],
            "credit_limit": ["total_credit_limit", "new_limit", "creditlimit"],
            "acct_cur_balance": ["current_balance", "balance", "cur_balance", "acct_balance"],
            "discount_type": ["discount", "auto_debit_discount"],
            "payment_type": ["auto_debit", "auto_bills_pay", "auto_pay"],
            "barring_facility": ["no_barring", "barring", "facility"],
            "status": ["sub_status", "subscriber_status", "substatus", "line_status"],
            "sub_status": ["status", "subscriber_status", "substatus", "line_status"],
        }
        for syn in synonyms.get(target_norm, []):
            for col in df.columns:
                if str(col).strip().lower() == syn:
                    return str(col)
            # Try normalized synonym
            clean_syn = re.sub(r'[^a-z0-9]', '', syn)
            for col in df.columns:
                if re.sub(r'[^a-z0-9]', '', str(col).strip().lower()) == clean_syn:
                    return str(col)

        return None

    def apply_filters(self, df: pd.DataFrame, rule: Dict[str, Any]) -> pd.DataFrame:
        """
        Apply dynamic filter criteria supporting advanced boolean relations:
        - Per-condition connectors (e.g. A AND B OR C OR D)
        - Grouped expressions: (A OR B) AND (C OR D)
        - Standard boolean precedence where AND clauses are evaluated first and combined with OR.
        """
        filters = rule.get("filters") or []
        if not filters:
            return df.copy()

        default_logic = str(rule.get("filters_logic", "AND")).upper()
        if default_logic not in ("AND", "OR"):
            default_logic = "AND"

        cond_items = []
        for idx, cond in enumerate(filters):
            col_name = cond.get("column", "").strip()
            operator = cond.get("operator", "equals").strip().lower()
            val = str(cond.get("value", "")).strip()
            conn = str(cond.get("conjunction", default_logic)).upper()
            if conn not in ("AND", "OR"):
                conn = default_logic
            gid = cond.get("group", 1)
            try:
                gid = int(gid)
            except (ValueError, TypeError):
                gid = 1

            actual_col = self._find_column_in_df(df, col_name)
            if actual_col is None:
                # Column does not exist in file: if operator is is_null, it matches all rows; else matches none
                if operator == "is_null":
                    cond_mask = pd.Series(True, index=df.index)
                elif operator == "is_not_null":
                    cond_mask = pd.Series(False, index=df.index)
                else:
                    cond_mask = pd.Series(False, index=df.index)
            else:
                series = df[actual_col]
                cond_mask = self._eval_condition(series, operator, val)

            cond_items.append({
                "mask": cond_mask,
                "conjunction": conn if idx > 0 else "AND",
                "group": gid,
            })

        if not cond_items:
            return df.copy()

        # Group items by group_id if multi-group is present
        unique_groups = []
        for it in cond_items:
            if it["group"] not in unique_groups:
                unique_groups.append(it["group"])

        if len(unique_groups) > 1:
            group_results = []
            group_connectors = []
            for g_idx, gid in enumerate(unique_groups):
                g_items = [it for it in cond_items if it["group"] == gid]
                g_mask = self._eval_dnf_clause(g_items)
                group_results.append(g_mask)
                group_connectors.append(g_items[0]["conjunction"] if g_idx > 0 else "AND")

            final_mask = self._combine_masks_dnf(group_results, group_connectors)
        else:
            final_mask = self._eval_dnf_clause(cond_items)

        return df[final_mask].copy()

    def _eval_dnf_clause(self, items: List[Dict[str, Any]]) -> pd.Series:
        """Evaluate a sequence of condition masks with AND/OR connectors using standard boolean precedence."""
        if not items:
            return pd.Series(True)
        if len(items) == 1:
            return items[0]["mask"]

        blocks = [[items[0]["mask"]]]
        for i in range(1, len(items)):
            conn = items[i]["conjunction"]
            if conn == "AND":
                blocks[-1].append(items[i]["mask"])
            else:
                blocks.append([items[i]["mask"]])

        block_masks = []
        for b in blocks:
            res = b[0]
            for m in b[1:]:
                res = res & m
            block_masks.append(res)

        final_mask = block_masks[0]
        for bm in block_masks[1:]:
            final_mask = final_mask | bm

        return final_mask

    def _combine_masks_dnf(self, masks: List[pd.Series], connectors: List[str]) -> pd.Series:
        """Combine evaluated group masks using DNF."""
        if not masks:
            return pd.Series(True)
        if len(masks) == 1:
            return masks[0]

        blocks = [[masks[0]]]
        for i in range(1, len(masks)):
            conn = connectors[i]
            if conn == "AND":
                blocks[-1].append(masks[i])
            else:
                blocks.append([masks[i]])

        block_masks = []
        for b in blocks:
            res = b[0]
            for m in b[1:]:
                res = res & m
            block_masks.append(res)

        final_mask = block_masks[0]
        for bm in block_masks[1:]:
            final_mask = final_mask | bm

        return final_mask

    def _eval_condition(self, series: pd.Series, operator: str, val: str) -> pd.Series:
        """Evaluate a single column condition and return boolean Series mask."""
        # 1. Null checks
        is_null_mask = (
            series.isna()
            | series.astype(str).str.strip().str.lower().isin(["null", "nan", "none", ""])
        )
        if operator in ("is_null", "is_empty"):
            return is_null_mask
        elif operator in ("is_not_null", "is_not_empty"):
            return ~is_null_mask

        # For comparison operators on non-null values
        str_series = series.astype(str).str.strip()

        if operator in ("equals", "=="):
            # Check numeric comparison first if both can be float
            try:
                num_val = float(val)
                num_series = pd.to_numeric(series, errors="coerce")
                return (num_series == num_val) & ~series.isna()
            except ValueError:
                return str_series.str.lower() == val.lower()

        elif operator in ("not_equals", "!="):
            try:
                num_val = float(val)
                num_series = pd.to_numeric(series, errors="coerce")
                return (num_series != num_val) | series.isna()
            except ValueError:
                return str_series.str.lower() != val.lower()

        elif operator == "contains":
            return str_series.str.contains(re.escape(val), case=False, na=False)

        elif operator == "not_contains":
            return ~str_series.str.contains(re.escape(val), case=False, na=False)

        elif operator == "starts_with":
            return str_series.str.lower().str.startswith(val.lower())

        elif operator == "ends_with":
            return str_series.str.lower().str.endswith(val.lower())

        elif operator == "not_ends_with":
            return ~str_series.str.lower().str.endswith(val.lower())

        elif operator in ("greater_than", ">"):
            num_val = float(val)
            num_series = pd.to_numeric(series, errors="coerce")
            return (num_series > num_val) & ~num_series.isna()

        elif operator in ("greater_equal", "greater_than_or_equal", ">="):
            num_val = float(val)
            num_series = pd.to_numeric(series, errors="coerce")
            return (num_series >= num_val) & ~num_series.isna()

        elif operator in ("less_than", "<"):
            num_val = float(val)
            num_series = pd.to_numeric(series, errors="coerce")
            return (num_series < num_val) & ~num_series.isna()

        elif operator in ("less_equal", "less_than_or_equal", "<="):
            num_val = float(val)
            num_series = pd.to_numeric(series, errors="coerce")
            return (num_series <= num_val) & ~num_series.isna()

        elif operator == "in_list":
            items = [item.strip().lower() for item in val.split(",") if item.strip()]
            return str_series.str.lower().isin(items)

        elif operator == "not_in_list":
            items = [item.strip().lower() for item in val.split(",") if item.strip()]
            return ~str_series.str.lower().isin(items)

        # Fallback to True if unknown operator
        return pd.Series(True, index=series.index)

    def apply_transformations(self, df: pd.DataFrame, rule: Dict[str, Any]) -> pd.DataFrame:
        """Apply MSISDN 880 prefixing, custom columns injection, and column selection to the filtered dataframe."""
        res = df.copy()

        # 0. Optional MSISDN 880 prefix formatting (e.g. 1810127491 -> 8801810127491)
        if rule.get("format_msisdn_880"):
            msisdn_col = (
                self._find_column_in_df(res, "MSISDN")
                or self._find_column_in_df(res, "mobile")
                or self._find_column_in_df(res, "phone_number")
            )
            if msisdn_col:
                from core.report_generators import _safe_msisdn
                formatted_msisdns = res[msisdn_col].apply(_safe_msisdn)
                valid_mask = formatted_msisdns != ""
                res = res[valid_mask].copy()
                res[msisdn_col] = formatted_msisdns[valid_mask]

        # 1. Custom / Constant columns (e.g. TAXING Model = Robi Standard CPS)
        custom_cols = rule.get("custom_columns") or []
        for cc in custom_cols:
            col_name = str(cc.get("name") or "").strip()
            col_val = cc.get("value", "")
            if col_name:
                res[col_name] = col_val

        # 2. Column selection
        mode = str(rule.get("output_columns_mode", "all")).lower()
        if mode == "select":
            selected = rule.get("selected_columns") or []
            if isinstance(selected, str):
                selected = [c.strip() for c in selected.split(",") if c.strip()]
            # Find matching actual columns
            valid_cols = []
            for sc in selected:
                match = self._find_column_in_df(res, sc)
                if match:
                    valid_cols.append(match)
                elif sc in res.columns:
                    valid_cols.append(sc)
            if valid_cols:
                res = res[valid_cols]

        # 3. Column mappings / renaming
        col_mappings = rule.get("column_mappings") or {}
        if col_mappings and isinstance(col_mappings, dict):
            rename_dict = {}
            for src_col, target_col in col_mappings.items():
                if target_col and str(target_col).strip():
                    match = self._find_column_in_df(res, src_col)
                    if match:
                        rename_dict[match] = str(target_col).strip()
                    elif src_col in res.columns:
                        rename_dict[src_col] = str(target_col).strip()
            if rename_dict:
                res = res.rename(columns=rename_dict)

        return res

    def format_and_save(
        self,
        df: pd.DataFrame,
        output_path: Path,
        sheet_name: str = "Report",
        export_format: str = "auto",
    ) -> Path:
        """
        Export dataframe to Excel (.xlsx), CSV (.csv), or Zipped CSV (.zip).
        Automatically prioritizes high-speed CSV for datasets over 100,000 rows
        to ensure instantaneous downloads without Excel DOM timeouts.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fmt = str(export_format or "auto").lower().strip()

        if fmt == "auto":
            ext = output_path.suffix.lower()
            if ext == ".csv":
                fmt = "csv"
            elif ext == ".zip":
                fmt = "zip"
            elif len(df) > 100_000:
                # 10 Lakh / large data optimization: auto-use CSV so user doesn't wait 10 mins
                fmt = "csv"
            else:
                fmt = "xlsx"

        if fmt in ("csv", "zip"):
            # Vectorized cleanup of float integer columns (e.g. 200.0 -> 200) for clean exports
            out_df = df.copy()
            for col in out_df.columns:
                if pd.api.types.is_float_dtype(out_df[col]):
                    non_na = out_df[col].dropna()
                    if not non_na.empty and bool(((non_na % 1) == 0).all()) and float(non_na.abs().max()) < 10**15:
                        out_df[col] = out_df[col].astype("Int64")

            if fmt == "csv":
                target_path = output_path.with_suffix(".csv")
                out_df.to_csv(str(target_path), index=False, encoding="utf-8-sig")
                return target_path

            target_path = output_path.with_suffix(".zip")
            csv_name = target_path.stem + ".csv"
            out_df.to_csv(
                str(target_path),
                index=False,
                compression=dict(method="zip", archive_name=csv_name),
                encoding="utf-8-sig",
            )
            return target_path

        # xlsx
        target_path = output_path.with_suffix(".xlsx")
        if len(df) > 100_000:
            # If explicitly asked for xlsx but rows > 100k, writing XML creates 1.6M+ objects
            # Writing as utf-8-sig CSV opens directly in Microsoft Excel with 1 click
            target_path = output_path.with_suffix(".csv")
            df.to_csv(str(target_path), index=False, encoding="utf-8-sig")
            return target_path

        write_styled_excel(df, target_path, sheet_name=sheet_name)
        return target_path

    def format_and_save_excel(
        self, df: pd.DataFrame, output_path: Path, sheet_name: str = "Report"
    ) -> None:
        """Export styled Excel sheet (backward compatibility wrapper)."""
        self.format_and_save(df, output_path, sheet_name=sheet_name, export_format="xlsx")

    def _filter_and_transform_source(
        self,
        rule: Dict[str, Any],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
    ) -> Tuple[int, pd.DataFrame]:
        """
        Load source dataframe(s), evaluate global and/or per-slot filters,
        and apply output transformations. Returns (total_input_rows, transformed_df).
        """
        if isinstance(source_path, dict):
            all_filters = rule.get("filters") or []
            has_slot_scoped = any(
                str(f.get("slot") or "").strip() not in ("", "all")
                for f in all_filters
            )
            if not has_slot_scoped:
                flat_paths = [p for paths in source_path.values() for p in paths]
                df = _load_dataframe(flat_paths)
                filtered = self.apply_filters(df, rule)
                return len(df), self.apply_transformations(filtered, rule)

            total_input = 0
            matched_parts: List[pd.DataFrame] = []
            for sk, sk_paths in source_path.items():
                if not sk_paths:
                    continue
                df_sk = _load_dataframe(sk_paths)
                total_input += len(df_sk)
                sk_filters = [
                    f for f in all_filters
                    if str(f.get("slot") or "").strip() in ("", "all", sk)
                ]
                if not all_filters:
                    matched_parts.append(df_sk)
                elif not sk_filters:
                    # Slot has no rules assigned while other slots have scoped rules
                    matched_parts.append(df_sk.iloc[0:0])
                else:
                    matched_parts.append(
                        self.apply_filters(df_sk, {**rule, "filters": sk_filters})
                    )
            filtered = (
                pd.concat(matched_parts, ignore_index=True)
                if matched_parts
                else pd.DataFrame()
            )
            return total_input, self.apply_transformations(filtered, rule)

        df = _load_dataframe(source_path)
        filtered = self.apply_filters(df, rule)
        return len(df), self.apply_transformations(filtered, rule)

    def execute_rule(
        self,
        rule_id_or_data: Union[str, Dict[str, Any]],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
        output_path: Path,
        export_format: str = "auto",
        override_columns: Optional[List[str]] = None,
        msisdn_filter: Optional[Set[str]] = None,
        chunk_size: Optional[int] = None,
        return_parts: bool = False,
        template_df: Optional[pd.DataFrame] = None,
        template_key: Optional[str] = None,
        report_key: Optional[str] = None,
        template_mode: str = "filter_only",
        merge_columns: Optional[List[str]] = None,
        extra_filters: Optional[List[Dict[str, Any]]] = None,
        custom_columns: Optional[List[Dict[str, str]]] = None,
        format_msisdn_880: Optional[bool] = None,
        connect_database: bool = False,
        database_filter_mode: str = "all",
    ) -> Union[Tuple[int, Path], Tuple[int, Path, List[Dict[str, Any]]]]:
        """
        Execute a rule against source file(s), write output, and return (row_count, actual_output_path)
        or (row_count, actual_output_path, parts_info) if return_parts=True.
        Supports:
          - override_columns (select specific columns)
          - msisdn_filter (custom MSISDN list)
          - template_df matching & VLOOKUP merging
          - extra_filters (ad-hoc runtime filters)
          - part-by-part chunking & zip packaging
        """
        rule = (
            self.get_rule(rule_id_or_data)
            if isinstance(rule_id_or_data, str)
            else rule_id_or_data
        )
        if not rule:
            raise ValueError(f"Rule '{rule_id_or_data}' not found.")

        rule_to_run = dict(rule)
        if override_columns is not None:
            rule_to_run["output_columns_mode"] = "all"
        if format_msisdn_880 is not None:
            rule_to_run["format_msisdn_880"] = bool(format_msisdn_880)

        _, transformed = self._filter_and_transform_source(rule_to_run, source_path)

        # 1. Apply Extra Ad-hoc Filters if passed from UI
        if extra_filters:
            transformed = self.apply_filters(transformed, {"filters": extra_filters, "filters_logic": "AND"})

        # 2. Apply MSISDN filter if requested
        if msisdn_filter:
            transformed = filter_dataframe_by_msisdns(transformed, msisdn_filter)

        # 3. Apply Custom Excel Template Matching / VLOOKUP if provided
        if template_df is not None and not template_df.empty:
            transformed = match_template_and_report(
                template_df=template_df,
                report_df=transformed,
                template_key=template_key,
                report_key=report_key,
                mode=template_mode,
                merge_columns=merge_columns,
            )

        # 3.2. Connect to Central Database (VLOOKUP & Data Enrichment)
        if connect_database:
            try:
                from processes.ir_unbill.service import IRUnbillService, _format_msisdn
                db_df = IRUnbillService().get_database_df()
                if db_df is not None and not db_df.empty:
                    m_col = (
                        self._find_column_in_df(transformed, "MSISDN")
                        or self._find_column_in_df(transformed, "mobile")
                        or self._find_column_in_df(transformed, "phone_number")
                    )
                    if m_col:
                        transformed["_db_match_key"] = transformed[m_col].apply(_format_msisdn)
                        db_clean = db_df.copy()
                        db_clean["_db_match_key"] = db_clean["MSISDN"].apply(_format_msisdn)
                        db_clean = db_clean.drop_duplicates(subset=["_db_match_key"])

                        cols_map = {
                            "Master Account": "DB_Master_Account",
                            "Company Name": "DB_Company_Name",
                            "Account Number": "DB_Account_Number",
                            "Card No": "DB_Card_No",
                            "Expiry": "DB_Card_Expiry",
                            "BANK": "DB_Bank",
                            "Brand": "DB_Source_Brand",
                        }
                        keep_cols = ["_db_match_key"] + [c for c in cols_map.keys() if c in db_clean.columns]
                        db_to_join = db_clean[keep_cols].rename(columns=cols_map)

                        if database_filter_mode == "in_database":
                            transformed = transformed.merge(db_to_join, on="_db_match_key", how="inner")
                        elif database_filter_mode == "not_in_database":
                            transformed = transformed.merge(db_to_join, on="_db_match_key", how="left")
                            check_col = "DB_Company_Name" if "DB_Company_Name" in transformed.columns else "DB_Master_Account"
                            transformed = transformed[transformed[check_col].isna() | (transformed[check_col] == "")]
                        else:
                            # Enrich all matching rows
                            transformed = transformed.merge(db_to_join, on="_db_match_key", how="left")

                        transformed = transformed.drop(columns=["_db_match_key"], errors="ignore")
            except Exception as e_db:
                logger.warning(f"Error connecting report to Central Database: {e_db}")

        # 3.5. Apply Runtime Custom Columns (custom name & static value)
        if custom_columns:
            for cc in custom_columns:
                c_name = str(cc.get("name") or "").strip()
                c_val = cc.get("value", "")
                if c_name:
                    transformed[c_name] = c_val

        # 3.8. Apply runtime MSISDN 880 formatting if requested
        if rule_to_run.get("format_msisdn_880"):
            msisdn_col = (
                self._find_column_in_df(transformed, "MSISDN")
                or self._find_column_in_df(transformed, "mobile")
                or self._find_column_in_df(transformed, "phone_number")
            )
            if msisdn_col:
                from core.report_generators import _safe_msisdn
                formatted_msisdns = transformed[msisdn_col].apply(_safe_msisdn)
                valid_mask = formatted_msisdns != ""
                transformed = transformed[valid_mask].copy()
                transformed[msisdn_col] = formatted_msisdns[valid_mask]

        # 4. Apply Column Override if requested
        if override_columns:
            valid_cols = [c for c in override_columns if c in transformed.columns]
            if valid_cols:
                transformed = transformed[valid_cols]

        total_rows = len(transformed)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        base_stem = output_path.stem
        fmt = str(export_format or "auto").lower().strip()
        if fmt == "auto":
            ext = output_path.suffix.lower()
            fmt = "csv" if ext == ".csv" else ("zip" if ext == ".zip" else "xlsx")

        ext = ".csv" if fmt in ("csv", "zip") else ".xlsx"
        parts_info: List[Dict[str, Any]] = []

        # 3. Check if Chunking / Part-by-part is requested and rows exceed chunk_size
        if chunk_size and chunk_size > 0 and total_rows > chunk_size:
            num_chunks = (total_rows + chunk_size - 1) // chunk_size
            chunk_files: List[Path] = []

            for i in range(num_chunks):
                start_idx = i * chunk_size
                end_idx = min(start_idx + chunk_size, total_rows)
                chunk_df = transformed.iloc[start_idx:end_idx]

                part_filename = f"{base_stem}_part{i+1}{ext}"
                part_path = output_path.parent / part_filename

                saved_part = self.format_and_save(
                    chunk_df, part_path, sheet_name=f"Part_{i+1}", export_format=fmt if fmt != "zip" else "csv"
                )
                chunk_files.append(saved_part)
                parts_info.append({
                    "part": i + 1,
                    "filename": saved_part.name,
                    "rows": len(chunk_df),
                    "range": f"{start_idx + 1:,} - {end_idx:,}",
                })

            # Create an all-parts ZIP file
            zip_filename = f"{base_stem}_all_parts.zip"
            all_parts_zip = output_path.parent / zip_filename
            with zipfile.ZipFile(all_parts_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for cf in chunk_files:
                    zf.write(cf, arcname=cf.name)

            if return_parts:
                return total_rows, all_parts_zip, parts_info
            return total_rows, all_parts_zip

        # Standard single file generation
        actual_path = self.format_and_save(
            transformed, output_path, sheet_name="Data", export_format=export_format
        )
        parts_info = [{
            "part": 1,
            "filename": actual_path.name,
            "rows": total_rows,
            "range": f"1 - {total_rows:,}" if total_rows > 0 else "0",
        }]

        if return_parts:
            return total_rows, actual_path, parts_info
        return total_rows, actual_path

    def _serialize_table_rows(
        self, df: pd.DataFrame, max_rows: Optional[int] = None
    ) -> Tuple[List[str], List[str], List[Dict[str, str]]]:
        """
        Convert a dataframe (or slice up to max_rows) into display-ready string rows
        preserving full numeric precision (Number mode without '.0' or scientific notation)
        and returning (columns, numeric_columns, rows).
        """
        subset = df.head(max_rows) if max_rows is not None else df
        columns = [str(c) for c in subset.columns]
        col_has_num = {c: False for c in columns}
        col_has_text = {c: False for c in columns}
        rows: List[Dict[str, str]] = []

        for record in subset.to_dict(orient="records"):
            formatted_row: Dict[str, str] = {}
            for col in columns:
                text, is_num = format_display_value(record.get(col))
                formatted_row[col] = text
                if text:
                    if is_num:
                        col_has_num[col] = True
                    else:
                        col_has_text[col] = True
            rows.append(formatted_row)

        numeric_columns = [
            c for c in columns if col_has_num[c] and not col_has_text[c]
        ]
        return columns, numeric_columns, rows

    def generate_table_data(
        self,
        rule_id_or_data: Union[str, Dict[str, Any]],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
        max_rows: int = 2000,
    ) -> Dict[str, Any]:
        """Execute rule and return structured boxed-table rows ready for UI display & mail/Excel copy."""
        rule = (
            self.get_rule(rule_id_or_data)
            if isinstance(rule_id_or_data, str)
            else rule_id_or_data
        )
        if not rule:
            raise ValueError(f"Rule '{rule_id_or_data}' not found.")

        _, transformed = self._filter_and_transform_source(rule, source_path)

        total_rows = len(transformed)
        columns, numeric_columns, rows = self._serialize_table_rows(
            transformed, max_rows=max_rows
        )
        return {
            "total_rows": total_rows,
            "returned_rows": len(rows),
            "truncated": total_rows > len(rows),
            "columns": columns,
            "numeric_columns": numeric_columns,
            "rows": rows,
        }

    def preview_rule(
        self,
        rule_data: Dict[str, Any],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
        max_rows: int = 10,
    ) -> Dict[str, Any]:
        """Test rule against source file(s) and return statistics and sample rows."""
        total_rows, transformed = self._filter_and_transform_source(rule_data, source_path)

        matched_rows = len(transformed)
        columns, _, sample_dict = self._serialize_table_rows(
            transformed, max_rows=max_rows
        )

        return {
            "total_input_rows": total_rows,
            "matched_rows": matched_rows,
            "columns": columns,
            "sample_rows": sample_dict,
        }

    def inspect_source_columns(self, source_path: Union[Path, List[Path]]) -> List[str]:
        """Read source file headers and return column names for UI autocomplete/dropdowns."""
        df = _load_dataframe(source_path, nrows=5)
        return [str(c) for c in df.columns]

    @staticmethod
    def _estimate_uncompressed_mb(paths: List[Path]) -> float:
        """Estimate total uncompressed MB across source files (including ZIP members)."""
        import zipfile
        total_bytes = 0
        for p in paths:
            if not p.exists():
                continue
            if p.suffix.lower() == ".zip":
                try:
                    with zipfile.ZipFile(p, "r") as z:
                        total_bytes += sum(i.file_size for i in z.infolist())
                except Exception:
                    total_bytes += p.stat().st_size * 4
            else:
                total_bytes += p.stat().st_size
        return total_bytes / (1024 * 1024)

    def inspect_source_file_details(
        self, source_path: Union[Path, List[Path]], sample_rows: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Extract rich metadata, distinct sample values, value counts, null counts, and preview rows
        from one or multiple uploaded source files with balanced sampling across every file.
        """
        paths = list(source_path) if isinstance(source_path, (list, tuple)) else [Path(source_path)]
        existing_paths = [p for p in paths if p.exists()]
        if not existing_paths:
            raise FileNotFoundError("No source files found to inspect.")

        est_mb = self._estimate_uncompressed_mb(existing_paths)
        nrows = sample_rows
        if nrows is None and est_mb > 15:
            nrows = 15000

        per_file_nrows = (
            max(2000, (nrows + len(existing_paths) - 1) // len(existing_paths))
            if nrows is not None
            else None
        )
        part_dfs = [_load_dataframe(p, nrows=per_file_nrows) for p in existing_paths]
        df = pd.concat(part_dfs, ignore_index=True) if len(part_dfs) > 1 else part_dfs[0]
        columns_info = []

        for col in df.columns:
            series = df[col]
            is_num = pd.api.types.is_numeric_dtype(series)
            null_mask = (
                series.isna()
                | series.astype(str).str.strip().str.lower().isin(["null", "nan", "none", ""])
            )
            null_count = int(null_mask.sum())

            valid_series = series[~null_mask].astype(str).str.strip()
            # Capture all distinct types and their exact counts
            vc = valid_series.value_counts()
            top_counts = []
            if null_count > 0:
                top_counts.append({"val": "Null / Empty", "count": null_count, "is_null": True})

            for v, c in vc.head(60).items():
                top_counts.append({"val": str(v), "count": int(c), "is_null": False})

            top_vals = [item["val"] for item in top_counts[:100]]
            distinct_count = int(valid_series.nunique()) + (1 if null_count > 0 else 0)

            col_meta = {
                "name": str(col),
                "type": "numeric" if is_num else "text",
                "null_count": null_count,
                "has_null": null_count > 0,
                "distinct_count": distinct_count,
                "sample_values": top_vals,
                "value_counts": top_counts,
            }
            columns_info.append(col_meta)

        # Diverse preview rows: sample evenly from EACH file so 2nd/3rd files are always visible
        per_part_head = max(5, 20 // len(part_dfs))
        sample_df_parts = [part_df.head(per_part_head) for part_df in part_dfs]
        for c in df.columns:
            if c.lower() in ["customer_type", "type", "credit_class", "dunning_class", "sub_status"]:
                c_null_mask = df[c].isna() | df[c].astype(str).str.strip().str.lower().isin(["null", "nan", "none", ""])
                if c_null_mask.any():
                    sample_df_parts.append(df[c_null_mask].head(6))
                    break
        diverse_preview_df = pd.concat(sample_df_parts, ignore_index=True).drop_duplicates().head(30)
        sample_rows_data = diverse_preview_df.fillna("").astype(str).to_dict(orient="records")

        display_name = (
            existing_paths[0].name
            if len(existing_paths) == 1
            else f"{len(existing_paths)} files ({', '.join(p.name for p in existing_paths[:2])}{'...' if len(existing_paths) > 2 else ''})"
        )
        return {
            "file_name": display_name,
            "files_count": len(existing_paths),
            "sample_rows_analyzed": len(df),
            "columns_count": len(columns_info),
            "columns": columns_info,
            "preview_rows": sample_rows_data,
        }
