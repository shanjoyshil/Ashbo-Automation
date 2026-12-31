"""
Dynamic Rule Engine and Report Configurator.

Allows operations users to define, modify, test, and execute custom filtering
and transformation rules for telecom operational reports without touching code.

Persists rules in data/report_rules.json.
"""

import os
import re
import copy
import json
import math
import uuid
import zipfile
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union
import pandas as pd

from core.config import DATA_DIR
from core.security import sanitize_formula_value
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

VALID_OPERATORS = frozenset(op["key"] for op in OPERATORS)
OPERATOR_ALIASES = {
    "==": "equals",
    "!=": "not_equals",
    ">": "greater_than",
    ">=": "greater_equal",
    "greater_than_or_equal": "greater_equal",
    "<": "less_than",
    "<=": "less_equal",
    "less_than_or_equal": "less_equal",
    "is_empty": "is_null",
    "is_not_empty": "is_not_null",
}
NUMERIC_OPERATORS = frozenset({"greater_than", "greater_equal", "less_than", "less_equal"})
VALUE_REQUIRED_OPERATORS = frozenset(
    {
        "equals",
        "not_equals",
        "contains",
        "not_contains",
        "starts_with",
        "ends_with",
        "not_ends_with",
        "greater_than",
        "greater_equal",
        "less_than",
        "less_equal",
        "in_list",
        "not_in_list",
    }
)
_VALID_RULE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_VALID_SLOT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_VALID_FILTER_MODES = ("all", "in_database", "not_in_database")


def canonical_operator(operator: Any) -> str:
    """Return the canonical operator key or raise ValueError for unknown operators."""
    op = str(operator or "").strip().lower()
    op = OPERATOR_ALIASES.get(op, op)
    if op not in VALID_OPERATORS:
        raise ValueError(
            f"Unsupported filter operator '{operator}'. Allowed operators: {', '.join(sorted(VALID_OPERATORS))}."
        )
    return op


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


def _clean_column_name(name: Any) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()[:200]


def _build_default_rules() -> List[Dict[str, Any]]:
    """Return a deep copy of the built-in rules marked as protected system defaults."""
    now = datetime.now().isoformat()
    seeded: List[Dict[str, Any]] = []
    for default in DEFAULT_RULES:
        item = copy.deepcopy(default)
        item["is_system_default"] = True
        item.setdefault("created_at", now)
        item.setdefault("updated_at", now)
        seeded.append(item)
    return seeded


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

DEFAULT_RULE_IDS = frozenset(r["id"] for r in DEFAULT_RULES)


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
            self.save_all_rules(_build_default_rules())

    def load_rules(self) -> List[Dict[str, Any]]:
        """Load all configured report rules."""
        try:
            with open(self.rules_path, "r", encoding="utf-8") as f:
                rules = json.load(f)
        except Exception as e:
            logger.error(f"Error reading rules from {self.rules_path}: {e}")
            return _build_default_rules()
        if not isinstance(rules, list):
            return _build_default_rules()
        normalized: List[Dict[str, Any]] = []
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            item = dict(rule)
            # Built-in rules are always treated as protected system defaults.
            item["is_system_default"] = str(item.get("id") or "") in DEFAULT_RULE_IDS
            normalized.append(item)
        return normalized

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

    # ------------------------------------------------------------------
    # Rule definition validation / normalization
    # ------------------------------------------------------------------
    def normalize_rule_payload(self, rule_data: Dict[str, Any], rule_id: Optional[str] = None) -> Dict[str, Any]:
        """Validate and normalize a rule definition, raising ValueError on invalid input."""
        if not isinstance(rule_data, dict):
            raise ValueError("Rule payload must be a JSON object.")

        cleaned = copy.deepcopy(rule_data)
        rule_id = str(rule_id or cleaned.get("id") or "").strip()
        if not rule_id:
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(cleaned.get("title") or "custom_report")).strip("_").lower()
            slug = slug[:40] or "custom_report"
            rule_id = f"{slug}_{uuid.uuid4().hex[:8]}"
        cleaned["id"] = rule_id

        cleaned["title"] = str(cleaned.get("title") or "Untitled Report").strip()[:200] or "Untitled Report"
        cleaned["description"] = str(cleaned.get("description") or "").strip()[:1000]
        cleaned["category"] = str(cleaned.get("category") or "Custom Reports").strip()[:100] or "Custom Reports"

        cleaned_slots = get_rule_source_slots(cleaned)
        for sk in cleaned_slots:
            if not _VALID_SLOT_KEY_RE.match(sk):
                raise ValueError(f"Invalid source slot key '{sk}'.")
        cleaned["source_slots"] = cleaned_slots
        cleaned["source_slot"] = cleaned_slots[0]

        raw_prefix = str(cleaned.get("output_filename_prefix") or rule_id).strip()
        safe_prefix = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_prefix).strip("._-")[:80] or rule_id
        cleaned["output_filename_prefix"] = safe_prefix

        logic = str(cleaned.get("filters_logic") or "AND").strip().upper()
        if logic not in ("AND", "OR"):
            raise ValueError("filters_logic must be 'AND' or 'OR'.")
        cleaned["filters_logic"] = logic

        raw_filters = cleaned.get("filters") or []
        if not isinstance(raw_filters, (list, tuple)):
            raise ValueError("filters must be a list of filter conditions.")
        cleaned_filters: List[Dict[str, Any]] = []
        for f in raw_filters:
            if not isinstance(f, dict):
                raise ValueError("Each filter condition must be an object.")
            col = _clean_column_name(f.get("column"))
            if not col:
                raise ValueError("Every filter condition requires a column name.")
            op = canonical_operator(f.get("operator") or "equals")
            raw_val = f.get("value", "")
            val = "" if raw_val is None else str(raw_val).strip()
            if op in VALUE_REQUIRED_OPERATORS and val == "":
                raise ValueError(f"Filter operator '{op}' on column '{col}' requires a non-empty value.")
            if op in NUMERIC_OPERATORS:
                try:
                    num = float(val)
                except (TypeError, ValueError):
                    raise ValueError(
                        f"Filter operator '{op}' on column '{col}' requires a numeric value, got '{val}'."
                    )
                if not math.isfinite(num):
                    raise ValueError(f"Filter value for '{col}' must be a finite number.")
            if len(val) > 500:
                raise ValueError(f"Filter value for column '{col}' is too long.")
            conn = str(f.get("conjunction") or logic).strip().upper()
            if conn not in ("AND", "OR"):
                raise ValueError("Filter conjunction must be 'AND' or 'OR'.")
            try:
                gid = int(f.get("group", 1))
            except (ValueError, TypeError):
                gid = 1
            entry: Dict[str, Any] = {
                "column": col,
                "operator": op,
                "value": val,
                "conjunction": conn,
                "group": gid,
            }
            slot_scope = str(f.get("slot") or "").strip()
            if slot_scope and slot_scope.lower() != "all":
                if not _VALID_SLOT_KEY_RE.match(slot_scope):
                    raise ValueError(f"Invalid filter slot scope '{slot_scope}'.")
                entry["slot"] = slot_scope
            cleaned_filters.append(entry)
        cleaned["filters"] = cleaned_filters

        mode = str(cleaned.get("output_columns_mode") or "all").strip().lower()
        if mode not in ("all", "select"):
            raise ValueError("output_columns_mode must be 'all' or 'select'.")
        cleaned["output_columns_mode"] = mode

        raw_selected = cleaned.get("selected_columns") or []
        if isinstance(raw_selected, str):
            raw_selected = [c.strip() for c in raw_selected.split(",") if c.strip()]
        if not isinstance(raw_selected, (list, tuple)):
            raise ValueError("selected_columns must be a list of column names.")
        selected: List[str] = []
        for c in raw_selected:
            name = _clean_column_name(c)
            if name and name not in selected:
                selected.append(name)
        cleaned["selected_columns"] = selected[:100]

        raw_custom = cleaned.get("custom_columns") or []
        if not isinstance(raw_custom, (list, tuple)):
            raise ValueError("custom_columns must be a list of {name, value} objects.")
        custom_cols: List[Dict[str, Any]] = []
        for cc in raw_custom:
            if not isinstance(cc, dict):
                raise ValueError("Each custom column must be an object with name and value.")
            name = _clean_column_name(cc.get("name"))
            if not name:
                continue
            raw_cc_val = cc.get("value", "")
            if isinstance(raw_cc_val, (dict, list)):
                raise ValueError(f"Custom column '{name}' value must be a scalar.")
            custom_cols.append({"name": name, "value": "" if raw_cc_val is None else str(raw_cc_val)})
        cleaned["custom_columns"] = custom_cols[:50]

        raw_mappings = cleaned.get("column_mappings") or {}
        if not isinstance(raw_mappings, dict):
            raise ValueError("column_mappings must be an object of source -> target column names.")
        mappings: Dict[str, str] = {}
        for src, dst in raw_mappings.items():
            src_name = _clean_column_name(src)
            dst_name = _clean_column_name(dst)
            if src_name and dst_name:
                mappings[src_name] = dst_name
        cleaned["column_mappings"] = mappings

        cleaned["format_msisdn_880"] = _as_bool(cleaned.get("format_msisdn_880"), False)
        cleaned["is_active"] = _as_bool(cleaned.get("is_active"), True)
        cleaned["connect_database"] = _as_bool(cleaned.get("connect_database"), False)
        db_mode = str(cleaned.get("database_filter_mode") or "all").strip().lower()
        if db_mode not in _VALID_FILTER_MODES:
            raise ValueError(f"database_filter_mode must be one of {', '.join(_VALID_FILTER_MODES)}.")
        cleaned["database_filter_mode"] = db_mode
        cleaned["icon"] = str(cleaned.get("icon") or "fa-file-lines")[:80]
        cleaned["badge"] = str(cleaned.get("badge") or "Custom Rule")[:80]
        cleaned["frequency"] = str(cleaned.get("frequency") or "On Demand")[:80]
        return cleaned

    def _behavior_signature(self, rule: Dict[str, Any]) -> Dict[str, Any]:
        """Fields that define a rule's behaviour (used to protect system defaults)."""
        keys = (
            "title",
            "description",
            "category",
            "source_slots",
            "source_slot",
            "output_filename_prefix",
            "filters_logic",
            "filters",
            "output_columns_mode",
            "selected_columns",
            "custom_columns",
            "column_mappings",
            "format_msisdn_880",
            "connect_database",
            "database_filter_mode",
            "badge",
            "icon",
            "frequency",
        )
        try:
            normalized = self.normalize_rule_payload(rule, rule_id=str(rule.get("id") or "rule"))
        except Exception:
            normalized = rule
        return {k: normalized.get(k) for k in keys}

    def upsert_rule(self, rule_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update a report rule with strict validation.

        Built-in system default rules are protected: they can be enabled or
        disabled, but their definition cannot be overwritten or deleted through
        this method. Duplicate the rule to customise it.
        """
        if not isinstance(rule_data, dict):
            raise ValueError("Rule payload must be a JSON object.")

        rules = self.load_rules()
        existing_by_id = {r.get("id"): r for r in rules if isinstance(r, dict)}
        requested_id = str(rule_data.get("id") or "").strip()
        if requested_id:
            if not _VALID_RULE_ID_RE.match(requested_id):
                raise ValueError(
                    "Invalid rule id. Use 1-64 letters, digits, underscore, dash or dot characters."
                )
            rule_id = requested_id
        else:
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(rule_data.get("title") or "custom_report")).strip("_").lower()
            slug = slug[:40] or "custom_report"
            rule_id = f"{slug}_{uuid.uuid4().hex[:8]}"
            while rule_id in existing_by_id:
                rule_id = f"{slug}_{uuid.uuid4().hex[:8]}"

        candidate = self.normalize_rule_payload(rule_data, rule_id=rule_id)
        existing = existing_by_id.get(rule_id)

        if existing is None and rule_id in DEFAULT_RULE_IDS:
            raise PermissionError(
                f"Rule id '{rule_id}' is reserved for a built-in system default rule."
            )

        if existing is not None and existing.get("is_system_default"):
            if self._behavior_signature(candidate) != self._behavior_signature(existing):
                raise PermissionError(
                    f"'{existing.get('title', rule_id)}' is a system default rule and cannot be "
                    "modified or overwritten. Duplicate it to create a custom version."
                )
            # Only the enabled/disabled state may be toggled on system defaults.
            updated = copy.deepcopy(existing)
            updated["is_active"] = bool(candidate.get("is_active", True))
            updated["is_system_default"] = True
            updated["updated_at"] = datetime.now().isoformat()
            updated.setdefault("created_at", updated["updated_at"])
        else:
            updated = candidate
            updated["is_system_default"] = False
            now = datetime.now().isoformat()
            if existing is not None:
                updated.setdefault("created_at", existing.get("created_at", now))
            else:
                updated.setdefault("created_at", now)
            updated["updated_at"] = now

        found_index = -1
        for idx, rule in enumerate(rules):
            if rule.get("id") == rule_id:
                found_index = idx
                break
        if found_index >= 0:
            rules[found_index] = updated
        else:
            rules.append(updated)
        self.save_all_rules(rules)
        return updated

    def set_rule_active(self, rule_id: str, is_active: bool) -> Dict[str, Any]:
        """Toggle a rule's active state without touching anything else."""
        rule = self.get_rule(rule_id)
        if not rule:
            raise ValueError(f"Rule '{rule_id}' not found.")
        rule["is_active"] = bool(is_active)
        return self.upsert_rule(rule)

    def delete_rule(self, rule_id: str) -> bool:
        """Remove a custom rule by ID. System default rules cannot be deleted."""
        rules = self.load_rules()
        target = next((r for r in rules if r.get("id") == rule_id), None)
        if target is None:
            return False
        if target.get("is_system_default") or rule_id in DEFAULT_RULE_IDS:
            raise PermissionError(
                f"'{target.get('title', rule_id)}' is a system default rule and cannot be deleted."
            )
        rules = [r for r in rules if r.get("id") != rule_id]
        self.save_all_rules(rules)
        return True

    def duplicate_rule(self, rule_id: str, new_title: Optional[str] = None) -> Dict[str, Any]:
        """Duplicate an existing report rule with a new unique ID and title."""
        original = self.get_rule(rule_id)
        if not original:
            raise ValueError(f"Rule '{rule_id}' not found.")

        base_id = re.sub(r"_[0-9a-f]{6,}$", "", rule_id)[:40]
        short_id = uuid.uuid4().hex[:6]
        new_id = f"{base_id}_copy_{short_id}"

        new_rule = json.loads(json.dumps(original))
        new_rule["id"] = new_id
        new_rule["title"] = new_title or f"Copy of {original.get('title', rule_id)}"
        new_rule["is_system_default"] = False
        new_rule["is_active"] = True
        new_rule["created_at"] = datetime.now().isoformat()
        new_rule.pop("updated_at", None)

        return self.upsert_rule(new_rule)

    def reset_to_defaults(self) -> None:
        """Reset all rules back to the system defaults."""
        self.save_all_rules(_build_default_rules())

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

        # 3. Conservative telecom aliases (unambiguous synonyms only).
        # Ambiguous aliases (e.g. credit_limit -> new_limit/total_credit_limit,
        # status <-> sub_status, customer_type -> customer_class) are deliberately
        # NOT used because they can silently bind a filter to the wrong column.
        synonyms = {
            "master_account": ["master_acct_code", "master_acct", "master_code", "parent_acct"],
            "master_acct_code": ["master_account", "master_acct", "master_code"],
            "customer_type": ["cust_type", "customertype"],
            "dunning_class": ["dunning_schedule", "dunn_class", "dunning"],
            "bill_medium": ["bill_delivery_mode", "billing_medium"],
            "billing_cycle": ["billcycle", "bill_cycle"],
            "billcycle": ["billing_cycle", "bill_cycle"],
            "credit_limit": ["creditlimit"],
            "acct_cur_balance": ["current_balance", "cur_balance", "acct_balance"],
            "discount_type": ["discount", "auto_debit_discount"],
            "payment_type": ["auto_bills_pay"],
            "barring_facility": ["no_barring"],
            "sub_status": ["subscriber_status", "substatus", "line_status"],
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
            col_name = str(cond.get("column") or "").strip()
            operator = str(cond.get("operator") or "equals").strip().lower()
            val = "" if cond.get("value") is None else str(cond.get("value")).strip()
            conn = str(cond.get("conjunction", default_logic)).upper()
            if conn not in ("AND", "OR"):
                conn = default_logic
            gid = cond.get("group", 1)
            try:
                gid = int(gid)
            except (ValueError, TypeError):
                gid = 1

            operator = canonical_operator(operator)
            actual_col = self._find_column_in_df(df, col_name)
            if actual_col is None:
                # Fail loudly: a missing column must never silently match every
                # row (which would export the full dataset) or silently drop rows.
                available = ", ".join(str(c) for c in list(df.columns)[:30])
                raise ValueError(
                    f"Filter column '{col_name}' was not found in the source data. "
                    f"Available columns: {available or '(none)'}."
                )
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

    @staticmethod
    def _parse_numeric_value(val: Any, operator: str) -> float:
        try:
            num = float(str(val).strip())
        except (TypeError, ValueError):
            raise ValueError(
                f"Filter operator '{operator}' requires a numeric value, got '{val}'."
            )
        if not math.isfinite(num):
            raise ValueError(f"Filter operator '{operator}' requires a finite numeric value.")
        return num

    def _eval_condition(self, series: pd.Series, operator: str, val: str) -> pd.Series:
        """Evaluate a single column condition and return a boolean Series mask.

        Unknown operators raise ValueError (never silently match every row).
        Negated operators never match NULL/empty cells.
        """
        op = canonical_operator(operator)
        val = "" if val is None else str(val)

        # 1. Null checks
        is_null_mask = (
            series.isna()
            | series.astype(str).str.strip().str.lower().isin(["null", "nan", "none", ""])
        )
        if op == "is_null":
            return is_null_mask
        if op == "is_not_null":
            return ~is_null_mask

        valid = ~is_null_mask
        str_series = series.astype(str).str.strip()
        lower_series = str_series.str.lower()

        if op == "equals":
            num_val: Optional[float] = None
            try:
                candidate = float(val)
                if math.isfinite(candidate):
                    num_val = candidate
            except (TypeError, ValueError):
                num_val = None
            if num_val is not None:
                num_series = pd.to_numeric(series, errors="coerce")
                return (num_series == num_val) & valid
            return (lower_series == val.strip().lower()) & valid

        if op == "not_equals":
            num_val = None
            try:
                candidate = float(val)
                if math.isfinite(candidate):
                    num_val = candidate
            except (TypeError, ValueError):
                num_val = None
            if num_val is not None:
                num_series = pd.to_numeric(series, errors="coerce")
                return (num_series != num_val) & valid
            return (lower_series != val.strip().lower()) & valid

        if op in ("contains", "not_contains"):
            matched = lower_series.str.contains(re.escape(val.strip().lower()), case=False, na=False) & valid
            return ~matched if op == "not_contains" else matched

        if op in ("starts_with", "ends_with", "not_ends_with"):
            target = val.strip().lower()
            if op == "starts_with":
                return lower_series.str.startswith(target, na=False) & valid
            matched = lower_series.str.endswith(target, na=False) & valid
            return ~matched if op == "not_ends_with" else matched

        if op in NUMERIC_OPERATORS:
            num_val = self._parse_numeric_value(val, op)
            num_series = pd.to_numeric(series, errors="coerce")
            not_nan = num_series.notna() & valid
            if op == "greater_than":
                return (num_series > num_val) & not_nan
            if op == "greater_equal":
                return (num_series >= num_val) & not_nan
            if op == "less_than":
                return (num_series < num_val) & not_nan
            return (num_series <= num_val) & not_nan

        if op in ("in_list", "not_in_list"):
            if val.strip() == "":
                raise ValueError(f"Filter operator '{op}' requires at least one list value.")
            items = [item.strip().lower() for item in val.split(",") if item.strip()]
            matched = lower_series.isin(items) & valid
            return ~matched if op == "not_in_list" else matched

        # Defensive: canonical_operator already rejects everything unknown.
        raise ValueError(f"Unsupported filter operator '{operator}'.")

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
                    if match not in valid_cols:
                        valid_cols.append(match)
                elif sc in res.columns:
                    if sc not in valid_cols:
                        valid_cols.append(sc)
            if not valid_cols:
                raise ValueError(
                    "Column selection mode is enabled but none of the configured output columns "
                    f"({', '.join(str(c) for c in selected) or 'empty list'}) exist in the filtered data."
                )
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

        def _sanitize_for_csv(frame: pd.DataFrame) -> pd.DataFrame:
            """Neutralise spreadsheet formula injection in headers and every text cell for CSV/ZIP exports."""
            out = frame.copy()
            out.columns = [
                sanitize_formula_value(str(c)) if isinstance(c, str) else c
                for c in out.columns
            ]
            for col in out.columns:
                if pd.api.types.is_object_dtype(out[col]) or isinstance(out[col].dtype, pd.StringDtype):
                    out[col] = out[col].map(
                        lambda v: sanitize_formula_value(v) if isinstance(v, str) else v
                    )
            return out

        if fmt in ("csv", "zip"):
            # Vectorized cleanup of float integer columns (e.g. 200.0 -> 200) for clean exports
            out_df = df.copy()
            for col in out_df.columns:
                if pd.api.types.is_float_dtype(out_df[col]):
                    non_na = out_df[col].dropna()
                    if not non_na.empty and bool(((non_na % 1) == 0).all()) and float(non_na.abs().max()) < 10**15:
                        out_df[col] = out_df[col].astype("Int64")
            out_df = _sanitize_for_csv(out_df)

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
            _sanitize_for_csv(df).to_csv(str(target_path), index=False, encoding="utf-8-sig")
            return target_path

        write_styled_excel(df, target_path, sheet_name=sheet_name)
        return target_path

    def format_and_save_excel(
        self, df: pd.DataFrame, output_path: Path, sheet_name: str = "Report"
    ) -> None:
        """Export styled Excel sheet (backward compatibility wrapper)."""
        self.format_and_save(df, output_path, sheet_name=sheet_name, export_format="xlsx")

    def _apply_database_enrichment(self, df: pd.DataFrame, rule: Dict[str, Any]) -> pd.DataFrame:
        """Optionally enrich (or filter) the rule output from the central database.

        This is driven ONLY by the saved rule configuration
        (``connect_database`` / ``database_filter_mode``) so every execution path
        (download, preview, table) behaves identically.
        """
        if not rule.get("connect_database"):
            return df
        db_mode = str(rule.get("database_filter_mode") or "all").strip().lower()
        if db_mode not in _VALID_FILTER_MODES:
            raise ValueError(f"Unsupported database_filter_mode '{db_mode}'.")
        try:
            from processes.ir_unbill.service import IRUnbillService, _format_msisdn
            db_df = IRUnbillService().get_database_df()
            if db_df is None or db_df.empty:
                return df
            m_col = (
                self._find_column_in_df(df, "MSISDN")
                or self._find_column_in_df(df, "mobile")
                or self._find_column_in_df(df, "phone_number")
            )
            if not m_col:
                raise ValueError(
                    "Database enrichment is enabled for this rule but the dataset has no MSISDN column."
                )
            transformed = df.copy()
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
            if db_mode == "in_database":
                transformed = transformed.merge(db_to_join, on="_db_match_key", how="inner")
            elif db_mode == "not_in_database":
                transformed = transformed.merge(db_to_join, on="_db_match_key", how="left")
                check_col = "DB_Company_Name" if "DB_Company_Name" in transformed.columns else "DB_Master_Account"
                transformed = transformed[transformed[check_col].isna() | (transformed[check_col] == "")]
            else:
                transformed = transformed.merge(db_to_join, on="_db_match_key", how="left")
            transformed = transformed.drop(columns=["_db_match_key"], errors="ignore")
            return transformed
        except ValueError:
            raise
        except Exception as e_db:
            logger.warning(f"Error connecting report to Central Database: {e_db}")
            return df

    def _filter_and_transform_source(
        self,
        rule: Dict[str, Any],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
    ) -> Tuple[int, pd.DataFrame]:
        """
        Load source dataframe(s), evaluate global and/or per-slot filters,
        optionally enrich from the database, and apply output transformations.
        Returns (total_input_rows, transformed_df).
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
                filtered = self._apply_database_enrichment(filtered, rule)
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
                    # Slot has filters only for other slots; it contributes no rows.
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
            filtered = self._apply_database_enrichment(filtered, rule)
            return total_input, self.apply_transformations(filtered, rule)

        df = _load_dataframe(source_path)
        filtered = self.apply_filters(df, rule)
        filtered = self._apply_database_enrichment(filtered, rule)
        return len(df), self.apply_transformations(filtered, rule)

    @staticmethod
    def _ensure_active(rule: Dict[str, Any], allow_disabled: bool = False) -> None:
        if not allow_disabled and not bool(rule.get("is_active", True)):
            raise PermissionError(
                f"Rule '{rule.get('title', rule.get('id', 'unknown'))}' is disabled. "
                "Enable it in Rules Studio before running or downloading it."
            )

    def execute_rule(
        self,
        rule_id_or_data: Union[str, Dict[str, Any]],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
        output_path: Path,
        export_format: str = "auto",
        msisdn_filter: Optional[Set[str]] = None,
        chunk_size: Optional[int] = None,
        return_parts: bool = False,
        template_df: Optional[pd.DataFrame] = None,
        template_key: Optional[str] = None,
        report_key: Optional[str] = None,
        template_mode: str = "filter_only",
        merge_columns: Optional[List[str]] = None,
        allow_disabled: bool = False,
    ) -> Union[Tuple[int, Path], Tuple[int, Path, List[Dict[str, Any]]]]:
        """Execute a saved rule against source file(s) and write the output file.

        The saved rule definition is authoritative. Runtime callers may only
        choose execution options (format, chunking, MSISDN shortlist, template
        matching); they cannot override filters, output columns, custom columns,
        880 formatting or database mode. Disabled rules are never executed.
        """
        rule = (
            self.get_rule(rule_id_or_data)
            if isinstance(rule_id_or_data, str)
            else rule_id_or_data
        )
        if not rule:
            raise ValueError(f"Rule '{rule_id_or_data}' not found.")
        self._ensure_active(rule, allow_disabled=allow_disabled)

        _, transformed = self._filter_and_transform_source(dict(rule), source_path)

        # 1. Apply MSISDN shortlist filter if requested (empty set => zero rows).
        if msisdn_filter is not None:
            transformed = filter_dataframe_by_msisdns(transformed, set(msisdn_filter))

        # 2. Apply Custom Excel Template Matching / VLOOKUP if provided.
        if template_df is not None and not template_df.empty:
            t_mode = str(template_mode or "filter_only").strip().lower()
            if t_mode not in ("filter_only", "vlookup_merge", "matched_only"):
                raise ValueError(f"Unsupported template_mode '{template_mode}'.")
            transformed = match_template_and_report(
                template_df=template_df,
                report_df=transformed,
                template_key=template_key,
                report_key=report_key,
                mode=t_mode,
                merge_columns=merge_columns,
            )

        total_rows = len(transformed)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        base_stem = output_path.stem
        fmt = str(export_format or "auto").lower().strip()
        if fmt not in ("auto", "csv", "zip", "xlsx", "excel"):
            raise ValueError(f"Unsupported export format '{export_format}'.")
        if fmt == "auto":
            ext = output_path.suffix.lower()
            fmt = "csv" if ext == ".csv" else ("zip" if ext == ".zip" else "xlsx")

        ext = ".csv" if fmt in ("csv", "zip") else ".xlsx"
        parts_info: List[Dict[str, Any]] = []

        if chunk_size is not None:
            try:
                chunk_size = int(chunk_size)
            except (TypeError, ValueError):
                raise ValueError("chunk_size must be a positive integer.")
            if chunk_size <= 0:
                raise ValueError("chunk_size must be a positive integer.")

        # 3. Chunking / part-by-part export when requested and rows exceed chunk_size
        if chunk_size and total_rows > chunk_size:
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
            transformed, output_path, sheet_name="Data", export_format=fmt if fmt != "excel" else "xlsx"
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
        self._ensure_active(rule)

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
        rule_id_or_data: Union[str, Dict[str, Any]],
        source_path: Union[Path, List[Path], Dict[str, List[Path]]],
        max_rows: int = 10,
    ) -> Dict[str, Any]:
        """Preview a saved, active rule against source file(s).

        Unsaved rule_data is rejected: the rule must already exist in storage
        and be active. The saved rule definition is authoritative; runtime
        payloads cannot override filters, columns, or transformations.
        """
        rule = (
            self.get_rule(rule_id_or_data)
            if isinstance(rule_id_or_data, str)
            else None
        )
        if rule is None and isinstance(rule_id_or_data, dict):
            rid = str((rule_id_or_data or {}).get("id") or "").strip()
            if rid:
                rule = self.get_rule(rid)
        if not rule:
            raise ValueError(
                "Rule must be saved before previewing. Save the rule in Rules Studio, "
                "then preview it by rule id."
            )
        self._ensure_active(rule)

        total_rows, transformed = self._filter_and_transform_source(rule, source_path)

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
