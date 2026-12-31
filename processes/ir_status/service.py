"""IR Status service: Current Balance upload, field mapping, and Database merge.

The IR Status workspace keeps using the existing Central Database lookup
connection, while optionally enriching/mapping fields from an uploaded
"Current Balance" report.  Which output fields come from the Database and
which come from Current Balance is fully configurable and persisted as JSON.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import sqlite3
import threading
from copy import copy
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from werkzeug.utils import secure_filename

from core.security import sanitize_formula_value
from core.storage import atomic_write_json, read_json_safe
from processes.ir_unbill.constants import DATABASE_COLUMNS
from processes.ir_unbill.helpers import (
    _clean_str,
    _find_col_by_aliases,
    _find_msisdn_col,
    _format_msisdn,
    is_card_expired,
)

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
_DEFAULT_IR_STATUS_DIR = DATA_DIR / "ir_status"
IR_STATUS_DIR = _DEFAULT_IR_STATUS_DIR
CURRENT_BALANCE_DIR = IR_STATUS_DIR / "current_balance"
CONFIG_FILE = IR_STATUS_DIR / "field_mapping.json"
MANIFEST_FILE = IR_STATUS_DIR / "manifest.json"

_DEFAULT_CONFIG_FILE = CONFIG_FILE
_DEFAULT_MANIFEST_FILE = MANIFEST_FILE
_DEFAULT_CURRENT_BALANCE_DIR = CURRENT_BALANCE_DIR

ALLOWED_REPORT_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".csv", ".txt", ".tsv"}
TEMPLATE_ALLOWED_EXTENSIONS = {".xlsx", ".xlsm", ".xltx"}
VALID_SOURCES = {"database", "current_balance", "manual"}
SOURCE_LABELS = {
    "database": "Database",
    "current_balance": "Current Balance",
    "manual": "Manual",
}

# Fields that are provided manually by the team rather than looked up from the
# Database or Current Balance report. They default to the Manual source and can
# still be remapped to Database/Current Balance from the Rules page if needed.
MANUAL_DEFAULT_FIELD_KEYS = {
    "hlr_status",
    "cbs_status",
    "ir_data_plan",
    "write_off_amount",
    "open_invoices",
    "barring_reason",
}

# Built-in fallback download template (the M_IR Status.xlsx layout attached by the user).
DEFAULT_TEMPLATE_FILE = Path(__file__).resolve().parent / "templates" / "M_IR Status.xlsx"
DEFAULT_TEMPLATE_FILENAME = "M_IR Status.xlsx"

# Header aliases used to map a downloaded/uploaded template's header row to IR Status fields.
TEMPLATE_HEADER_ALIASES: Dict[str, List[str]] = {
    "msisdn": ["MSISDN", "Mobile", "Mobile No", "Subscriber No", "Service No", "MSISDN No"],
    "company_name": [
        "Name",
        "Company Name",
        "Company/Owner Name",
        "Customer Name",
        "C. Holder Name",
        "Owner Name",
        "Account Name",
        "Subscriber Name",
    ],
    "ir_service_status": [
        "IR Service Status",
        "IR Status",
        "Service Status",
        "SUB_STATUS",
        "Subscriber Status",
        "Connection Status",
        "Line Status",
    ],
    "hlr_status": ["HLR Status", "HLR Status (Roaming)", "HLR", "HLR_STATUS"],
    "cbs_status": [
        "CBS Status",
        "Roaming CBS Bill Summery Status",
        "Roaming CBS Bill Summary Status",
        "CBS Bill Summary Status",
        "CBS_STATUS",
        "Roaming CBS Status",
    ],
    "ir_data_plan": ["IR Pack", "IR Data Plan", "Data Plan", "Plan", "Package", "IR_DATA_PLAN"],
    "current_balance": [
        "IR CB",
        "Current Balance BDT",
        "Current Balance",
        "Balance",
        "CB",
        "ACCT_CUR_BALANCE",
        "CUR_BALANCE",
        "Closing Balance",
    ],
    "ir_unbilled": [
        "IR UB",
        "IR Unbilled BDT",
        "IR Unbilled",
        "Unbilled BDT",
        "Unbilled Amount",
        "Unbilled",
        "UNBILLED_AMOUNT",
        "UB",
    ],
    "credit_exposure": [
        "Credit Exp.",
        "Credit Exp",
        "Credit Exposure BDT",
        "Credit Exposure",
        "Total Credit Exposure",
        "CREDIT_EXPOSURE",
        "Exposure",
    ],
    "deposit_amount": [
        "DEPOSIT",
        "Deposit Amount",
        "Security Deposit",
        "SD Amount",
        "DEPOSIT_AMOUNT",
        "Deposit",
    ],
    "initial_credit_limit": [
        "IR LIMIT",
        "Initial Credit Limit",
        "Initial Limit",
        "Credit Limit",
        "INITIAL_CREDIT_LIMIT",
        "CREDIT_LIMIT",
        "IR Limit",
    ],
    "total_credit_limit": [
        "Total Credit Limit",
        "Total Credit Limit (SD+ Initial Limit)",
        "TOTAL_CREDIT_LIMIT",
        "Total Limit",
    ],
    "write_off_amount": [
        "Write Off",
        "Write Off Amount",
        "Write Off Amount (If Any)",
        "WRITE_OFF",
        "Write_Off_Amount",
    ],
    "open_invoices": [
        "No. of Open Invoices",
        "Number of open invoices",
        "Open Invoices",
        "Open Invoice",
        "Open Invoice Count",
        "OPEN_INVOICES",
    ],
    "card_no": ["Card No", "Card Number", "Card", "CARD_NO"],
    "expiry": ["Expiry", "Expiry Date", "Card Expiry", "EXPIRY"],
    "bank": ["Bank", "Bank Name", "BANK", "Issuing Bank"],
    "barring_reason": ["Barring Reason", "Barred Reason", "Barring_Reason", "Reason"],
    "card_status": [
        "Card/Deduction Status",
        "Card Status",
        "Deduction Status",
        "Card Deduction Status",
        "CARD_STATUS",
    ],
}

TEMPLATE_DEFAULT_HEADERS = [
    "MSISDN",
    "Name",
    "HLR Status",
    "CBS Status",
    "IR Pack",
    "IR CB",
    "IR UB",
    "Credit Exp.",
    "DEPOSIT",
    "IR LIMIT",
    "Total Credit Limit",
    "Write Off",
    "No. of Open Invoices",
    "Card No",
    "Expiry",
    "Bank",
]

NUMERIC_EXPORT_FIELDS = {
    "current_balance",
    "ir_unbilled",
    "credit_exposure",
    "write_off_amount",
    "deposit_amount",
    "initial_credit_limit",
    "total_credit_limit",
    "open_invoices",
}

# Many Current Balance extracts expose only TOTAL_CREDIT_LIMIT and DEPOSIT_AMOUNT
# (where Total = Deposit + Initial).  This virtual column lets users pick the
# derived Initial Credit Limit just like a real source column.
DERIVED_INITIAL_CREDIT_LIMIT = "Initial Credit Limit (Total Credit Limit - Deposit)"
TOTAL_CREDIT_LIMIT_ALIASES = [
    "Total Credit Limit (SD+ Initial Limit)",
    "Total Credit Limit",
    "TOTAL_CREDIT_LIMIT",
    "Total Limit",
]
DEPOSIT_AMOUNT_ALIASES = [
    "Deposit Amount",
    "DEPOSIT_AMOUNT",
    "Security Deposit",
    "SD Amount",
    "DEPOSIT",
    "Deposit",
]
EXPLICIT_INITIAL_LIMIT_ALIASES = [
    "Initial Credit Limit",
    "INITIAL_CREDIT_LIMIT",
    "Initial Limit",
    "Credit Limit (Initial)",
    "CREDIT_LIMIT",
    "Credit Limit",
]

# Ordered output fields for the IR Status report / email table.
FIELD_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "key": "msisdn",
        "label": "MSISDN",
        "default_source": "database",
        "database_column": "MSISDN",
        "current_balance_column": "",
        "default": "",
        "aliases": ["MSISDN", "Mobile", "Mobile No", "Phone", "Subscriber No", "Service No"],
    },
    {
        "key": "company_name",
        "label": "Company/Owner Name",
        "default_source": "database",
        "database_column": "Company Name",
        "current_balance_column": "",
        "default": "",
        "aliases": [
            "Company Name",
            "Company/Owner Name",
            "C. Holder Name",
            "Account Name",
            "Owner Name",
            "Customer Name",
        ],
    },
    {
        "key": "ir_service_status",
        "label": "IR Service Status",
        "default_source": "current_balance",
        "database_column": "",
        "current_balance_column": "",
        "default": "Active",
        "aliases": [
            "IR Service Status",
            "IR Status",
            "Service Status",
            "SUB_STATUS",
            "Subscriber Status",
            "Connection Status",
            "Line Status",
            "Status",
        ],
    },
    {
        "key": "hlr_status",
        "label": "HLR Status (Roaming)",
        "default_source": "manual",
        "database_column": "",
        "current_balance_column": "",
        "default": "Active",
        "aliases": ["HLR Status (Roaming)", "HLR Status", "HLR_STATUS", "HLR"],
    },
    {
        "key": "cbs_status",
        "label": "Roaming CBS Bill Summery Status",
        "default_source": "manual",
        "database_column": "",
        "current_balance_column": "",
        "default": "Active",
        "aliases": [
            "Roaming CBS Bill Summery Status",
            "CBS Status",
            "CBS Bill Summary Status",
            "CBS_STATUS",
            "Roaming CBS Status",
        ],
    },
    {
        "key": "ir_data_plan",
        "label": "IR Data Plan",
        "default_source": "manual",
        "database_column": "",
        "current_balance_column": "",
        "default": "RoamData_weekly_4GB+30min_tk1399_CP",
        "aliases": ["IR Data Plan", "Data Plan", "IR_DATA_PLAN", "Plan", "Package"],
    },
    {
        "key": "current_balance",
        "label": "Current Balance BDT",
        "default_source": "current_balance",
        "database_column": "",
        "current_balance_column": "",
        "default": "0",
        "aliases": [
            "Current Balance BDT",
            "Current Balance",
            "ACCT_CUR_BALANCE",
            "CUR_BALANCE",
            "Closing Balance",
            "Outstanding Balance",
            "Balance",
            "Outstanding",
        ],
    },
    {
        "key": "ir_unbilled",
        "label": "IR Unbilled BDT",
        "default_source": "current_balance",
        "database_column": "",
        "current_balance_column": "",
        "default": "0",
        "aliases": [
            "IR Unbilled BDT",
            "IR Unbilled",
            "Unbilled Amount",
            "UNBILLED_AMOUNT",
            "Unbilled",
            "UNBILLED",
            "Unbilled BDT",
        ],
    },
    {
        "key": "credit_exposure",
        "label": "Credit Exposure BDT",
        "default_source": "current_balance",
        "database_column": "",
        "current_balance_column": "",
        "default": "0",
        "aliases": [
            "Credit Exposure BDT",
            "Credit Exposure",
            "CREDIT_EXPOSURE",
            "Total Credit Exposure",
            "Exposure",
        ],
    },
    {
        "key": "write_off_amount",
        "label": "Write Off Amount (If Any)",
        "default_source": "manual",
        "database_column": "",
        "current_balance_column": "",
        "default": "N/A",
        "aliases": [
            "Write Off Amount (If Any)",
            "Write Off Amount",
            "Write Off",
            "WRITE_OFF",
            "Write_Off_Amount",
        ],
    },
    {
        "key": "initial_credit_limit",
        "label": "Initial Credit Limit",
        "default_source": "current_balance",
        "database_column": "",
        "current_balance_column": "",
        "default": "5000",
        "aliases": [
            "Initial Credit Limit",
            "CREDIT_LIMIT",
            "Credit Limit",
            "Initial Limit",
            "INITIAL_CREDIT_LIMIT",
            "Credit Limit (Initial)",
        ],
    },
    {
        "key": "deposit_amount",
        "label": "Deposit Amount",
        "default_source": "current_balance",
        "database_column": "",
        "current_balance_column": "",
        "default": "0",
        "aliases": [
            "Deposit Amount",
            "DEPOSIT",
            "Deposit",
            "Security Deposit",
            "SD",
            "SD Amount",
        ],
    },
    {
        "key": "total_credit_limit",
        "label": "Total Credit Limit (SD+ Initial Limit)",
        "default_source": "database",
        "database_column": "",
        "current_balance_column": "",
        "default": "5000",
        "aliases": [
            "Total Credit Limit (SD+ Initial Limit)",
            "Total Credit Limit",
            "TOTAL_CREDIT_LIMIT",
            "Total Limit",
        ],
    },
    {
        "key": "card_no",
        "label": "Card No",
        "default_source": "database",
        "database_column": "Card No",
        "current_balance_column": "",
        "default": "",
        "aliases": ["Card No", "Card Number", "Card", "CARD_NO"],
    },
    {
        "key": "expiry",
        "label": "Expiry",
        "default_source": "database",
        "database_column": "Expiry",
        "current_balance_column": "",
        "default": "N/A",
        "aliases": ["Expiry", "Expiry Date", "Card Expiry", "EXPIRY", "Exp"],
    },
    {
        "key": "bank",
        "label": "Bank",
        "default_source": "database",
        "database_column": "BANK",
        "current_balance_column": "",
        "default": "N/A",
        "aliases": ["BANK", "Bank Name", "Issuing Bank", "Bank"],
    },
    {
        "key": "open_invoices",
        "label": "Number of open invoices",
        "default_source": "manual",
        "database_column": "",
        "current_balance_column": "",
        "default": "0",
        "aliases": [
            "Number of open invoices",
            "Open Invoices",
            "Open Invoice Count",
            "OPEN_INVOICES",
            "No of Open Invoice",
        ],
    },
    {
        "key": "barring_reason",
        "label": "Barring Reason",
        "default_source": "manual",
        "database_column": "",
        "current_balance_column": "",
        "default": "N/A",
        "aliases": ["Barring Reason", "Barred Reason", "Barring_Reason", "Reason"],
    },
    {
        "key": "card_status",
        "label": "Card/Deduction Status",
        "default_source": "database",
        "database_column": "Card/Deduction Status",
        "current_balance_column": "",
        "default": "Active",
        "aliases": [
            "Card/Deduction Status",
            "Card Status",
            "Card Deduction Status",
            "CARD_STATUS",
        ],
    },
]

FIELD_BY_KEY: Dict[str, Dict[str, Any]] = {f["key"]: f for f in FIELD_DEFINITIONS}
REQUIRED_CURRENT_BALANCE_FIELDS = [
    "ir_service_status",
    "current_balance",
    "ir_unbilled",
    "credit_exposure",
    "initial_credit_limit",
    "deposit_amount",
]


def default_field_mapping() -> Dict[str, Dict[str, Any]]:
    """Return a fresh copy of the default field-source/column mapping."""
    mapping: Dict[str, Dict[str, Any]] = {}
    for definition in FIELD_DEFINITIONS:
        source = definition["default_source"]
        if source == "database":
            column = definition["database_column"]
        elif source == "current_balance":
            column = definition["current_balance_column"]
        else:
            column = ""
        mapping[definition["key"]] = {
            "source": source,
            "column": column,
            "database_column": definition["database_column"],
            "current_balance_column": definition["current_balance_column"],
            "default": definition["default"],
            "manual_value": definition.get("manual_value", definition.get("default", "")),
            "enabled": True,
        }
    return mapping


_TEMPLATE_HEADER_ALIAS_LOOKUP: Dict[str, str] = {}
for _field_key, _aliases in TEMPLATE_HEADER_ALIASES.items():
    for _alias in _aliases:
        _TEMPLATE_HEADER_ALIAS_LOOKUP[re.sub(r"[^a-z0-9]", "", str(_alias or "").lower())] = _field_key

# Process-level thread-safe caches keyed by (path, mtime_ns, size) to avoid
# re-parsing multi-hundred-MB index JSONs, databases, and template workbooks on
# every request while guaranteeing immediate invalidation when files change.
_CACHE_LOCK = threading.Lock()
_CB_INDEX_GLOBAL_CACHE: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
_DB_COLUMNS_GLOBAL_CACHE: Dict[Tuple[str, int, int], List[str]] = {}
_DB_LOOKUP_GLOBAL_CACHE: Dict[Tuple[str, int, int], Dict[str, Dict[str, Any]]] = {}
_TEMPLATE_INSPECT_GLOBAL_CACHE: Dict[Tuple[str, int, int, str, str], Dict[str, Any]] = {}


def _file_sig(path: Path) -> Optional[Tuple[str, int, int]]:
    try:
        st = path.stat()
        return (str(path.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def resolve_template_field_key(header: Any) -> Optional[str]:
    """Return the IR Status field key matching a template header label."""
    key = _normalize_column_name(header)
    if not key:
        return None
    return _TEMPLATE_HEADER_ALIAS_LOOKUP.get(key)


def normalize_msisdn(value: Any) -> str:
    """Normalize a Bangladesh mobile number to 8801XXXXXXXXX."""
    raw = _clean_str(value)
    if not raw:
        return ""
    norm = _format_msisdn(raw)
    digits = re.sub(r"\D", "", raw)
    if norm and re.match(r"^8801[3-9]\d{8}$", norm):
        return norm
    if len(digits) >= 10:
        last10 = digits[-10:]
        if re.match(r"^1[3-9]\d{8}$", last10):
            return "880" + last10
    return norm or digits


def _clean_cell(value: Any) -> str:
    """Convert a spreadsheet cell to a clean string without NaN artifacts."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return str(int(value))
        return str(value)
    text = _clean_str(value)
    if text.lower() in ("nan", "none", "nat"):
        return ""
    return text


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Parse a numeric cell (possibly with commas/currency text) into Decimal."""
    text = _clean_cell(value).replace(",", "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        match = re.search(r"-?\d+(?:\.\d+)?", text)
        if not match:
            return None
        try:
            return Decimal(match.group(0))
        except (InvalidOperation, ValueError):
            return None


def _format_decimal(value: Decimal) -> str:
    """Format a Decimal without float artifacts or scientific notation."""
    if value == 0:
        return "0"
    if value == value.to_integral_value():
        return format(value.quantize(Decimal(1)), "f")
    return format(value.normalize(), "f")


def _normalize_column_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _normalize_source(value: Any) -> Optional[str]:
    if value is None:
        return None
    raw = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if raw in ("database", "db", "database_hub", "master_database", "central_database"):
        return "database"
    if raw in (
        "current_balance",
        "currentbalance",
        "cb",
        "balance",
        "current_balance_report",
        "current_bal",
    ):
        return "current_balance"
    if raw in (
        "manual",
        "manual_value",
        "manual_input",
        "manual_entry",
        "manual_text",
        "fixed",
        "fixed_value",
        "constant",
        "static",
        "text",
    ):
        return "manual"
    return None


class IRStatusService:
    """Manage Current Balance uploads, field mapping config, and merged lookups."""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self._base_dir = Path(base_dir) if base_dir else None
        self._db_df_loaded = False
        self._db_df: Optional[pd.DataFrame] = None
        self._cb_index_cache: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------
    # Paths / storage helpers
    # ------------------------------------------------------------------
    def _base_path(self) -> Path:
        if self._base_dir is not None:
            return self._base_dir
        current = Path(IR_STATUS_DIR)
        if current != _DEFAULT_IR_STATUS_DIR:
            return current
        return _DEFAULT_IR_STATUS_DIR

    def _cb_dir(self) -> Path:
        if self._base_dir is None and Path(CURRENT_BALANCE_DIR) != _DEFAULT_CURRENT_BALANCE_DIR:
            return Path(CURRENT_BALANCE_DIR)
        return self._base_path() / "current_balance"

    def _config_path(self) -> Path:
        if self._base_dir is None and Path(CONFIG_FILE) != _DEFAULT_CONFIG_FILE:
            return Path(CONFIG_FILE)
        return self._base_path() / "field_mapping.json"

    def _manifest_path(self) -> Path:
        if self._base_dir is None and Path(MANIFEST_FILE) != _DEFAULT_MANIFEST_FILE:
            return Path(MANIFEST_FILE)
        return self._base_path() / "manifest.json"

    def _index_path(self) -> Path:
        return self._cb_dir() / "current_balance_index.json"

    def _cb_db_path(self) -> Path:
        return self._cb_dir() / "current_balance.db"

    def _template_dir(self) -> Path:
        return self._base_path() / "template"

    def _ensure_dirs(self) -> None:
        self._base_path().mkdir(parents=True, exist_ok=True)
        self._cb_dir().mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Manifest
    # ------------------------------------------------------------------
    def get_manifest(self) -> Dict[str, Any]:
        data = read_json_safe(self._manifest_path(), {"current_balance": None})
        if not isinstance(data, dict):
            data = {"current_balance": None}
        data.setdefault("current_balance", None)
        return data

    def _save_manifest(self, manifest: Dict[str, Any]) -> None:
        self._ensure_dirs()
        atomic_write_json(self._manifest_path(), manifest, indent=2, default=str)

    def get_current_balance_meta(self) -> Optional[Dict[str, Any]]:
        meta = self.get_manifest().get("current_balance")
        return meta if isinstance(meta, dict) else None

    # ------------------------------------------------------------------
    # Database connection (delegates to existing Central Database connection)
    # ------------------------------------------------------------------
    def _load_database_df(self) -> Optional[pd.DataFrame]:
        if self._db_df_loaded:
            return self._db_df
        self._db_df_loaded = True
        try:
            from processes.ir_unbill.service import IRUnbillService

            self._db_df = IRUnbillService().get_database_df()
        except Exception as exc:
            logger.warning("Could not load Central Database for IR Status: %s", exc)
            self._db_df = None
        return self._db_df

    def get_database_columns(self) -> List[str]:
        # Fast path: read only header row from Database.csv / Database.xlsx
        # without loading the entire workbook into memory.
        try:
            from processes.ir_unbill.service import DATABASE_DIR as _UNBILL_DB_DIR
            db_dir = Path(_UNBILL_DB_DIR)
            csv_path = db_dir / "Database.csv"
            if csv_path.is_file():
                sig = _file_sig(csv_path)
                if sig is not None:
                    with _CACHE_LOCK:
                        cached = _DB_COLUMNS_GLOBAL_CACHE.get(sig)
                    if cached is not None:
                        return list(cached)
                    with open(csv_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
                        header = next(csv.reader(f), [])
                    cols = [str(c).strip() for c in header if str(c).strip()]
                    if cols:
                        with _CACHE_LOCK:
                            _DB_COLUMNS_GLOBAL_CACHE.clear()
                            _DB_COLUMNS_GLOBAL_CACHE[sig] = list(cols)
                        return cols
            xlsx_path = db_dir / "Database.xlsx"
            if xlsx_path.is_file():
                sig = _file_sig(xlsx_path)
                if sig is not None:
                    with _CACHE_LOCK:
                        cached = _DB_COLUMNS_GLOBAL_CACHE.get(sig)
                    if cached is not None:
                        return list(cached)
                    wb = openpyxl.load_workbook(str(xlsx_path), read_only=True, data_only=True)
                    try:
                        ws = wb.active
                        first_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
                    finally:
                        wb.close()
                    cols = [str(c).strip() for c in first_row if c is not None and str(c).strip()]
                    if cols:
                        with _CACHE_LOCK:
                            _DB_COLUMNS_GLOBAL_CACHE.clear()
                            _DB_COLUMNS_GLOBAL_CACHE[sig] = list(cols)
                        return cols
        except Exception as exc:
            logger.debug("Fast DB header read skipped, falling back to full load: %s", exc)

        df = self._load_database_df()
        if df is not None and not df.empty:
            cols = [str(c).strip() for c in df.columns if str(c).strip()]
            if cols:
                return cols
        columns = list(DATABASE_COLUMNS)
        if "Brand" not in columns:
            columns.append("Brand")
        return columns

    # ------------------------------------------------------------------
    # Current Balance report upload / parsing
    # ------------------------------------------------------------------
    def _raw_current_balance_columns(self) -> List[str]:
        # Fast path: manifest.json (< 1 KB) already stores the exact uploaded
        # column list. Reading the 400+ MB current_balance_index.json just to
        # render /ir-status or /ir-status/rules caused multi-second page loads.
        meta = self.get_current_balance_meta()
        if isinstance(meta, dict) and isinstance(meta.get("columns"), list) and meta["columns"]:
            return [str(c) for c in meta["columns"] if str(c).strip()]
        if self._cb_db_path().is_file():
            cols = self._read_cb_columns_sqlite()
            if cols:
                return cols
        index_path = self._index_path()
        if not index_path.is_file():
            return []
        index = self._load_cb_index()
        return [str(c) for c in index.get("columns", []) if str(c).strip()]

    def _derived_initial_sources(self, raw_cols: List[str]) -> Tuple[str, str]:
        """Return (total_credit_limit_col, deposit_col) when Initial can be derived."""
        total_col = IRStatusService._resolve_column(
            raw_cols, "", TOTAL_CREDIT_LIMIT_ALIASES
        )
        deposit_col = IRStatusService._resolve_column(
            raw_cols, "", DEPOSIT_AMOUNT_ALIASES
        )
        if (
            total_col
            and deposit_col
            and total_col in raw_cols
            and deposit_col in raw_cols
            and total_col != deposit_col
        ):
            return total_col, deposit_col
        return "", ""

    def get_current_balance_columns(self) -> List[str]:
        raw_cols = self._raw_current_balance_columns()
        cols = list(raw_cols)
        total_col, deposit_col = self._derived_initial_sources(raw_cols)
        if total_col and deposit_col and DERIVED_INITIAL_CREDIT_LIMIT not in cols:
            cols.append(DERIVED_INITIAL_CREDIT_LIMIT)
        return cols

    def _resolve_initial_credit_column(
        self, raw_cols: List[str], configured: str
    ) -> str:
        """Resolve Initial Credit Limit, preferring an explicit column over derivation."""
        configured = str(configured or "").strip()
        if configured == DERIVED_INITIAL_CREDIT_LIMIT:
            total_col, deposit_col = self._derived_initial_sources(raw_cols)
            if total_col and deposit_col:
                return DERIVED_INITIAL_CREDIT_LIMIT
            # The new report no longer supports derivation; fall through to auto-detect.
            configured = ""
        if configured:
            for col in raw_cols:
                if str(col).strip().lower() == configured.lower():
                    return col

        # 1) Exact normalized match against explicit "Initial" aliases / exact CREDIT_LIMIT.
        #    (Never let CREDIT_LIMIT substring-match TOTAL_CREDIT_LIMIT.)
        normalized_cols = {_normalize_column_name(col): col for col in raw_cols}
        for alias in EXPLICIT_INITIAL_LIMIT_ALIASES:
            key = _normalize_column_name(alias)
            if key in normalized_cols:
                return normalized_cols[key]

        # 2) Substring match only for descriptive aliases that explicitly mean Initial.
        descriptive_aliases = [
            "Initial Credit Limit",
            "INITIAL_CREDIT_LIMIT",
            "Initial Limit",
            "Credit Limit (Initial)",
        ]
        for alias in descriptive_aliases:
            key = _normalize_column_name(alias)
            if len(key) < 8:
                continue
            for norm_col, orig_col in normalized_cols.items():
                if key in norm_col or norm_col in key:
                    return orig_col

        # 3) Derive Initial = TOTAL_CREDIT_LIMIT - DEPOSIT_AMOUNT when both exist.
        total_col, deposit_col = self._derived_initial_sources(raw_cols)
        if total_col and deposit_col:
            return DERIVED_INITIAL_CREDIT_LIMIT
        return ""

    def _read_report_dataframe(self, path: Path, password: Optional[str] = None) -> pd.DataFrame:
        ext = path.suffix.lower()
        errors: List[str] = []
        df: Optional[pd.DataFrame] = None

        def _normalize_headers(frame: pd.DataFrame) -> pd.DataFrame:
            frame = frame.dropna(how="all").dropna(axis=1, how="all")
            frame.columns = [re.sub(r"^\ufeff", "", str(c)).strip() for c in frame.columns]
            return frame

        if ext in (".csv", ".txt", ".tsv"):
            detected_sep: Optional[str] = "\t" if ext == ".tsv" else None
            if detected_sep is None:
                try:
                    with open(path, "r", encoding="utf-8-sig", errors="replace") as sample_f:
                        sample = sample_f.read(4096)
                    if sample:
                        first_line = sample.splitlines()[0] if sample.splitlines() else ""
                        if "," in first_line and "\t" not in first_line:
                            detected_sep = ","
                        elif "\t" in first_line and "," not in first_line:
                            detected_sep = "\t"
                        else:
                            detected_sep = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
                except Exception:
                    detected_sep = None

            for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252", "utf-16"):
                try:
                    if detected_sep:
                        try:
                            df = _normalize_headers(
                                pd.read_csv(
                                    path,
                                    sep=detected_sep,
                                    engine="c",
                                    encoding=enc,
                                    dtype=object,
                                    low_memory=False,
                                )
                            )
                            break
                        except Exception:
                            pass
                    df = _normalize_headers(
                        pd.read_csv(path, sep=None, engine="python", encoding=enc, dtype=object)
                    )
                    break
                except Exception as exc:
                    errors.append(str(exc))
        else:
            try:
                df = _normalize_headers(pd.read_excel(path, sheet_name=0, dtype=object))
            except Exception as exc:
                errors.append(str(exc))

        # If the first row was a report title/preamble, delegate to the resilient
        # IR Unbill reader which handles password-protected and disguised files.
        needs_fallback = df is None
        if df is not None and len(df.columns):
            unnamed = sum(1 for c in df.columns if str(c).startswith("Unnamed:"))
            if unnamed >= max(1, len(df.columns) // 2):
                needs_fallback = True
        if needs_fallback:
            try:
                from processes.ir_unbill.service import IRUnbillService

                fallback_df = IRUnbillService().read_dataframe(path, password=password)
                if fallback_df is not None:
                    df = _normalize_headers(fallback_df)
            except Exception as exc:
                errors.append(str(exc))

        if df is None:
            detail = errors[-1] if errors else "Unknown parsing error"
            raise ValueError(f"Could not read Current Balance report '{path.name}': {detail}")
        return df

    def upload_current_balance(
        self,
        file_obj: Any,
        password: Optional[str] = None,
        override_filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save, parse, normalize, and index an uploaded Current Balance report."""
        raw_filename = override_filename or getattr(file_obj, "filename", "") or "current_balance.xlsx"
        original_filename = Path(str(raw_filename)).name
        ext = Path(original_filename).suffix.lower()
        if ext not in ALLOWED_REPORT_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_REPORT_EXTENSIONS))
            raise ValueError(f"Format '{ext or 'unknown'}' not supported. Allowed formats: {allowed}.")

        self._ensure_dirs()
        safe_stem = secure_filename(Path(original_filename).stem) or "current_balance"
        temp_path = self._cb_dir() / f".upload_{safe_stem}_{datetime.now().strftime('%Y%m%d%H%M%S%f')}{ext}"
        try:
            file_obj.save(str(temp_path))
            df = self._read_report_dataframe(temp_path, password=password)
            if df is None or df.empty:
                raise ValueError("The uploaded Current Balance report contains no data rows.")

            columns = [str(c).strip() for c in df.columns]
            msisdn_col = _find_msisdn_col(columns, df)

            def _looks_like_phone(value: Any) -> bool:
                digits = re.sub(r"\D", "", _clean_str(value))
                return bool(re.match(r"^(?:8801[3-9]\d{8}|01[3-9]\d{8}|1[3-9]\d{8})$", digits))

            def _column_has_phones(col: str) -> bool:
                if col not in df.columns:
                    return False
                return any(_looks_like_phone(v) for v in df[col].head(50).tolist())

            if not msisdn_col or not _column_has_phones(msisdn_col):
                # Header may be non-standard (e.g. a title row or custom label); fall back
                # to the first column that actually contains valid mobile numbers.
                detected = next((col for col in columns if _column_has_phones(col)), "")
                if detected:
                    msisdn_col = detected
                else:
                    raise ValueError(
                        "Could not detect an MSISDN column in the Current Balance report "
                        "(expected 10–13 digit mobile numbers)."
                    )

            rows: Dict[str, Dict[str, str]] = {}
            raw_row_count = 0
            duplicate_count = 0
            col_names = [str(c).strip() for c in df.columns]
            msisdn_idx = col_names.index(msisdn_col) if msisdn_col in col_names else 0
            for tup in df.itertuples(index=False, name=None):
                raw_msisdn = tup[msisdn_idx]
                norm = normalize_msisdn(raw_msisdn)
                if not norm:
                    continue
                raw_row_count += 1
                record = {col_names[i]: _clean_cell(tup[i]) for i in range(len(col_names))}
                if norm in rows:
                    duplicate_count += 1
                    existing = rows[norm]
                    for col_key, col_val in record.items():
                        if col_val:
                            existing[col_key] = col_val
                else:
                    rows[norm] = record

            if not rows:
                raise ValueError("No valid MSISDN records were found in the Current Balance report.")
            if not any(len(re.sub(r"\D", "", str(key))) >= 10 for key in rows):
                raise ValueError(
                    "Could not detect a valid MSISDN column in the Current Balance report "
                    "(expected 10–13 digit mobile numbers)."
                )

            # Replace any previous stored report with the new one.
            final_name = f"current_balance{ext}"
            final_path = self._cb_dir() / final_name
            os.replace(str(temp_path), str(final_path))
            for old_file in self._cb_dir().glob("current_balance.*"):
                if old_file.name in (final_name, "current_balance_index.json", "current_balance.db"):
                    continue
                if old_file.suffix.lower() in ALLOWED_REPORT_EXTENSIONS:
                    try:
                        old_file.unlink()
                    except OSError:
                        pass

            uploaded_at = datetime.now().isoformat()
            file_size = final_path.stat().st_size
            self._write_cb_sqlite(columns, msisdn_col, rows, uploaded_at)
            # Remove any legacy giant JSON index so lookups always use the fast SQLite DB.
            legacy_index = self._index_path()
            if legacy_index.exists():
                try:
                    legacy_index.unlink()
                except OSError:
                    pass
            self._cb_index_cache = None
            with _CACHE_LOCK:
                _CB_INDEX_GLOBAL_CACHE.clear()

            meta = {
                "slot_key": "current_balance",
                "original_filename": original_filename,
                "stored_filename": final_name,
                "file_size": file_size,
                "size_formatted": self._format_size(file_size),
                "row_count": raw_row_count,
                "unique_count": len(rows),
                "duplicate_count": duplicate_count,
                "columns": columns,
                "msisdn_column": msisdn_col,
                "uploaded_at": uploaded_at,
            }
            manifest = self.get_manifest()
            manifest["current_balance"] = meta
            self._save_manifest(manifest)
            return meta
        except Exception:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass
            raise

    def delete_current_balance(self) -> bool:
        """Delete the uploaded Current Balance report and its normalized index."""
        manifest = self.get_manifest()
        meta = manifest.get("current_balance")
        removed = False
        if isinstance(meta, dict):
            stored = meta.get("stored_filename")
            if stored:
                target = self._cb_dir() / Path(str(stored)).name
                if target.exists():
                    try:
                        target.unlink()
                        removed = True
                    except OSError:
                        pass
        for idx_file in (self._cb_db_path(), self._index_path()):
            if idx_file.exists():
                try:
                    idx_file.unlink()
                    removed = True
                except OSError:
                    pass
        if meta:
            manifest["current_balance"] = None
            self._save_manifest(manifest)
            removed = True
        self._cb_index_cache = None
        with _CACHE_LOCK:
            _CB_INDEX_GLOBAL_CACHE.clear()
        return removed

    def _write_cb_sqlite(
        self,
        columns: List[str],
        msisdn_col: str,
        rows: Dict[str, Dict[str, str]],
        uploaded_at: str,
    ) -> None:
        """Atomically persist the Current Balance lookup index into SQLite for <2ms lookups."""
        db_path = self._cb_db_path()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = db_path.parent / f".current_balance_{os.getpid()}_{datetime.now().strftime('%Y%m%d%H%M%S%f')}.tmp.db"
        try:
            conn = sqlite3.connect(str(tmp_path))
            try:
                conn.execute("PRAGMA journal_mode=OFF")
                conn.execute("PRAGMA synchronous=OFF")
                conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
                conn.execute(
                    "CREATE TABLE records (msisdn TEXT PRIMARY KEY, last10 TEXT, data_json TEXT)"
                )
                conn.executemany(
                    "INSERT INTO meta (key, value) VALUES (?, ?)",
                    [
                        ("columns", json.dumps(columns, ensure_ascii=False)),
                        ("msisdn_column", str(msisdn_col or "")),
                        ("uploaded_at", str(uploaded_at or "")),
                    ],
                )
                batch: List[Tuple[str, str, str]] = []
                for norm, rec in rows.items():
                    digits = re.sub(r"\D", "", str(norm))
                    last10 = digits[-10:] if len(digits) >= 10 else digits
                    batch.append((str(norm), last10, json.dumps(rec, ensure_ascii=False, separators=(",", ":"))))
                    if len(batch) >= 5000:
                        conn.executemany(
                            "INSERT OR REPLACE INTO records (msisdn, last10, data_json) VALUES (?, ?, ?)",
                            batch,
                        )
                        batch.clear()
                if batch:
                    conn.executemany(
                        "INSERT OR REPLACE INTO records (msisdn, last10, data_json) VALUES (?, ?, ?)",
                        batch,
                    )
                conn.execute("CREATE INDEX idx_cb_last10 ON records(last10)")
                conn.commit()
            finally:
                conn.close()
            os.replace(str(tmp_path), str(db_path))
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

    def _read_cb_columns_sqlite(self) -> List[str]:
        db_path = self._cb_db_path()
        if not db_path.is_file():
            return []
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                row = conn.execute("SELECT value FROM meta WHERE key = 'columns'").fetchone()
                if row and row[0]:
                    parsed = json.loads(row[0])
                    if isinstance(parsed, list):
                        return [str(c) for c in parsed if str(c).strip()]
            finally:
                conn.close()
        except Exception as exc:
            logger.debug("Could not read SQLite Current Balance columns: %s", exc)
        return []

    def _find_cb_record_sqlite(
        self, raw_query: Any, norm_msisdn: str = ""
    ) -> Optional[Dict[str, str]]:
        db_path = self._cb_db_path()
        if not db_path.is_file():
            return None
        candidates: List[str] = []
        if norm_msisdn:
            candidates.append(norm_msisdn)
        norm = normalize_msisdn(raw_query)
        if norm and norm not in candidates:
            candidates.append(norm)

        last10_candidates: List[str] = []
        for cand in (*candidates, str(raw_query or "")):
            digits = re.sub(r"\D", "", str(cand))
            if len(digits) >= 10:
                l10 = digits[-10:]
                if l10 not in last10_candidates:
                    last10_candidates.append(l10)

        try:
            conn = sqlite3.connect(str(db_path))
            try:
                for cand in candidates:
                    row = conn.execute(
                        "SELECT data_json FROM records WHERE msisdn = ? LIMIT 1", (cand,)
                    ).fetchone()
                    if row and row[0]:
                        return json.loads(row[0])
                for l10 in last10_candidates:
                    row = conn.execute(
                        "SELECT data_json FROM records WHERE last10 = ? LIMIT 1", (l10,)
                    ).fetchone()
                    if row and row[0]:
                        return json.loads(row[0])
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("SQLite Current Balance lookup failed: %s", exc)
        return None

    def _find_cb_records_sqlite_many(
        self, norms: List[str], last10s: List[str]
    ) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]:
        """Batch-fetch Current Balance records in a single SQLite connection."""
        by_msisdn: Dict[str, Dict[str, str]] = {}
        by_last10: Dict[str, Dict[str, str]] = {}
        db_path = self._cb_db_path()
        if not db_path.is_file() or (not norms and not last10s):
            return by_msisdn, by_last10

        unique_norms = list(dict.fromkeys(n for n in norms if n))
        unique_last10 = list(dict.fromkeys(l for l in last10s if l))
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                chunk_size = 400
                for i in range(0, len(unique_norms), chunk_size):
                    chunk = unique_norms[i : i + chunk_size]
                    placeholders = ",".join("?" for _ in chunk)
                    for m_val, l10_val, data_json in conn.execute(
                        f"SELECT msisdn, last10, data_json FROM records WHERE msisdn IN ({placeholders})",
                        chunk,
                    ):
                        rec = json.loads(data_json)
                        by_msisdn[m_val] = rec
                        if l10_val and l10_val not in by_last10:
                            by_last10[l10_val] = rec

                missing_last10 = [l for l in unique_last10 if l not in by_last10]
                for i in range(0, len(missing_last10), chunk_size):
                    chunk = missing_last10[i : i + chunk_size]
                    placeholders = ",".join("?" for _ in chunk)
                    for m_val, l10_val, data_json in conn.execute(
                        f"SELECT msisdn, last10, data_json FROM records WHERE last10 IN ({placeholders})",
                        chunk,
                    ):
                        rec = json.loads(data_json)
                        if m_val not in by_msisdn:
                            by_msisdn[m_val] = rec
                        if l10_val and l10_val not in by_last10:
                            by_last10[l10_val] = rec
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("SQLite bulk Current Balance lookup failed: %s", exc)
        return by_msisdn, by_last10

    def _load_cb_index(self) -> Dict[str, Any]:
        if self._cb_index_cache is not None:
            return self._cb_index_cache
        index_path = self._index_path()
        sig = _file_sig(index_path)
        if sig is not None:
            with _CACHE_LOCK:
                cached = _CB_INDEX_GLOBAL_CACHE.get(sig)
            if cached is not None:
                self._cb_index_cache = cached
                return cached
        payload = read_json_safe(index_path, None)
        if not isinstance(payload, dict) or not isinstance(payload.get("rows"), dict):
            payload = {"columns": [], "msisdn_column": "", "rows": {}, "uploaded_at": ""}
        rows = payload.get("rows") or {}
        by_last10: Dict[str, str] = {}
        for norm in rows:
            digits = re.sub(r"\D", "", str(norm))
            if len(digits) >= 10:
                by_last10.setdefault(digits[-10:], norm)
        payload["by_last10"] = by_last10
        if sig is not None:
            with _CACHE_LOCK:
                _CB_INDEX_GLOBAL_CACHE.clear()
                _CB_INDEX_GLOBAL_CACHE[sig] = payload
        self._cb_index_cache = payload
        return payload

    @staticmethod
    def _find_cb_record(
        cb_index: Dict[str, Any], raw_query: Any, norm_msisdn: str = ""
    ) -> Optional[Dict[str, str]]:
        rows = cb_index.get("rows") or {}
        if not rows:
            return None
        candidates = []
        if norm_msisdn:
            candidates.append(norm_msisdn)
        norm = normalize_msisdn(raw_query)
        if norm:
            candidates.append(norm)
        for cand in candidates:
            if cand in rows:
                return rows[cand]
        for cand in candidates:
            digits = re.sub(r"\D", "", str(cand))
            if len(digits) >= 10:
                key = (cb_index.get("by_last10") or {}).get(digits[-10:])
                if key and key in rows:
                    return rows[key]
        digits = re.sub(r"\D", "", str(raw_query))
        if len(digits) >= 10:
            key = (cb_index.get("by_last10") or {}).get(digits[-10:])
            if key and key in rows:
                return rows[key]
        return None

    # ------------------------------------------------------------------
    # Field mapping config
    # ------------------------------------------------------------------
    def load_config(self) -> Dict[str, Any]:
        """Load persisted IStatus field mapping, merged onto defaults."""
        mapping = default_field_mapping()
        raw = read_json_safe(self._config_path(), None)
        if raw is None:
            return {"fields": mapping, "updated_at": ""}
        if isinstance(raw, dict):
            fields_payload = raw.get("fields")
            if fields_payload is None:
                fields_payload = raw.get("mapping")
            if fields_payload is None:
                # A bare {field_key: {...}} object is also accepted.
                fields_payload = {k: v for k, v in raw.items() if k in FIELD_BY_KEY}
            self._apply_payload_to_mapping(mapping, fields_payload)
            # Backward compatibility: older saved configs marked the manual-only
            # columns as "database" with no column selected. Treat those as Manual.
            for key in MANUAL_DEFAULT_FIELD_KEYS:
                item = mapping.get(key)
                if not item or item.get("source") != "database":
                    continue
                if str(item.get("database_column") or "").strip():
                    continue
                if str(item.get("current_balance_column") or "").strip():
                    continue
                item["source"] = "manual"
                item["column"] = ""
            updated_at = str(raw.get("updated_at") or "")
        else:
            updated_at = ""
        return {"fields": mapping, "updated_at": updated_at}

    def _apply_payload_to_mapping(
        self, mapping: Dict[str, Dict[str, Any]], fields_payload: Any
    ) -> None:
        if fields_payload is None:
            return

        items: List[Tuple[Optional[str], Any]] = []
        if isinstance(fields_payload, dict):
            items = list(fields_payload.items())
        elif isinstance(fields_payload, list):
            items = [(None, item) for item in fields_payload]

        for key, raw_item in items:
            if not isinstance(raw_item, dict):
                # Also accept compact {field_key: "current_balance"} / {field_key: "Column Name"}
                if key and key in mapping and isinstance(raw_item, str):
                    raw_text = raw_item.strip()
                    compact_source = _normalize_source(raw_text)
                    if compact_source:
                        mapping[key]["source"] = compact_source
                        if compact_source == "database":
                            mapping[key]["column"] = mapping[key]["database_column"]
                        elif compact_source == "current_balance":
                            mapping[key]["column"] = mapping[key]["current_balance_column"]
                        else:
                            mapping[key]["column"] = ""
                    elif raw_text:
                        if mapping[key]["source"] == "current_balance":
                            mapping[key]["current_balance_column"] = raw_text
                        elif mapping[key]["source"] == "database":
                            mapping[key]["database_column"] = raw_text
                        else:
                            mapping[key]["manual_value"] = raw_text
                            mapping[key]["column"] = ""
                            continue
                        mapping[key]["column"] = raw_text
                continue
            item_key = str(raw_item.get("key") or raw_item.get("field") or raw_item.get("id") or key or "").strip()
            if item_key not in mapping:
                continue
            target = mapping[item_key]
            source = None
            for source_key in ("source", "from", "data_source", "source_type"):
                if source_key in raw_item:
                    source = _normalize_source(raw_item.get(source_key))
                    if source:
                        break
            if source:
                target["source"] = source

            column_val = None
            for col_key in ("column", "source_column", "selected_column", "mapped_column"):
                if col_key in raw_item and raw_item.get(col_key) is not None:
                    column_val = str(raw_item.get(col_key) or "").strip()
                    break

            db_col = None
            for db_key in ("database_column", "db_column", "database_field"):
                if db_key in raw_item and raw_item.get(db_key) is not None:
                    db_col = str(raw_item.get(db_key) or "").strip()
                    break
            cb_col = None
            for cb_key in ("current_balance_column", "cb_column", "balance_column", "current_balance_field"):
                if cb_key in raw_item and raw_item.get(cb_key) is not None:
                    cb_col = str(raw_item.get(cb_key) or "").strip()
                    break
            manual_val = None
            for mv_key in ("manual_value", "manual", "fixed_value", "manual_text"):
                if mv_key in raw_item and raw_item.get(mv_key) is not None:
                    manual_val = str(raw_item.get(mv_key))
                    break

            if db_col is not None:
                target["database_column"] = db_col
            if cb_col is not None:
                target["current_balance_column"] = cb_col

            effective_source = target["source"]
            if column_val is not None and effective_source in ("database", "current_balance"):
                if effective_source == "current_balance":
                    target["current_balance_column"] = column_val
                else:
                    target["database_column"] = column_val
                target["column"] = column_val

            if manual_val is not None:
                target["manual_value"] = manual_val

            if "default" in raw_item and raw_item.get("default") is not None:
                target["default"] = str(raw_item.get("default"))

            if "enabled" in raw_item and raw_item.get("enabled") is not None:
                raw_enabled = raw_item.get("enabled")
                if isinstance(raw_enabled, str):
                    target["enabled"] = raw_enabled.strip().lower() in (
                        "1",
                        "true",
                        "yes",
                        "on",
                        "enabled",
                        "active",
                    )
                else:
                    target["enabled"] = bool(raw_enabled)

            if target["source"] == "database":
                target["column"] = target["database_column"]
            elif target["source"] == "current_balance":
                target["column"] = target["current_balance_column"]
            else:
                target["column"] = ""

    def save_config(self, payload: Any) -> Dict[str, Any]:
        """Validate/normalize and atomically persist field mapping config."""
        mapping = self.load_config()["fields"]
        fields_payload = payload
        if isinstance(payload, dict):
            if "fields" in payload:
                fields_payload = payload.get("fields")
            elif "mapping" in payload:
                fields_payload = payload.get("mapping")
            elif isinstance(payload.get("config"), dict):
                nested = payload["config"]
                fields_payload = nested.get("fields", nested.get("mapping", nested))
        if fields_payload is None:
            fields_payload = {}
        self._apply_payload_to_mapping(mapping, fields_payload)
        updated_at = datetime.now().isoformat()
        config_doc = {"version": 1, "fields": mapping, "updated_at": updated_at}
        self._ensure_dirs()
        atomic_write_json(self._config_path(), config_doc, indent=2, default=str)
        return self.get_config_payload()

    def reset_config(self) -> Dict[str, Any]:
        mapping = default_field_mapping()
        updated_at = datetime.now().isoformat()
        config_doc = {"version": 1, "fields": mapping, "updated_at": updated_at}
        self._ensure_dirs()
        atomic_write_json(self._config_path(), config_doc, indent=2, default=str)
        return self.get_config_payload()

    @staticmethod
    def _resolve_column(
        available: List[str], configured: str, aliases: List[str]
    ) -> str:
        def _norm(text: Any) -> str:
            return re.sub(r"[^a-z0-9]", "", str(text).lower())

        configured = str(configured or "").strip()
        if configured:
            if configured in available:
                return configured
            for col in available:
                if str(col).strip().lower() == configured.lower():
                    return col
        if not available:
            return configured

        normalized_available = {_norm(col): col for col in available if _norm(col)}
        normalized_aliases = [(_norm(alias), alias) for alias in (aliases or []) if _norm(alias)]

        # 1) Exact normalized match (case / spaces / underscores / punctuation insensitive).
        for norm_alias, _ in normalized_aliases:
            if norm_alias in normalized_available:
                return normalized_available[norm_alias]

        # 2) Limited substring fallback for sufficiently descriptive aliases only.
        #    This avoids short aliases such as "SD" or "Exp" matching unrelated columns.
        for norm_alias, _ in normalized_aliases:
            if len(norm_alias) < 8:
                continue
            for norm_col, orig_col in normalized_available.items():
                if norm_alias in norm_col or norm_col in norm_alias:
                    return orig_col
        return configured

    def get_fields(self) -> List[Dict[str, Any]]:
        config = self.load_config()
        db_cols = self.get_database_columns()
        raw_cb_cols = self._raw_current_balance_columns()
        cb_cols = self.get_current_balance_columns()
        result: List[Dict[str, Any]] = []
        for definition in FIELD_DEFINITIONS:
            key = definition["key"]
            saved = config["fields"].get(key, default_field_mapping()[key])
            source = saved.get("source", definition["default_source"])
            if source not in VALID_SOURCES:
                source = definition["default_source"]
            db_col = saved.get("database_column", definition["database_column"])
            cb_col = saved.get("current_balance_column", definition["current_balance_column"])
            aliases = definition.get("aliases", [])
            resolved_db = self._resolve_column(db_cols, db_col, aliases)
            if key == "initial_credit_limit":
                resolved_cb = self._resolve_initial_credit_column(raw_cb_cols, cb_col)
            else:
                resolved_cb = self._resolve_column(raw_cb_cols, cb_col, aliases)
            if source == "database":
                effective_col = resolved_db
            elif source == "current_balance":
                effective_col = resolved_cb
            else:
                effective_col = ""
            raw_manual_value = saved.get(
                "manual_value",
                definition.get("manual_value", definition.get("default", "")),
            )
            manual_value = "" if raw_manual_value is None else str(raw_manual_value)
            saved_enabled = saved.get("enabled", True)
            if isinstance(saved_enabled, str):
                saved_enabled = saved_enabled.strip().lower() in ("1", "true", "yes", "on", "enabled")
            else:
                saved_enabled = bool(saved_enabled)
            cb_available = bool(
                resolved_cb
                and (
                    resolved_cb in raw_cb_cols
                    or (
                        key == "initial_credit_limit"
                        and resolved_cb == DERIVED_INITIAL_CREDIT_LIMIT
                        and DERIVED_INITIAL_CREDIT_LIMIT in cb_cols
                    )
                )
            )
            result.append(
                {
                    "key": key,
                    "label": definition["label"],
                    "source": source,
                    "source_label": SOURCE_LABELS.get(source, source),
                    "column": effective_col or "",
                    "database_column": resolved_db or db_col or "",
                    "current_balance_column": resolved_cb or cb_col or "",
                    "configured_column": effective_col or "",
                    "default": saved.get("default", definition.get("default", "")),
                    "manual_value": manual_value,
                    "enabled": saved_enabled,
                    "aliases": list(aliases),
                    "is_database_available": bool(resolved_db and resolved_db in db_cols),
                    "is_current_balance_available": cb_available,
                }
            )
        return result

    def get_config_payload(self) -> Dict[str, Any]:
        fields = self.get_fields()
        config_raw = self.load_config()
        fields_dict = {
            f["key"]: {
                "source": f["source"],
                "column": f["column"],
                "database_column": f["database_column"],
                "current_balance_column": f["current_balance_column"],
                "default": f["default"],
                "manual_value": f.get("manual_value", ""),
                "enabled": f.get("enabled", True),
            }
            for f in fields
        }
        template_info = self.get_template_info()
        return {
            "success": True,
            "fields": fields,
            "config": {
                "version": 1,
                "fields": fields_dict,
                "updated_at": config_raw.get("updated_at", ""),
            },
            "sources": [
                {"key": "database", "label": "Database"},
                {"key": "current_balance", "label": "Current Balance"},
                {"key": "manual", "label": "Manual"},
            ],
            "database_columns": self.get_database_columns(),
            "current_balance_columns": self.get_current_balance_columns(),
            "template": template_info,
            "output_columns": self.get_output_columns(fields=fields, template_info=template_info),
            "updated_at": config_raw.get("updated_at", ""),
        }

    # ------------------------------------------------------------------
    # Download template (M_IR Status.xlsx) management
    # ------------------------------------------------------------------
    def _inspect_template_workbook(
        self,
        wb: Any,
        preferred_sheet: Optional[str] = None,
        preferred_header_row: Optional[Any] = None,
    ) -> Dict[str, Any]:
        if preferred_sheet and preferred_sheet in getattr(wb, "sheetnames", []):
            ws = wb[preferred_sheet]
        else:
            ws = wb.active
        max_row = int(ws.max_row or 1)
        max_col = int(ws.max_column or 1)
        header_row: Optional[int] = None
        if preferred_header_row:
            try:
                candidate = int(preferred_header_row)
                if 1 <= candidate <= max_row:
                    header_row = candidate
            except (TypeError, ValueError):
                header_row = None
        if header_row is None:
            for r in range(1, min(max_row, 30) + 1):
                vals = [ws.cell(row=r, column=c).value for c in range(1, max_col + 1)]
                texts = [v for v in vals if v is not None and str(v).strip()]
                if not texts:
                    continue
                if any(resolve_template_field_key(v) for v in texts):
                    header_row = r
                    break
            if header_row is None:
                header_row = 1

        last_col = 0
        for c in range(1, max_col + 1):
            value = ws.cell(row=header_row, column=c).value
            if value is not None and str(value).strip():
                last_col = c
        columns: List[Dict[str, Any]] = []
        for c in range(1, last_col + 1):
            value = ws.cell(row=header_row, column=c).value
            text = "" if value is None else str(value).strip()
            columns.append(
                {
                    "index": c,
                    "header": text,
                    "field_key": resolve_template_field_key(text) if text else None,
                }
            )
        headers = [col["header"] for col in columns if col["header"]]
        return {
            "sheet_name": ws.title,
            "header_row": header_row,
            "columns": columns,
            "headers": headers,
            "max_column": last_col,
        }

    def _inspect_template_file(
        self,
        path: Path,
        preferred_sheet: Optional[str] = None,
        preferred_header_row: Optional[Any] = None,
    ) -> Dict[str, Any]:
        sig = _file_sig(path)
        cache_key = (
            sig[0],
            sig[1],
            sig[2],
            str(preferred_sheet or ""),
            str(preferred_header_row or ""),
        ) if sig is not None else None
        if cache_key is not None:
            with _CACHE_LOCK:
                cached = _TEMPLATE_INSPECT_GLOBAL_CACHE.get(cache_key)
            if cached is not None:
                return dict(cached)
        wb = openpyxl.load_workbook(str(path), data_only=True)
        try:
            inspected = self._inspect_template_workbook(wb, preferred_sheet, preferred_header_row)
        finally:
            try:
                wb.close()
            except Exception:
                pass
        if cache_key is not None:
            with _CACHE_LOCK:
                _TEMPLATE_INSPECT_GLOBAL_CACHE.clear()
                _TEMPLATE_INSPECT_GLOBAL_CACHE[cache_key] = dict(inspected)
        return inspected

    def get_template_meta(self) -> Optional[Dict[str, Any]]:
        meta = self.get_manifest().get("template")
        return meta if isinstance(meta, dict) else None

    def get_template_path(self) -> Optional[Path]:
        meta = self.get_template_meta()
        if meta and meta.get("stored_filename"):
            candidate = self._template_dir() / Path(str(meta["stored_filename"])).name
            if candidate.is_file():
                return candidate
        if DEFAULT_TEMPLATE_FILE.is_file():
            return DEFAULT_TEMPLATE_FILE
        return None

    def get_template_info(self) -> Dict[str, Any]:
        """Describe the active download template (uploaded or built-in M_IR Status.xlsx)."""
        meta = self.get_template_meta()
        if meta and meta.get("stored_filename"):
            stored = self._template_dir() / Path(str(meta["stored_filename"])).name
            if stored.is_file():
                info = dict(meta)
                info["is_default"] = False
                info["exists"] = True
                try:
                    inspected = self._inspect_template_file(
                        stored, meta.get("sheet_name"), meta.get("header_row")
                    )
                    info["columns"] = inspected["headers"]
                    info["column_map"] = [
                        {"header": c["header"], "field_key": c["field_key"] or ""}
                        for c in inspected["columns"]
                        if c["header"]
                    ]
                    info["sheet_name"] = inspected["sheet_name"]
                    info["header_row"] = inspected["header_row"]
                except Exception as exc:
                    logger.warning("Could not inspect uploaded IR Status template: %s", exc)
                return info
        if DEFAULT_TEMPLATE_FILE.is_file():
            info: Dict[str, Any] = {
                "original_filename": DEFAULT_TEMPLATE_FILENAME,
                "stored_filename": "",
                "is_default": True,
                "exists": True,
                "uploaded_at": "",
            }
            try:
                stat = DEFAULT_TEMPLATE_FILE.stat()
                info["file_size"] = stat.st_size
                info["size_formatted"] = self._format_size(stat.st_size)
                inspected = self._inspect_template_file(DEFAULT_TEMPLATE_FILE)
                info["columns"] = inspected["headers"]
                info["column_map"] = [
                    {"header": c["header"], "field_key": c["field_key"] or ""}
                    for c in inspected["columns"]
                    if c["header"]
                ]
                info["sheet_name"] = inspected["sheet_name"]
                info["header_row"] = inspected["header_row"]
            except Exception as exc:
                logger.warning("Could not inspect built-in IR Status template: %s", exc)
                info.setdefault("columns", [])
                info.setdefault("column_map", [])
            return info
        return {
            "original_filename": "",
            "stored_filename": "",
            "is_default": True,
            "exists": False,
            "columns": [],
            "column_map": [],
        }

    def upload_template(self, file_obj: Any) -> Dict[str, Any]:
        """Validate and store a custom download template in the rules section."""
        raw_filename = getattr(file_obj, "filename", "") or "M_IR Status.xlsx"
        original_filename = Path(str(raw_filename)).name
        ext = Path(original_filename).suffix.lower()
        if ext not in TEMPLATE_ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(TEMPLATE_ALLOWED_EXTENSIONS))
            raise ValueError(
                f"Template format '{ext or 'unknown'}' not supported. Allowed formats: {allowed}."
            )
        self._ensure_dirs()
        template_dir = self._template_dir()
        template_dir.mkdir(parents=True, exist_ok=True)
        temp_path = (
            template_dir
            / f".upload_template_{datetime.now().strftime('%Y%m%d%H%M%S%f')}{ext}"
        )
        try:
            file_obj.save(str(temp_path))
            try:
                inspected = self._inspect_template_file(temp_path)
            except Exception as exc:
                raise ValueError(f"Could not read template workbook: {exc}") from exc
            if not inspected["columns"] or not any(
                col.get("field_key") for col in inspected["columns"]
            ):
                raise ValueError(
                    "Could not recognize any IR Status column headers in the template. "
                    "Expected headers such as MSISDN, Name, HLR Status, IR CB, IR UB, "
                    "Credit Exp., DEPOSIT, IR LIMIT, etc."
                )

            final_name = f"template{ext}"
            final_path = template_dir / final_name
            os.replace(str(temp_path), str(final_path))
            for old in template_dir.glob("template.*"):
                if old.name == final_name:
                    continue
                try:
                    old.unlink()
                except OSError:
                    pass

            file_size = final_path.stat().st_size
            meta = {
                "original_filename": original_filename,
                "stored_filename": final_name,
                "file_size": file_size,
                "size_formatted": self._format_size(file_size),
                "uploaded_at": datetime.now().isoformat(),
                "sheet_name": inspected["sheet_name"],
                "header_row": inspected["header_row"],
                "columns": inspected["headers"],
                "column_map": [
                    {"header": c["header"], "field_key": c["field_key"] or ""}
                    for c in inspected["columns"]
                    if c["header"]
                ],
                "mapped_fields": sorted(
                    {c["field_key"] for c in inspected["columns"] if c.get("field_key")}
                ),
            }
            manifest = self.get_manifest()
            manifest["template"] = meta
            self._save_manifest(manifest)
            return meta
        except Exception:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass
            raise

    def delete_template(self) -> bool:
        """Remove the uploaded custom template and revert to the built-in M_IR Status.xlsx."""
        removed = False
        manifest = self.get_manifest()
        meta = manifest.get("template")
        if isinstance(meta, dict):
            stored = meta.get("stored_filename")
            if stored:
                target = self._template_dir() / Path(str(stored)).name
                if target.exists():
                    try:
                        target.unlink()
                        removed = True
                    except OSError:
                        pass
            manifest["template"] = None
            self._save_manifest(manifest)
            removed = True
        template_dir = self._template_dir()
        if template_dir.is_dir():
            for old in template_dir.glob("template.*"):
                try:
                    old.unlink()
                    removed = True
                except OSError:
                    pass
        return removed

    def set_field_enabled(self, key: str, enabled: bool) -> Dict[str, Any]:
        """Persist one-click field on/off state used by output tables and downloads."""
        key = str(key or "").strip()
        if key not in FIELD_BY_KEY:
            raise ValueError(f"Unknown IR Status field: '{key}'.")
        return self.save_config({"fields": [{"key": key, "enabled": bool(enabled)}]})

    def get_output_columns(
        self,
        fields: Optional[List[Dict[str, Any]]] = None,
        template_info: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Return enabled output columns in template order (extra enabled fields appended)."""
        fields = fields if fields is not None else self.get_fields()
        template_info = template_info if template_info is not None else self.get_template_info()
        field_by_key = {f["key"]: f for f in fields}
        result: List[Dict[str, Any]] = []
        seen = set()
        for col in template_info.get("column_map") or []:
            key = col.get("field_key")
            if not key or key in seen:
                continue
            field = field_by_key.get(key)
            if not field or not field.get("enabled", True):
                continue
            result.append(
                {"key": key, "label": col.get("header") or field.get("label") or key}
            )
            seen.add(key)
        for field in fields:
            key = field["key"]
            if not field.get("enabled", True) or key in seen:
                continue
            result.append({"key": key, "label": field.get("label") or key})
            seen.add(key)
        return result

    @staticmethod
    def _excel_cell_value(key: str, value: Any) -> Any:
        if value is None:
            return ""
        text = str(value).strip()
        if key in NUMERIC_EXPORT_FIELDS and re.fullmatch(r"-?\d+(?:\.\d+)?", text):
            try:
                if re.fullmatch(r"-?\d+", text):
                    return int(text)
                return float(text)
            except ValueError:
                pass
        return sanitize_formula_value(text)

    @staticmethod
    def _make_default_template_workbook():
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        thin = Side(style="thin", color="000000")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        header_fill = PatternFill(fill_type="solid", start_color="A6A6A6", end_color="A6A6A6")
        for idx, header in enumerate(TEMPLATE_DEFAULT_HEADERS, start=1):
            cell = ws.cell(row=1, column=idx, value=header)
            cell.font = Font(name="Calibri", size=10, bold=True)
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border
            ws.column_dimensions[get_column_letter(idx)].width = max(
                12, min(24, len(header) + 6)
            )
        return wb

    def export_template_workbook(
        self,
        items: Any,
        filename_hint: str = "",
        template_path: Optional[Path] = None,
        template_info: Optional[Dict[str, Any]] = None,
    ) -> Tuple[io.BytesIO, str]:
        """Fill the M_IR Status (or uploaded custom) template with lookup records.

        Only enabled fields are included; disabled template columns are removed and
        enabled fields missing from the template are appended to the right.
        """
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            items = []
        template_info = template_info if template_info is not None else self.get_template_info()
        path = template_path if template_path is not None else self.get_template_path()
        if path and Path(path).is_file():
            try:
                wb = openpyxl.load_workbook(str(path))
            except Exception as exc:
                logger.warning(
                    "Could not load IR Status template '%s' (%s); using fallback layout.",
                    path,
                    exc,
                )
                wb = self._make_default_template_workbook()
        else:
            wb = self._make_default_template_workbook()

        inspected = self._inspect_template_workbook(
            wb, template_info.get("sheet_name"), template_info.get("header_row")
        )
        ws = wb[inspected["sheet_name"]]
        header_row = inspected["header_row"]
        columns = inspected["columns"]
        if not columns:
            wb = self._make_default_template_workbook()
            inspected = self._inspect_template_workbook(wb)
            ws = wb[inspected["sheet_name"]]
            header_row = inspected["header_row"]
            columns = inspected["columns"]

        fields = self.get_fields()
        field_by_key = {f["key"]: f for f in fields}
        enabled_keys = {f["key"] for f in fields if f.get("enabled", True)}

        # Capture template styles/widths before editing the worksheet.
        first_header_cell = ws.cell(header_row, columns[0]["index"])
        header_style = copy(first_header_cell._style)
        col_widths: Dict[int, float] = {}
        max_existing_col = max(int(ws.max_column or 0), len(columns))
        for c in range(1, max_existing_col + 1):
            dim = ws.column_dimensions.get(get_column_letter(c))
            if dim is not None and dim.width:
                col_widths[c] = dim.width

        data_start = header_row + 1
        data_styles: Dict[int, Any] = {}
        fallback_data_style = None
        data_row_height = None
        if int(ws.max_row or 0) >= data_start:
            for col in columns:
                data_styles[col["index"]] = copy(
                    ws.cell(data_start, col["index"])._style
                )
            fallback_data_style = copy(ws.cell(data_start, columns[-1]["index"])._style)
            data_row_height = ws.row_dimensions[data_start].height
        else:
            dummy_wb = openpyxl.Workbook()
            dummy_cell = dummy_wb.active.cell(row=1, column=1)
            thin = Side(style="thin", color="000000")
            dummy_cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            dummy_cell.font = Font(name="Calibri", size=10)
            dummy_cell.alignment = Alignment(horizontal="center", vertical="center")
            fallback_data_style = copy(dummy_cell._style)

        # Remove sample/example data rows from the template.
        if int(ws.max_row or 0) > header_row:
            ws.delete_rows(header_row + 1, int(ws.max_row) - header_row)

        # Remove template columns mapped to disabled fields.
        kept_columns = []
        for col in columns:
            key = col.get("field_key")
            if key and key in field_by_key and key not in enabled_keys:
                continue
            kept_columns.append(col)
        kept_indices = {c["index"] for c in kept_columns}
        drop_indices = sorted(
            [c["index"] for c in columns if c["index"] not in kept_indices], reverse=True
        )
        for idx in drop_indices:
            ws.delete_cols(idx, 1)

        final_columns: List[Dict[str, Any]] = []
        for new_idx, col in enumerate(kept_columns, start=1):
            final_columns.append(
                {
                    "index": new_idx,
                    "orig_index": col["index"],
                    "header": col["header"],
                    "field_key": col.get("field_key"),
                }
            )
            if col["header"]:
                header_cell = ws.cell(header_row, new_idx)
                header_cell.value = col["header"]
        # Reset and re-apply column widths for the surviving template columns.
        for c in range(1, max_existing_col + len(fields) + 2):
            letter = get_column_letter(c)
            if letter in ws.column_dimensions:
                try:
                    ws.column_dimensions[letter].width = None
                except Exception:
                    pass
        for col in final_columns:
            width = col_widths.get(col["orig_index"])
            if width:
                ws.column_dimensions[get_column_letter(col["index"])].width = width

        # Append enabled fields that have no matching template column.
        mapped_template_keys = {
            c.get("field_key") for c in columns if c.get("field_key")
        }
        for field in fields:
            key = field["key"]
            if not field.get("enabled", True) or key in mapped_template_keys:
                continue
            new_idx = len(final_columns) + 1
            header_cell = ws.cell(header_row, new_idx, field.get("label") or key)
            try:
                header_cell._style = copy(header_style)
            except Exception:
                pass
            ws.column_dimensions[get_column_letter(new_idx)].width = max(
                16, min(30, len(str(field.get("label") or key)) + 4)
            )
            final_columns.append(
                {
                    "index": new_idx,
                    "orig_index": None,
                    "header": field.get("label") or key,
                    "field_key": key,
                }
            )

        # Write rows.
        for offset, item in enumerate(items):
            row_idx = header_row + 1 + offset
            if data_row_height:
                ws.row_dimensions[row_idx].height = data_row_height
            item_dict = item if isinstance(item, dict) else {}
            for col in final_columns:
                cell = ws.cell(row_idx, col["index"])
                key = col.get("field_key")
                if key:
                    if key == "card_no":
                        raw_value = (
                            item_dict.get("card_no_display")
                            or item_dict.get("card_no")
                            or ""
                        )
                    else:
                        raw_value = item_dict.get(key, "")
                    cell.value = self._excel_cell_value(key, raw_value)
                orig_idx = col.get("orig_index")
                style_src = data_styles.get(orig_idx) if orig_idx is not None else None
                try:
                    cell._style = copy(
                        style_src if style_src is not None else fallback_data_style
                    )
                except Exception:
                    pass

        bio = io.BytesIO()
        wb.save(bio)
        bio.seek(0)
        base_name = Path(
            str(template_info.get("original_filename") or DEFAULT_TEMPLATE_FILENAME)
        ).stem or "M_IR Status"
        hint = f"_{filename_hint}" if filename_hint else ""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return bio, f"{base_name}{hint}_{stamp}.xlsx"

    # ------------------------------------------------------------------
    # Lookup merging: Central Database + Current Balance field mapping
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_db_value(row: Dict[str, Any], column: str) -> str:
        if not column:
            return ""
        if column in row:
            return _clean_cell(row.get(column))
        lower = column.strip().lower()
        for k, v in row.items():
            if str(k).strip().lower() == lower:
                return _clean_cell(v)
        return ""

    @staticmethod
    def _make_card_display(card_raw: str) -> str:
        raw = str(card_raw or "").strip()
        digits = "".join(filter(str.isdigit, raw))
        if len(digits) >= 4:
            return f"**** {digits[-4:]}"
        return raw

    def _build_base_record(
        self,
        row: Optional[Dict[str, Any]],
        raw_query: str,
        norm_msisdn: str,
        brand_hint: str = "",
    ) -> Dict[str, Any]:
        if not row:
            digits = re.sub(r"\D", "", raw_query)
            fallback_msisdn = norm_msisdn or raw_query
            return {
                "found": True,
                "query": raw_query,
                "msisdn": fallback_msisdn,
                "account_number": "",
                "master_account": "",
                "company_name": "",
                "account_name": "",
                "contact_name": "",
                "parent_account": "",
                "card_no": "Single App",
                "card_no_display": "Single App",
                "card_no_masked": "Single App",
                "expiry": "N/A",
                "bank": "N/A",
                "card_status": "Single App",
                "card_expired": False,
                "is_single_app": True,
                "brand": brand_hint,
                "operator": brand_hint.upper() if brand_hint else "",
                "status": "Active",
                "account_type": "Individual",
                "account_sub_type": "Individual",
                "account_class": brand_hint,
                "credit_policy": "LIFE CYCLE",
                "dunning_flag": "Y",
                "dunning_class": "32 days life Cycle",
                "taxing_model": "Robi Standard CPS",
                "redlist_flag": "N",
                "nationality": "Bangladesh",
                "organization": "Default Organization",
                "email": "",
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
                "raw_match_count": 0,
                "in_database": False,
                "_db_digits": digits,
            }

        row_msisdn = _clean_cell(row.get("MSISDN")) or norm_msisdn or raw_query
        acc_no = _clean_cell(row.get("Account Number"))
        master_acc = _clean_cell(row.get("Master Account"))
        comp_name = _clean_cell(row.get("Company Name"))
        holder_name = _clean_cell(row.get("C. Holder Name"))
        display_name = comp_name or holder_name or master_acc or "Corporate Subscriber"
        contact_name = holder_name or comp_name or "Authorized Subscriber"

        card_no_raw = _clean_cell(row.get("Card No"))
        expiry = _clean_cell(row.get("Expiry"))
        bank = _clean_cell(row.get("BANK"))
        is_no_card = (not card_no_raw) or card_no_raw.lower() in ("nan", "none", "n/a", "single app", "")
        if is_no_card:
            card_no_val = "Single App"
            card_no_display = "Single App"
            card_status = "Single App"
            card_expired = False
            if not expiry:
                expiry = "N/A"
            if not bank:
                bank = "N/A"
        else:
            card_no_val = card_no_raw
            card_no_display = self._make_card_display(card_no_raw)
            card_expired, _ = is_card_expired(expiry)
            if card_expired:
                card_status = "Card Expired"
            else:
                card_status = _clean_cell(row.get("Card/Deduction Status") or row.get("Card Status") or "Active")
                if not card_status or card_status.lower() in ("nan", "none", "n/a", ""):
                    card_status = "Active"

        brand_val = _clean_cell(row.get("Brand"))
        if not brand_val:
            brand_val = "Airtel" if ("016" in row_msisdn or "airtel" in comp_name.lower()) else "Robi"
        operator_display = brand_val.upper()

        phone_digits = re.sub(r"\D", "", row_msisdn)
        email_handle = phone_digits[-10:] if len(phone_digits) >= 10 else "subscriber"
        email_display = f"{email_handle}@{brand_val.lower()}.com" if brand_val else ""

        return {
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
            "raw_match_count": 0,
            "in_database": True,
            "_db_digits": phone_digits,
        }

    def _apply_field_mapping(
        self,
        base: Dict[str, Any],
        db_row: Optional[Dict[str, Any]],
        cb_record: Optional[Dict[str, str]],
        fields: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        result = dict(base)
        base_values = dict(base)
        mapping_debug: Dict[str, Dict[str, str]] = {}
        for field in fields:
            key = field["key"]
            source = field["source"]
            column = field.get("column", "")
            default = field.get("default", "")
            value = ""

            if source == "manual":
                manual_value = field.get("manual_value")
                if manual_value is None:
                    manual_value = default
                result[key] = str(manual_value)
                mapping_debug[key] = {"source": source, "column": ""}
                continue

            if source == "current_balance":
                derived_initial_done = False
                if (
                    key == "initial_credit_limit"
                    and cb_record
                    and (column == DERIVED_INITIAL_CREDIT_LIMIT or not column)
                ):
                    total_col, deposit_col = self._derived_initial_sources(list(cb_record.keys()))
                    if total_col and deposit_col:
                        total_num = _to_decimal(cb_record.get(total_col))
                        deposit_num = _to_decimal(cb_record.get(deposit_col))
                        if total_num is not None:
                            value = _format_decimal(total_num - (deposit_num or Decimal(0)))
                            derived_initial_done = True
                if not derived_initial_done and cb_record and column and column in cb_record:
                    value = _clean_cell(cb_record.get(column))
                elif (
                    not derived_initial_done
                    and cb_record
                    and column
                    and column.strip().lower() in {str(k).strip().lower() for k in cb_record.keys()}
                ):
                    for k, v in cb_record.items():
                        if str(k).strip().lower() == column.strip().lower():
                            value = _clean_cell(v)
                            break
                if not value and not derived_initial_done:
                    if key in ("msisdn",):
                        value = str(base.get("msisdn") or "")
                    elif key == "company_name":
                        value = str(base.get("company_name") or default or "")
                    else:
                        value = str(base_values.get(key) if base_values.get(key) not in (None, "") and key in ("ir_service_status", "current_balance", "ir_unbilled", "credit_exposure", "initial_credit_limit", "deposit_amount", "total_credit_limit") else default)
                        if not value and key not in ("ir_service_status", "current_balance", "ir_unbilled", "credit_exposure", "initial_credit_limit", "deposit_amount", "total_credit_limit"):
                            value = str(base_values.get(key) or default or "")
                if key == "expiry" and value.upper() == "N/A" and cb_record and base.get("card_expired") is True and not default:
                    value = "N/A"
            else:
                if db_row is not None and column:
                    value = self._resolve_db_value(db_row, column)
                # Field-specific legacy/display resolution for Database-sourced fields.
                if key == "card_status":
                    if not column or column.strip().lower() in ("card/deduction status", "card status"):
                        value = str(base.get("card_status") or default or "")
                    elif not value:
                        value = str(base.get("card_status") or default or "")
                elif not value and key in base_values and key not in (
                    "ir_service_status",
                    "current_balance",
                    "ir_unbilled",
                    "credit_exposure",
                    "initial_credit_limit",
                    "deposit_amount",
                ):
                    value = str(base_values.get(key) or "")
                if not value and key in (
                    "ir_service_status",
                    "current_balance",
                    "ir_unbilled",
                    "credit_exposure",
                    "initial_credit_limit",
                    "deposit_amount",
                ):
                    # These six are Current Balance by default; if explicitly mapped
                    # to Database and no column value exists, preserve legacy defaults.
                    value = str(base_values.get(key) or default or "")
                if not value:
                    value = str(default or "")

            result[key] = value
            mapping_debug[key] = {"source": source, "column": column}

        # If Total Credit Limit is not explicitly mapped to an available source
        # column, keep the legacy formula (Initial Credit Limit + Deposit Amount)
        # so the report stays internally consistent with Current Balance extracts.
        total_field = next((f for f in fields if f["key"] == "total_credit_limit"), None)
        if total_field and total_field.get("source") != "manual":
            total_source = total_field.get("source")
            total_available = (
                total_field.get("is_current_balance_available")
                if total_source == "current_balance"
                else total_field.get("is_database_available")
            )
            if not total_available:
                initial_num = _to_decimal(result.get("initial_credit_limit"))
                deposit_num = _to_decimal(result.get("deposit_amount"))
                if initial_num is not None and deposit_num is not None:
                    result["total_credit_limit"] = _format_decimal(initial_num + deposit_num)

        # Keep card display/status coherent when mapping introduces raw card data.
        card_value = str(result.get("card_no") or "").strip()
        if card_value and card_value.lower() != "single app" and card_value != str(base.get("card_no") or ""):
            digits = "".join(filter(str.isdigit, card_value))
            if len(digits) >= 4:
                result["card_no_display"] = f"**** {digits[-4:]}"
                result["card_no_masked"] = result["card_no_display"]
            result["is_single_app"] = False
        elif card_value.lower() == "single app":
            result["card_no_display"] = "Single App"
            result["card_no_masked"] = "Single App"
            result["is_single_app"] = True

        result["field_mapping"] = mapping_debug
        result["current_balance_used"] = cb_record is not None
        if cb_record is not None:
            result["current_balance_record_found"] = True
        else:
            result["current_balance_record_found"] = False
        result.pop("_db_digits", None)
        return result

    def _get_database_map(self) -> Dict[str, Dict[str, Any]]:
        """Return a process-cached MSISDN/last10 -> row dict for the Central Database."""
        sig: Optional[Tuple[str, int, int]] = None
        try:
            from processes.ir_unbill.service import DATABASE_DIR as _UNBILL_DB_DIR
            db_dir = Path(_UNBILL_DB_DIR)
            for fname in ("Database.csv", "Database.xlsx"):
                cand = db_dir / fname
                if cand.is_file():
                    sig = _file_sig(cand)
                    break
        except Exception:
            sig = None

        if sig is not None:
            with _CACHE_LOCK:
                cached = _DB_LOOKUP_GLOBAL_CACHE.get(sig)
            if cached is not None:
                return cached

        df = self._load_database_df()
        db_map: Dict[str, Dict[str, Any]] = {}
        if df is not None and not df.empty and "MSISDN" in df.columns:
            col_names = [str(c).strip() for c in df.columns]
            msisdn_idx = col_names.index("MSISDN")
            for tup in df.itertuples(index=False, name=None):
                row_dict = {col_names[i]: _clean_cell(tup[i]) for i in range(len(col_names))}
                m_str = row_dict.get("MSISDN", "")
                digits = "".join(filter(str.isdigit, m_str))
                norm = normalize_msisdn(m_str) or (
                    "880" + digits[-10:] if len(digits) >= 10 else digits
                )
                if norm:
                    db_map[norm] = row_dict
                if len(digits) >= 10:
                    db_map[digits[-10:]] = row_dict

        if sig is not None:
            with _CACHE_LOCK:
                _DB_LOOKUP_GLOBAL_CACHE.clear()
                _DB_LOOKUP_GLOBAL_CACHE[sig] = db_map
        return db_map

    def _compose_lookup(
        self,
        raw_query: str,
        norm_msisdn: str,
        db_row: Optional[Dict[str, Any]],
        match_count: int,
        cb_record: Optional[Dict[str, str]] = None,
        brand_hint: str = "",
        fields: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        base = self._build_base_record(db_row, raw_query, norm_msisdn, brand_hint=brand_hint)
        base["raw_match_count"] = int(match_count or 0)
        if cb_record is None:
            target_query = base.get("msisdn") or raw_query
            target_norm = normalize_msisdn(base.get("msisdn") or norm_msisdn)
            if self._cb_db_path().is_file():
                cb_record = self._find_cb_record_sqlite(target_query, target_norm)
            else:
                cb_index = self._load_cb_index()
                cb_record = self._find_cb_record(cb_index, target_query, target_norm)
        if fields is None:
            fields = self.get_fields()
        result = self._apply_field_mapping(base, db_row, cb_record, fields)
        result["found"] = bool(db_row is not None or cb_record is not None)
        return result

    def _find_database_row(
        self, df: pd.DataFrame, raw_query: str, norm_msisdn: str, digits: str
    ) -> Tuple[Optional[Dict[str, Any]], int]:
        if df is None or df.empty:
            return None, 0
        match = df.iloc[0:0]
        if "MSISDN" in df.columns:
            db_msisdns = df["MSISDN"].fillna("").astype(str).str.strip()
            if norm_msisdn:
                match = df[db_msisdns == norm_msisdn]
            if match.empty and digits and len(digits) >= 6:
                last10 = digits[-10:] if len(digits) >= 10 else digits
                match = df[db_msisdns.str.endswith(last10)]
        if match.empty and "Account Number" in df.columns and digits:
            db_acc = df["Account Number"].fillna("").astype(str).str.strip()
            match = df[
                db_acc.str.contains(raw_query, regex=False)
                | db_acc.str.contains(digits, regex=False)
            ]
        if match.empty and "Master Account" in df.columns and digits:
            db_master = df["Master Account"].fillna("").astype(str).str.strip()
            match = df[
                db_master.str.contains(raw_query, regex=False)
                | db_master.str.contains(digits, regex=False)
            ]
        if match.empty and len(raw_query) >= 3:
            if "Company Name" in df.columns:
                match = df[
                    df["Company Name"]
                    .fillna("")
                    .astype(str)
                    .str.contains(raw_query, case=False, regex=False)
                ]
            if match.empty and "C. Holder Name" in df.columns:
                match = df[
                    df["C. Holder Name"]
                    .fillna("")
                    .astype(str)
                    .str.contains(raw_query, case=False, regex=False)
                ]
        if match.empty:
            return None, 0
        first = match.iloc[0].to_dict()
        cleaned = {str(k).strip(): _clean_cell(v) for k, v in first.items()}
        return cleaned, len(match)

    def lookup_single(self, raw_query: str) -> Dict[str, Any]:
        """Lookup one MSISDN/Account in Database and merge mapped Current Balance fields."""
        raw_query = str(raw_query or "").strip()
        if not raw_query:
            return {"found": False, "error": "No MSISDN or Account # provided."}
        digits = "".join(filter(str.isdigit, raw_query))
        norm_msisdn = normalize_msisdn(raw_query)
        if not norm_msisdn and digits:
            norm_msisdn = "880" + digits[-10:] if len(digits) >= 10 else digits

        db_row: Optional[Dict[str, Any]] = None
        match_count = 0
        # Fast O(1) path for MSISDN queries using the cached Database map
        if norm_msisdn or len(digits) >= 10:
            db_map = self._get_database_map()
            last10 = digits[-10:] if len(digits) >= 10 else ""
            cached_row = db_map.get(norm_msisdn) or (db_map.get(last10) if last10 else None)
            if cached_row is not None:
                db_row = cached_row
                match_count = 1
        if db_row is None:
            df = self._load_database_df()
            if df is not None and not df.empty:
                db_row, match_count = self._find_database_row(df, raw_query, norm_msisdn, digits)

        use_sqlite_cb = self._cb_db_path().is_file()
        if use_sqlite_cb:
            cb_record = self._find_cb_record_sqlite(raw_query, norm_msisdn)
            if db_row is not None and cb_record is None:
                row_msisdn = _clean_cell(db_row.get("MSISDN"))
                if row_msisdn:
                    cb_record = self._find_cb_record_sqlite(row_msisdn, normalize_msisdn(row_msisdn))
        else:
            cb_index = self._load_cb_index()
            cb_record = self._find_cb_record(cb_index, raw_query, norm_msisdn)
            if db_row is not None and cb_record is None:
                row_msisdn = _clean_cell(db_row.get("MSISDN"))
                if row_msisdn:
                    cb_record = self._find_cb_record(cb_index, row_msisdn, normalize_msisdn(row_msisdn))

        if db_row is None and cb_record is None:
            return {
                "found": False,
                "query": raw_query,
                "msisdn": norm_msisdn or raw_query,
                "message": f"No record matching '{raw_query}' found in Central Database.",
            }

        # If no Database row matched but Current Balance has a record, derive MSISDN
        # from the Current Balance mapping or the normalized input.
        result = self._compose_lookup(
            raw_query, norm_msisdn, db_row, match_count, cb_record=cb_record
        )
        return result

    def lookup_many(self, raw_list: Any) -> Dict[str, Any]:
        """Bulk lookup multiple MSISDNs using Database + mapped Current Balance fields."""
        if isinstance(raw_list, str):
            raw_list = [m.strip() for m in re.split(r"[,\s\r\n;]+", raw_list) if m.strip()]
        if not isinstance(raw_list, list):
            raw_list = []

        db_map = self._get_database_map()
        fields = self.get_fields()

        # Deduplicate and normalize requested items first
        prepared: List[Tuple[str, str, str, Optional[Dict[str, Any]]]] = []
        seen = set()
        norms_to_fetch: List[str] = []
        last10s_to_fetch: List[str] = []
        for item in raw_list:
            item_str = str(item).strip()
            if not item_str:
                continue
            digits = "".join(filter(str.isdigit, item_str))
            norm = normalize_msisdn(item_str) or (
                "880" + digits[-10:] if len(digits) >= 10 else digits
            )
            last10 = digits[-10:] if len(digits) >= 10 else digits
            if norm in seen:
                continue
            seen.add(norm)
            db_row = db_map.get(norm) or (db_map.get(last10) if last10 else None)
            prepared.append((item_str, norm, last10, db_row))
            if norm:
                norms_to_fetch.append(norm)
            if last10:
                last10s_to_fetch.append(last10)
            if db_row is not None:
                db_m = normalize_msisdn(db_row.get("MSISDN"))
                if db_m:
                    norms_to_fetch.append(db_m)
                    db_d = re.sub(r"\D", "", db_m)
                    if len(db_d) >= 10:
                        last10s_to_fetch.append(db_d[-10:])

        use_sqlite_cb = self._cb_db_path().is_file()
        cb_by_msisdn: Dict[str, Dict[str, str]] = {}
        cb_by_last10: Dict[str, Dict[str, str]] = {}
        cb_index: Dict[str, Any] = {}
        if use_sqlite_cb:
            cb_by_msisdn, cb_by_last10 = self._find_cb_records_sqlite_many(
                norms_to_fetch, last10s_to_fetch
            )
        else:
            cb_index = self._load_cb_index()

        results: List[Dict[str, Any]] = []
        for item_str, norm, last10, db_row in prepared:
            if use_sqlite_cb:
                cb_record = cb_by_msisdn.get(norm) or (cb_by_last10.get(last10) if last10 else None)
                if db_row is not None and cb_record is None:
                    db_m = normalize_msisdn(db_row.get("MSISDN"))
                    db_d = re.sub(r"\D", "", db_m)
                    cb_record = cb_by_msisdn.get(db_m) or (
                        cb_by_last10.get(db_d[-10:]) if len(db_d) >= 10 else None
                    )
            else:
                cb_record = self._find_cb_record(cb_index, item_str, norm)
                if db_row is not None and cb_record is None:
                    cb_record = self._find_cb_record(
                        cb_index, _clean_cell(db_row.get("MSISDN")), normalize_msisdn(db_row.get("MSISDN"))
                    )
            if db_row is None and cb_record is None:
                results.append(
                    {
                        "msisdn": norm or item_str,
                        "found": False,
                        "company_name": "",
                        "card_no": "Single App",
                        "card_no_display": "Single App",
                        "expiry": "N/A",
                        "bank": "N/A",
                        "card_status": "Single App",
                        "brand": "",
                        "master_account": "",
                        "ir_service_status": "Active",
                        "current_balance": "0",
                        "ir_unbilled": "0",
                        "credit_exposure": "0",
                        "initial_credit_limit": "5000",
                        "deposit_amount": "0",
                        "total_credit_limit": "5000",
                        "in_database": False,
                        "current_balance_record_found": False,
                    }
                )
            else:
                result = self._compose_lookup(
                    item_str,
                    norm,
                    db_row,
                    1 if db_row is not None else 0,
                    cb_record=cb_record,
                    fields=fields,
                )
                result["msisdn"] = norm or result.get("msisdn") or item_str
                result["found"] = True
                results.append(result)

        return {"success": True, "count": len(results), "results": results}

    @staticmethod
    def _format_size(size_bytes: int) -> str:
        try:
            size = float(size_bytes)
        except (TypeError, ValueError):
            return "0 B"
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                if unit == "B":
                    return f"{int(size)} B"
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} GB"


def get_ir_status_service(base_dir: Optional[Path] = None) -> IRStatusService:
    return IRStatusService(base_dir=base_dir)
