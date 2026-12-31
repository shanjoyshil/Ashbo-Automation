"""
Payment Breakdown Ingestion & Output Generation Engine.

Handles:
- Drag-and-drop Breakdown file parsing (Excel/CSV/Pasted text)
- Auto-extracting MSISDN and allocated Amount columns
- Comparing Breakdown Total with target CHQ Amount (variance calculation)
- In-memory editable breakdown manipulation
- Generating formatted production Excel files mapped to the operation template (Cash/Card/FTR/CHQ)
- Logging recently processed batches
"""

import io
import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from core.config import DATA_DIR
from core.security import sanitize_formula_value
from core.storage import atomic_write_json
from processes.payment.collection_processor import normalize_amount, normalize_msisdn
from processes.payment.payment_database import PAYMENT_PROCESSED_DIR, PAYMENT_TEMPLATES_DIR, DEFAULT_TEMPLATE_COLUMNS

logger = logging.getLogger(__name__)

PAYMENT_HISTORY_FILE = DATA_DIR / "payment" / "history.json"
PAYMENT_RULES_FILE = DATA_DIR / "payment" / "payment_rules.json"

# Re-entrant locks protecting read-modify-write cycles on shared Payment JSON files.
PAYMENT_RULES_LOCK = threading.RLock()
PAYMENT_HISTORY_LOCK = threading.RLock()


def get_payment_rules() -> Dict[str, Any]:
    """Load persistent payment rules and column aliases."""
    with PAYMENT_RULES_LOCK:
        if PAYMENT_RULES_FILE.exists():
            try:
                with open(PAYMENT_RULES_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Error reading payment_rules.json: {e}")
    return {}


def normalize_column_field_map(raw_map: Any) -> Dict[str, str]:
    """Validate/normalize persisted operation column mapping specs for safe storage."""
    if not isinstance(raw_map, dict):
        return {}
    normalized: Dict[str, str] = {}
    for col_name, spec in raw_map.items():
        name = str(col_name or "").strip()
        if not name:
            continue
        spec_str = "" if spec is None else str(spec).strip()
        if not spec_str:
            continue
        upper = spec_str.upper()
        if upper in ("BLANK", "OPERATION_DEFAULT", "OPERATION_FORMULA", "EXPORT_SELECTED"):
            normalized[name] = upper
        elif upper.startswith("DB:"):
            normalized[name] = "DB:" + spec_str[3:].strip().upper()
        elif upper.startswith("BREAKDOWN:"):
            normalized[name] = "BREAKDOWN:" + spec_str[10:].strip()
        elif upper.startswith("FIXED:"):
            normalized[name] = "FIXED:" + spec_str[6:]
        elif upper.startswith("CUSTOM:"):
            normalized[name] = "CUSTOM:" + spec_str[7:].strip()
        else:
            normalized[name] = spec_str
    return normalized


# Canonical format/source fields exposed by Rules Studio for every operation.
FORMAT_SOURCE_FIELDS: List[Dict[str, str]] = [
    {"key": "WIC", "label": "Source / WIC", "default_spec": "DB:WIC"},
    {"key": "COMPANY", "label": "Company Name", "default_spec": "DB:COMPANY"},
    {"key": "AMOUNT", "label": "Target Payment Amount", "default_spec": "DB:AMOUNT"},
    {"key": "CHQ_NO", "label": "CHQ / Instrument Number", "default_spec": "DB:CHQ_NO"},
    {"key": "BANK", "label": "Issue Bank", "default_spec": "DB:ISSUE_BANK"},
    {"key": "DEPOSITED_BANK", "label": "Deposited Bank", "default_spec": "DB:DEPOSITED_BANK"},
    {"key": "ACCOUNT_NO", "label": "Master Account Number", "default_spec": "DB:ACCOUNT_NO"},
    {"key": "MSISDN", "label": "Subscriber MSISDN", "default_spec": "BREAKDOWN:MSISDN"},
    {"key": "DATE", "label": "Posting / Generation Date", "default_spec": "DB:GENERATION_DATE"},
    {"key": "AUTH_CODE", "label": "Card Authorization Code", "default_spec": "DB:AUTH_CODE"},
    {"key": "Remarks", "label": "Remarks Output", "default_spec": "OPERATION_FORMULA"},
    {"key": "Reason Code", "label": "Reason Code Output", "default_spec": "OPERATION_FORMULA"},
    {"key": "Check Number", "label": "Check / Instrument Output", "default_spec": "OPERATION_FORMULA"},
]

FORMAT_FIELD_DEFAULT_SPECS: Dict[str, str] = {
    str(item["key"]).strip().upper(): item["default_spec"] for item in FORMAT_SOURCE_FIELDS
}

# Context aliases updated when a canonical source field is overridden by column_field_map.
CANONICAL_SOURCE_ALIASES: Dict[str, Tuple[str, ...]] = {
    "WIC": ("WIC", "SOURCE", "WIC_NAME"),
    "COMPANY": ("COMPANY", "COMPANY_NAME"),
    "AMOUNT": ("AMOUNT", "CHQ_AMOUNT", "PAYMENT_AMOUNT", "TOTAL_PAYABLE_AMOUNT"),
    "CHQ_NO": ("CHQ_NO", "INSTRUMENT_NO"),
    "BANK": ("BANK", "ISSUE_BANK"),
    "ISSUE_BANK": ("BANK", "ISSUE_BANK"),
    "DEPOSITED_BANK": ("DEPOSITED_BANK",),
    "ACCOUNT_NO": ("ACCOUNT_NO", "AC_NO", "MASTER_ACCOUNT_NO"),
    "AC_NO": ("ACCOUNT_NO", "AC_NO", "MASTER_ACCOUNT_NO"),
    "MSISDN": ("MSISDN", "MOBILE"),
    "MOBILE": ("MSISDN", "MOBILE"),
    "DATE": ("DATE", "GENERATION_DATE"),
    "GENERATION_DATE": ("DATE", "GENERATION_DATE"),
    "AUTH_CODE": ("AUTH_CODE",),
    "PAYMENT_TYPE": ("PAYMENT_TYPE", "TYPE"),
}


def get_format_source_fields() -> List[Dict[str, str]]:
    """Return copy-safe metadata for canonical format/source fields."""
    return [dict(item) for item in FORMAT_SOURCE_FIELDS]


def _cell_to_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    if isinstance(val, (int, float)):
        return _format_num(float(val)) if isinstance(val, float) else str(val)
    try:
        if pd.isna(val):
            return ""
    except Exception:
        pass
    return str(val).strip()


def _formula_token_key(name: Any) -> str:
    """Return an uppercase formula token suffix for a breakdown column name.

    Mirrors the Rules Studio token palette: non-alphanumeric runs become '_',
    then the result is uppercased (e.g. 'Voucher Code' -> 'VOUCHER_CODE').
    """
    return re.sub(r"[^A-Za-z0-9]+", "_", str(name or "")).strip("_").upper()


def _lookup_breakdown_field(row: Dict[str, Any], field_name: str) -> Tuple[bool, Any]:
    """Resolve any uploaded breakdown column/alias from a parsed row (case-insensitive)."""
    field = str(field_name or "").strip()
    if not field:
        return False, None
    upper = field.upper()
    if upper == "MSISDN":
        if "msisdn" in row:
            return True, row.get("msisdn")
    elif upper in ("AMOUNT", "PAYMENT_AMOUNT", "MATCHED_AMOUNT"):
        if "amount" in row:
            return True, row.get("amount")
    elif upper in ("ACCOUNT", "ACCOUNT_NO", "AC_NO"):
        if "account_no" in row:
            return True, row.get("account_no")
    elif upper in ("REMARKS", "REMARK"):
        if "remarks" in row:
            return True, row.get("remarks")
    values = row.get("column_values") or row.get("raw_values") or {}
    if isinstance(values, dict):
        for key, val in values.items():
            if str(key).strip().upper() == upper:
                return True, val
    return False, None


def resolve_column_spec_value(
    spec: Any,
    context: Dict[str, Any],
    row: Dict[str, Any],
    vlookup_table: Optional[Dict[str, str]] = None,
    payment_value: Any = None,
) -> Optional[str]:
    """Resolve one persisted column_field_map spec against a row context.

    Returns None for operation-default/formula specs so callers fall through to
    configured operation formulas/defaults.
    """
    if spec is None:
        return None
    spec_str = str(spec).strip()
    if not spec_str:
        return None
    spec_u = spec_str.upper()
    if spec_u in ("OPERATION_DEFAULT", "OPERATION_FORMULA"):
        return None
    if spec_u == "BLANK":
        return ""
    if spec_u == "EXPORT_SELECTED":
        return _cell_to_text(payment_value) if payment_value is not None else ""
    if spec_u.startswith("DB:"):
        db_key = spec_str[3:].strip().upper()
        if db_key in context:
            return _cell_to_text(context.get(db_key))
        if db_key == "MSISDN":
            return _cell_to_text(row.get("msisdn"))
        return ""
    if spec_u.startswith("BREAKDOWN:"):
        field_name = spec_str[10:].strip()
        if field_name.upper() in ("AMOUNT", "PAYMENT_AMOUNT", "MATCHED_AMOUNT"):
            try:
                return _format_num(float(row.get("amount") or 0.0))
            except (TypeError, ValueError):
                return _cell_to_text(row.get("amount"))
        found, raw = _lookup_breakdown_field(row, field_name)
        return _cell_to_text(raw) if found else ""
    if spec_u.startswith("FIXED:"):
        return spec_str[6:]
    if spec_u.startswith("CUSTOM:"):
        expr = spec_str[7:].strip()
        return evaluate_excel_formula(expr, context, vlookup_table or {}) if expr else ""
    return None


EXCEL_COLUMN_MAP: Dict[str, str] = {
    "A": "WIC",
    "B": "COMPANY",
    "C": "AMOUNT",
    "D": "CHQ_NO",
    "E": "BANK",
    "F": "DEPOSITED_BANK",
    "G": "ACCOUNT_NO",
    "H": "MSISDN",
    "I": "DATE",
    "J": "AUTH_CODE",
    "K": "RECEIVING_DATE",
    "L": "CQ_DATE",
    "M": "PAYMENT_TYPE",
    "N": "POSTING_STATUS",
}


def _to_number(val: Any) -> Optional[float]:
    """Try converting a scalar value to float, returning None if not numeric."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    s = str(val or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _format_num(num: float) -> str:
    """Format float cleanly without trailing .0 when whole."""
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return f"{num:g}"


def _split_top_level_args(text: str) -> List[str]:
    """Split comma-separated function arguments respecting quotes and nested parens."""
    args: List[str] = []
    buf: List[str] = []
    depth = 0
    in_quote: Optional[str] = None
    for ch in text:
        if in_quote:
            buf.append(ch)
            if ch == in_quote:
                in_quote = None
        elif ch in ('"', "'"):
            in_quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(buf).strip())
            buf.clear()
        else:
            buf.append(ch)
    if buf or args:
        args.append("".join(buf).strip())
    return args


def _split_top_level_ops(expr: str, ops: Tuple[str, ...]) -> Optional[Tuple[str, str, str]]:
    """Split expr at the rightmost top-level occurrence of any operator in ops."""
    depth = 0
    in_quote: Optional[str] = None
    i = len(expr) - 1
    while i >= 0:
        ch = expr[i]
        if in_quote:
            if ch == in_quote:
                in_quote = None
            i -= 1
            continue
        if ch in ('"', "'"):
            in_quote = ch
            i -= 1
            continue
        if ch == ")":
            depth += 1
            i -= 1
            continue
        if ch == "(":
            depth = max(0, depth - 1)
            i -= 1
            continue
        if depth == 0:
            for op in ops:
                op_len = len(op)
                start = i - op_len + 1
                if start >= 0 and expr[start:i + 1] == op:
                    # Avoid splitting unary +/- at start or after another operator
                    left = expr[:start].rstrip()
                    right = expr[i + 1:].lstrip()
                    if op in ("+", "-") and (not left or left[-1] in ("(", ",", "&", "+", "-", "*", "/", "=", "<", ">")):
                        continue
                    return left, op, right
        i -= 1
    return None


def _resolve_var(name: str, context: Dict[str, Any]) -> str:
    """Resolve a variable name or Excel column letter (A..N or A1..N1) from context."""
    key = name.strip().upper()
    if key in context:
        return str(context[key])
    col_key = re.sub(r"\d+$", "", key)
    if col_key in EXCEL_COLUMN_MAP:
        mapped = EXCEL_COLUMN_MAP[col_key]
        return str(context.get(mapped, ""))
    return ""


def _parse_inline_lookup(table_arg: str) -> Dict[str, str]:
    """Parse inline lookup string like 'EBL:Eastern Bank,DBBL:Dutch-Bangla', ignoring Excel ranges like A:B."""
    mapping: Dict[str, str] = {}
    cleaned = table_arg.strip()
    if (cleaned.startswith('"') and cleaned.endswith('"')) or (cleaned.startswith("'") and cleaned.endswith("'")):
        cleaned = cleaned[1:-1]
    if re.match(r"^(?:[A-Za-z0-9_]+!)?\$?[A-Za-z]{1,3}\d*:\$?[A-Za-z]{1,3}\d*$", cleaned.strip()):
        return mapping
    for item in cleaned.split(","):
        if ":" in item:
            k, v = item.split(":", 1)
            mapping[k.strip().upper()] = v.strip()
    return mapping


def _eval_excel_expr(expr: str, context: Dict[str, Any], vlookup_table: Dict[str, str]) -> str:
    """Evaluate a parsed Excel expression safely without eval()."""
    expr = expr.strip()
    if not expr:
        return ""

    # Strip balanced outer parentheses
    while expr.startswith("(") and expr.endswith(")"):
        depth = 0
        in_quote: Optional[str] = None
        balanced = True
        for idx, ch in enumerate(expr):
            if in_quote:
                if ch == in_quote:
                    in_quote = None
            elif ch in ('"', "'"):
                in_quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and idx < len(expr) - 1:
                    balanced = False
                    break
        if balanced and depth == 0:
            expr = expr[1:-1].strip()
        else:
            break

    # 1. Comparison operators (lowest precedence, used in IF)
    cmp_split = _split_top_level_ops(expr, ("<>", "!=", ">=", "<=", "==", "=", ">", "<"))
    if cmp_split:
        left_raw, op, right_raw = cmp_split
        lv = _eval_excel_expr(left_raw, context, vlookup_table)
        rv = _eval_excel_expr(right_raw, context, vlookup_table)
        ln, rn = _to_number(lv), _to_number(rv)
        if ln is not None and rn is not None:
            res = {
                "=": ln == rn, "==": ln == rn, "<>": ln != rn, "!=": ln != rn,
                ">": ln > rn, "<": ln < rn, ">=": ln >= rn, "<=": ln <= rn,
            }[op]
        else:
            lu, ru = lv.strip().upper(), rv.strip().upper()
            res = {
                "=": lu == ru, "==": lu == ru, "<>": lu != ru, "!=": lu != ru,
                ">": lu > ru, "<": lu < ru, ">=": lu >= ru, "<=": lu <= ru,
            }[op]
        return "TRUE" if res else "FALSE"

    # 2. Excel string concatenation '&'
    amp_split = _split_top_level_ops(expr, ("&",))
    if amp_split:
        left_raw, _, right_raw = amp_split
        return _eval_excel_expr(left_raw, context, vlookup_table) + _eval_excel_expr(right_raw, context, vlookup_table)

    # 3. '+' and '-' (numeric if both sides numeric; '+' concatenates if string!)
    add_split = _split_top_level_ops(expr, ("+", "-"))
    if add_split:
        left_raw, op, right_raw = add_split
        lv = _eval_excel_expr(left_raw, context, vlookup_table)
        rv = _eval_excel_expr(right_raw, context, vlookup_table)
        ln, rn = _to_number(lv), _to_number(rv)
        if ln is not None and rn is not None:
            return _format_num(ln + rn if op == "+" else ln - rn)
        if op == "+":
            return lv + rv
        return ""

    # 4. '*' and '/'
    mul_split = _split_top_level_ops(expr, ("*", "/"))
    if mul_split:
        left_raw, op, right_raw = mul_split
        ln = _to_number(_eval_excel_expr(left_raw, context, vlookup_table))
        rn = _to_number(_eval_excel_expr(right_raw, context, vlookup_table))
        if ln is not None and rn is not None:
            if op == "*":
                return _format_num(ln * rn)
            return _format_num(ln / rn) if rn != 0 else "#DIV/0!"
        return "#VALUE!"

    # 5. Quoted string literal
    if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
        return expr[1:-1]

    # 6. Function call: FUNC(arg1, arg2, ...)
    func_m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$", expr, re.DOTALL)
    if func_m:
        fname = func_m.group(1).upper()
        raw_args = _split_top_level_args(func_m.group(2))

        if fname in ("CONCAT", "CONCATENATE"):
            return "".join(_eval_excel_expr(a, context, vlookup_table) for a in raw_args)
        if fname == "SUM":
            total = 0.0
            for a in raw_args:
                n = _to_number(_eval_excel_expr(a, context, vlookup_table))
                if n is not None:
                    total += n
            return _format_num(total)
        if fname == "IF":
            cond = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            is_true = cond.upper() == "TRUE" or ((_to_number(cond) or 0.0) != 0.0 and cond.upper() != "FALSE")
            if is_true:
                return _eval_excel_expr(raw_args[1], context, vlookup_table) if len(raw_args) >= 2 else ""
            return _eval_excel_expr(raw_args[2], context, vlookup_table) if len(raw_args) >= 3 else ""
        if fname in ("IFERROR", "IFNA"):
            val = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            if val in ("#N/A", "#VALUE!", "#DIV/0!", "#ERROR!"):
                return _eval_excel_expr(raw_args[1], context, vlookup_table) if len(raw_args) >= 2 else ""
            return val
        if fname == "VLOOKUP":
            if not raw_args:
                return "#N/A"
            lookup_val = _eval_excel_expr(raw_args[0], context, vlookup_table).strip().upper()
            table_arg = raw_args[1] if len(raw_args) >= 2 else "A:B"
            inline_map = _parse_inline_lookup(table_arg)
            active_map = inline_map if inline_map else {str(k).strip().upper(): str(v) for k, v in vlookup_table.items()}
            return active_map.get(lookup_val, "#N/A")
        if fname == "UPPER":
            return _eval_excel_expr(raw_args[0], context, vlookup_table).upper() if raw_args else ""
        if fname == "LOWER":
            return _eval_excel_expr(raw_args[0], context, vlookup_table).lower() if raw_args else ""
        if fname == "TRIM":
            return _eval_excel_expr(raw_args[0], context, vlookup_table).strip() if raw_args else ""
        if fname == "LEN":
            return str(len(_eval_excel_expr(raw_args[0], context, vlookup_table))) if raw_args else "0"
        if fname == "LEFT":
            s = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            n = int(_to_number(_eval_excel_expr(raw_args[1], context, vlookup_table)) or 1) if len(raw_args) >= 2 else 1
            return s[:max(0, n)]
        if fname == "RIGHT":
            s = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            n = int(_to_number(_eval_excel_expr(raw_args[1], context, vlookup_table)) or 1) if len(raw_args) >= 2 else 1
            return s[-max(0, n):] if n > 0 else ""
        if fname == "MID":
            s = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            start = max(1, int(_to_number(_eval_excel_expr(raw_args[1], context, vlookup_table)) or 1)) if len(raw_args) >= 2 else 1
            length = max(0, int(_to_number(_eval_excel_expr(raw_args[2], context, vlookup_table)) or len(s))) if len(raw_args) >= 3 else len(s)
            return s[start - 1:start - 1 + length]
        if fname == "SUBSTITUTE":
            s = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            old = _eval_excel_expr(raw_args[1], context, vlookup_table) if len(raw_args) >= 2 else ""
            new = _eval_excel_expr(raw_args[2], context, vlookup_table) if len(raw_args) >= 3 else ""
            return s.replace(old, new)
        if fname == "ROUND":
            n = _to_number(_eval_excel_expr(raw_args[0], context, vlookup_table)) if len(raw_args) >= 1 else None
            d = int(_to_number(_eval_excel_expr(raw_args[1], context, vlookup_table)) or 0) if len(raw_args) >= 2 else 0
            return _format_num(round(n, d)) if n is not None else "#VALUE!"
        if fname == "TEXT":
            val = _eval_excel_expr(raw_args[0], context, vlookup_table) if len(raw_args) >= 1 else ""
            return val

    # 7. {VAR} or [VAR] reference
    var_m = re.match(r"^[\{\[]([A-Za-z0-9_]+)[\}\]]$", expr)
    if var_m:
        return _resolve_var(var_m.group(1), context)

    # 8. Bare Excel column reference like A, B, C or A1, B1
    col_m = re.match(r"^([A-Za-z])(\d*)$", expr)
    if col_m and col_m.group(1).upper() in EXCEL_COLUMN_MAP:
        return _resolve_var(col_m.group(1).upper(), context)

    # 9. Mixed template string fallback (e.g., BDT{AMOUNT})
    if "{" in expr or "[" in expr:
        return re.sub(r"[\{\[]([A-Za-z0-9_]+)[\}\]]", lambda m: _resolve_var(m.group(1), context), expr)

    return expr


def evaluate_excel_formula(
    formula: str,
    context: Dict[str, Any],
    lookup_tables: Optional[Dict[str, str]] = None,
) -> str:
    """
    Evaluate Excel-style formulas with variables, column letters (A..N),
    '+' / '&' concatenation & math, and Excel functions (VLOOKUP, IF, CONCAT, etc.).
    """
    if not formula:
        return ""
    f = str(formula).strip()
    vlookup_table = lookup_tables or {}

    if f.startswith("="):
        return _eval_excel_expr(f[1:].strip(), context, vlookup_table)

    # If formula has Excel operators (& or +) or function calls without leading '='
    if "&" in f or re.search(r'"[^"]*"\s*\+|\+\s*"[^"]*"', f):
        return _eval_excel_expr(f, context, vlookup_table)

    # Plain template string like "BDT{AMOUNT}" or "{WIC}_BDT{AMOUNT}"
    return re.sub(r"[\{\[]([A-Za-z0-9_]+)[\}\]]", lambda m: _resolve_var(m.group(1), context), f)


PAYMENT_RULE_OPERATORS: List[Dict[str, Any]] = [
    {"key": "equals", "label": "Equals (=)", "needs_value": True},
    {"key": "not_equals", "label": "Not Equals (≠)", "needs_value": True},
    {"key": "contains", "label": "Contains", "needs_value": True},
    {"key": "not_contains", "label": "Does Not Contain", "needs_value": True},
    {"key": "starts_with", "label": "Starts With", "needs_value": True},
    {"key": "ends_with", "label": "Ends With", "needs_value": True},
    {"key": "greater_than", "label": "Greater Than (>)", "needs_value": True},
    {"key": "greater_equal", "label": "Greater Than or Equal (≥)", "needs_value": True},
    {"key": "less_than", "label": "Less Than (<)", "needs_value": True},
    {"key": "less_equal", "label": "Less Than or Equal (≤)", "needs_value": True},
    {"key": "is_null", "label": "Is Null / Empty", "needs_value": False},
    {"key": "is_not_null", "label": "Is Not Null / Not Empty", "needs_value": False},
    {"key": "in_list", "label": "In List (comma separated)", "needs_value": True},
    {"key": "not_in_list", "label": "Not In List (comma separated)", "needs_value": True},
]


def match_payment_condition(cond: Dict[str, Any], context: Dict[str, Any]) -> bool:
    """Evaluate a single IR-style filter condition against a payment formula context."""
    col = str(cond.get("column") or "").strip().upper()
    op = str(cond.get("operator") or "equals").strip().lower()
    target_val = str(cond.get("value") or "").strip()
    actual_val = _resolve_var(col, context) if col else ""
    actual_u = actual_val.strip().upper()
    target_u = target_val.upper()

    if op == "is_null":
        return not actual_val.strip()
    if op == "is_not_null":
        return bool(actual_val.strip())
    if op == "equals":
        an, tn = _to_number(actual_val), _to_number(target_val)
        return (an == tn) if (an is not None and tn is not None) else (actual_u == target_u)
    if op == "not_equals":
        an, tn = _to_number(actual_val), _to_number(target_val)
        return (an != tn) if (an is not None and tn is not None) else (actual_u != target_u)
    if op == "contains":
        return target_u in actual_u
    if op == "not_contains":
        return target_u not in actual_u
    if op == "starts_with":
        return actual_u.startswith(target_u)
    if op == "ends_with":
        return actual_u.endswith(target_u)
    if op in ("greater_than", "greater_equal", "less_than", "less_equal"):
        an, tn = _to_number(actual_val), _to_number(target_val)
        if an is None or tn is None:
            return False
        return {
            "greater_than": an > tn,
            "greater_equal": an >= tn,
            "less_than": an < tn,
            "less_equal": an <= tn,
        }[op]
    if op in ("in_list", "not_in_list"):
        items = {x.strip().upper() for x in target_val.split(",") if x.strip()}
        matched = actual_u in items
        return matched if op == "in_list" else (not matched)
    return False


def match_payment_rule(rule: Dict[str, Any], context: Dict[str, Any], op_type: str = "") -> bool:
    """Check if an active conditional payment rule matches the given operation & context."""
    if not rule.get("is_active", True):
        return False
    rule_op = str(rule.get("operation_type") or "ALL").strip().upper()
    if rule_op not in ("", "ALL") and op_type and rule_op != op_type.strip().upper():
        return False
    filters = rule.get("filters") or []
    if not filters:
        return True
    logic = str(rule.get("filters_logic") or "AND").strip().upper()
    results = [match_payment_condition(f, context) for f in filters]
    return any(results) if logic == "OR" else all(results)


def resolve_payment_formulas(
    rules: Dict[str, Any],
    op_type: str,
    formula_context: Dict[str, Any],
) -> Dict[str, Any]:
    """Resolve effective formulas: first matching active conditional rule overrides operation_rules."""
    op_rules = dict(rules.get("operation_rules", {}).get(op_type.upper(), {}))
    matched_rule_title: Optional[str] = None
    for cond_rule in rules.get("conditional_rules", []) or []:
        if match_payment_rule(cond_rule, formula_context, op_type=op_type):
            actions = cond_rule.get("actions") or {}
            for key in ("remarks_formula", "reason_code_formula", "check_number", "card_type"):
                if actions.get(key):
                    op_rules[key] = actions[key]
            matched_rule_title = cond_rule.get("title") or cond_rule.get("id")
            break
    op_rules["matched_conditional_rule"] = matched_rule_title
    return op_rules


class BreakdownProcessor:
    """Processes breakdown files and generates template-mapped production payment workbooks."""

    def __init__(self):
        self.last_column_mapping: Dict[str, str] = {"msisdn": "", "amount": "", "account": "", "remarks": ""}
        self.last_columns: List[str] = []

    DEFAULT_BREAKDOWN_COL_ALIASES = {
        "msisdn": [
            "mobile_number", "mobilenumber", "mobile_no", "msisdn", "mobile", "phone",
            "subscriber", "subscriber_no", "number", "subscriber no", "phone number",
            "contact_no", "contact no", "cell", "cell_no", "mobile number"
        ],
        "amount": [
            "total_payable_amount", "total payable amount", "totalpayableamount",
            "payable_amount", "payable amount", "payment_amount", "payment amount",
            "paymentamount", "amount", "allocated amount", "breakdown amount",
            "paid amount", "chq amount", "bdt", "taka", "last_month_invoice_amount", "net amount"
        ],
        "account": [
            "account_number", "account number", "account", "account no", "account_no",
            "acct", "acct no", "master_account_no", "master account no", "master account", "a.c no"
        ],
        "remarks": [
            "customer_name", "customer name", "remarks", "remark", "note", "narration", "comment"
        ],
    }

    BREAKDOWN_COL_ALIASES = DEFAULT_BREAKDOWN_COL_ALIASES

    @classmethod
    def get_column_aliases(cls) -> Dict[str, List[str]]:
        rules = get_payment_rules()
        custom = rules.get("column_mappings") or {}
        aliases = {}
        for k in ["msisdn", "amount", "account", "remarks"]:
            defaults = cls.DEFAULT_BREAKDOWN_COL_ALIASES.get(k, [])
            custom_list = custom.get(k, [])
            combined = list(dict.fromkeys(custom_list + defaults))
            aliases[k] = combined
        return aliases

    @classmethod
    def _find_col(cls, cols: List[str], target: str) -> Optional[str]:
        cols_norm = {}
        for c in cols:
            raw = str(c).strip()
            norm = re.sub(r"[\s_]+", "", raw.lower())
            cols_norm[norm] = raw
            cols_norm[raw.lower()] = raw

        aliases = cls.get_column_aliases().get(target, [])
        for alias in aliases:
            al = alias.lower().strip()
            ac = re.sub(r"[\s_]+", "", al)
            if al in cols_norm:
                return cols_norm[al]
            if ac in cols_norm:
                return cols_norm[ac]
        return None

    def parse_breakdown_file(self, file_obj, column_mapping: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        """Parse uploaded Breakdown Excel/CSV file."""
        filename = getattr(file_obj, "filename", "breakdown.xlsx")
        ext = Path(filename).suffix.lower()

        if hasattr(file_obj, "seek"):
            file_obj.seek(0)

        if ext == ".csv":
            df = pd.read_csv(file_obj)
        else:
            df = pd.read_excel(file_obj)

        return self.parse_dataframe(df, column_mapping=column_mapping)

    def parse_pasted_text(self, text: str, column_mapping: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        """Parse tab-separated or comma-separated pasted text from Excel/clipboard."""
        if not text or not text.strip():
            return []

        lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
        if not lines:
            return []

        # Check delimiter
        delimiter = "\t" if "\t" in lines[0] else ("," if "," in lines[0] else None)

        if delimiter:
            try:
                first_line = lines[0].lower()
                has_header = any(keyword in first_line for keyword in ["msisdn", "mobile", "phone", "amount", "account", "remarks", "number", "payable"])
                if has_header:
                    df = pd.read_csv(io.StringIO(text), sep=delimiter)
                else:
                    df = pd.read_csv(io.StringIO(text), sep=delimiter, header=None)
                parsed = self.parse_dataframe(df, column_mapping=column_mapping)
                if parsed:
                    return parsed
            except Exception:
                pass

        # Fallback row-by-row regex parser
        self.last_column_mapping = {"msisdn": "", "amount": "", "account": "", "remarks": ""}
        self.last_columns = []
        rules = get_payment_rules()
        proc_rules = rules.get("processing_rules", {})
        skip_zero = proc_rules.get("skip_zero_amount", True)
        decimals = int(proc_rules.get("amount_decimal_places", 4))
        require_msisdn = proc_rules.get("require_valid_msisdn", True)

        rows: List[Dict[str, Any]] = []
        for idx, line in enumerate(lines, start=1):
            parts = re.split(r"[\t,]+", line)
            parts = [p.strip() for p in parts if p.strip()]
            if not parts:
                continue

            msisdn_val = ""
            amt_val = 0.0

            for p in parts:
                digits = re.sub(r"\D", "", p)
                if len(digits) in (10, 11, 13) and not msisdn_val:
                    msisdn_val = normalize_msisdn(digits)
                elif normalize_amount(p) > 0 and amt_val == 0.0:
                    amt_val = normalize_amount(p)

            if require_msisdn and (not msisdn_val or "total" in msisdn_val.lower()):
                continue

            if skip_zero and round(amt_val, decimals) <= 0.0:
                continue

            rows.append({
                "sl": len(rows) + 1,
                "msisdn": msisdn_val,
                "amount": round(amt_val, decimals),
                "account_no": "",
                "remarks": "",
                "column_values": {},
            })

        return rows

    def parse_dataframe(self, df: pd.DataFrame, column_mapping: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        """Extract MSISDN and Amount rows from DataFrame."""
        if df is None or df.empty:
            self.last_column_mapping = {"msisdn": "", "amount": "", "account": "", "remarks": ""}
            self.last_columns = []
            return []

        cols = list(df.columns)
        mapping = column_mapping or {}
        col_msisdn = mapping.get("msisdn") if mapping.get("msisdn") in cols else self._find_col(cols, "msisdn")
        col_amt = mapping.get("amount") if mapping.get("amount") in cols else self._find_col(cols, "amount")
        col_acc = mapping.get("account") if mapping.get("account") in cols else self._find_col(cols, "account")
        col_rem = mapping.get("remarks") if mapping.get("remarks") in cols else self._find_col(cols, "remarks")

        # If columns not found by header aliases, inspect row data
        if not col_msisdn or not col_amt:
            for c in cols:
                cl = str(c).lower()
                is_account_header = any(k in cl for k in ["account", "acct", "a.c", "invoice", "limit"])
                sample_vals = df[c].dropna().head(5).astype(str)
                for v in sample_vals:
                    val_amt = normalize_amount(v)
                    digits = re.sub(r"\D", "", v.split(".")[0])
                    if len(digits) in (10, 11, 13) and not col_msisdn and not is_account_header:
                        col_msisdn = c
                    elif val_amt > 0 and not col_amt and not is_account_header and val_amt < 10_000_000_000:
                        col_amt = c

        self.last_columns = [str(c).strip() for c in cols]
        self.last_column_mapping = {
            "msisdn": str(col_msisdn) if col_msisdn is not None else "",
            "amount": str(col_amt) if col_amt is not None else "",
            "account": str(col_acc) if col_acc is not None else "",
            "remarks": str(col_rem) if col_rem is not None else "",
        }

        rules = get_payment_rules()
        proc_rules = rules.get("processing_rules", {})
        skip_zero = proc_rules.get("skip_zero_amount", True)
        decimals = int(proc_rules.get("amount_decimal_places", 4))
        require_msisdn = proc_rules.get("require_valid_msisdn", True)

        def _cell_to_text(val: Any) -> str:
            if val is None or pd.isna(val):
                return ""
            if isinstance(val, float) and val.is_integer():
                return str(int(val))
            return str(val).strip()

        rows: List[Dict[str, Any]] = []
        for idx, r in df.iterrows():
            raw_msisdn = _cell_to_text(r[col_msisdn]) if col_msisdn and pd.notna(r[col_msisdn]) else ""
            if require_msisdn and (not raw_msisdn or raw_msisdn.lower() in ("nan", "none", "total", "grand total", "subtotal") or "total" in raw_msisdn.lower()):
                continue

            norm_num = normalize_msisdn(raw_msisdn)
            if require_msisdn and not norm_num:
                continue

            amt = normalize_amount(r[col_amt]) if col_amt and pd.notna(r[col_amt]) else 0.0
            if skip_zero and round(amt, decimals) <= 0.0:
                continue

            acc = _cell_to_text(r[col_acc]) if col_acc and pd.notna(r[col_acc]) else ""
            rem = _cell_to_text(r[col_rem]) if col_rem and pd.notna(r[col_rem]) else ""

            column_values = {str(c): _cell_to_text(r[c]) for c in cols}

            rows.append({
                "sl": len(rows) + 1,
                "msisdn": norm_num,
                "amount": round(amt, decimals),
                "account_no": acc,
                "remarks": rem,
                "column_values": column_values,
            })

        return rows

    def calculate_variance(self, breakdown_rows: List[Dict[str, Any]], target_amount: float) -> Dict[str, Any]:
        """Compute reconciliation math between Breakdown Total and target CHQ Amount."""
        total_breakdown = sum(float(r.get("amount") or 0.0) for r in breakdown_rows)
        variance = round(total_breakdown - target_amount, 2)
        is_matched = abs(variance) < 0.01

        return {
            "row_count": len(breakdown_rows),
            "breakdown_total": round(total_breakdown, 2),
            "target_amount": round(target_amount, 2),
            "variance": variance,
            "is_matched": is_matched,
            "is_balanced": is_matched,
            "status": "Balanced (100% Match)" if is_matched else f"Variance: BDT {variance:+,.2f}",
        }

    # ========================================================================
    # OUTPUT GENERATOR (MAPPED TO OPERATION TEMPLATE)
    # ========================================================================
    def generate_payment_output(
        self,
        payment_info: Dict[str, Any],
        breakdown_rows: List[Dict[str, Any]],
        posting_date: Optional[str] = None,
        payment_column: Optional[str] = None,
        matched_amount_column: Optional[str] = None,
        workbook_style: str = "colored",
    ) -> Dict[str, Any]:
        """
        Generate final production Excel workbook formatted according to operation template.
        """
        # Load persisted rules once at generation time so saved mappings/formulas apply.
        rules = get_payment_rules()
        op_rules_all = rules.get("operation_rules", {}) or {}

        # Determine normalized operation type: FTR, CHQ, Cash, Card (or a custom op)
        raw_op = str(payment_info.get("payment_type") or payment_info.get("operation_type") or "").strip()
        chq_no = str(payment_info.get("chq_no") or "").strip()
        raw_op_u = raw_op.upper()
        chq_no_u = chq_no.upper()

        if chq_no_u == "FTR" or "FTR" in chq_no_u or "FTR" in raw_op_u:
            op_type = "FTR"
        elif "CARD" in raw_op_u or "CARD" in chq_no_u:
            op_type = "Card"
        elif "CASH" in raw_op_u or "CASH" in chq_no_u or not chq_no or chq_no_u == "N/A":
            op_type = "Cash"
        elif raw_op_u and raw_op_u not in ("CHQ", "FTR", "CASH", "CARD") and any(str(k).upper() == raw_op_u for k in op_rules_all):
            op_type = raw_op_u
        else:
            op_type = "CHQ"

        comp_name = str(payment_info.get("company_name") or "Company").strip()
        bank_name = str(payment_info.get("bank") or "").strip()
        pdate = posting_date or datetime.now().strftime("%Y-%m-%d")

        from processes.payment.payment_database import DEFAULT_TEMPLATE_COLUMNS, STANDARD_OUTPUT_COLUMNS
        tmpl_file = PAYMENT_TEMPLATES_DIR / f"{op_type}_Format.xlsx"
        cols = DEFAULT_TEMPLATE_COLUMNS.get(op_type, STANDARD_OUTPUT_COLUMNS)

        if tmpl_file.exists():
            try:
                wb_t = openpyxl.load_workbook(str(tmpl_file), read_only=True)
                ws_t = wb_t.active
                r1 = [c.value for c in next(ws_t.iter_rows(max_row=1))]
                if r1 and any(r1):
                    cols = [str(c).strip() for c in r1 if c]
            except Exception as e:
                logger.warning(f"Using default columns for {op_type}: {e}")

        # Build fresh styled output workbook
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"{op_type}_Payment"
        ws.views.sheetView[0].showGridLines = True

        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_font = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
        regular_font = Font(name="Calibri", size=9)
        bold_font = Font(name="Calibri", size=9, bold=True)
        center_align = Alignment(horizontal="center", vertical="center")
        right_align = Alignment(horizontal="right", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")

        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        total_top_border = Border(
            top=Side(style="thin", color="000000"),
            bottom=Side(style="double", color="000000"),
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
        )

        use_colors = str(workbook_style or "colored").lower() != "plain"

        # Write Header
        ws.append(cols)
        if use_colors:
            ws.row_dimensions[1].height = 24
            for c_idx in range(1, len(cols) + 1):
                cell = ws.cell(row=1, column=c_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = center_align
                cell.border = thin_border

        raw_rec = payment_info.get("raw_record") or {}
        format_rules = rules.get("format_rules", {}) or {}
        default_account_type = str(format_rules.get("default_account_type") or "Domestic")
        payment_method_code = str(format_rules.get("payment_method_code") or "3001")

        # Date source and display format are controlled by the saved output rules.
        date_rules = rules.get("date_rules", {}) or {}
        date_rule = date_rules.get("date_source", "generation_date")
        date_format = str(date_rules.get("date_format", "YYYYMMDD")).upper()
        if date_format not in {"YYYYMMDD", "DDMMYYYY"}:
            date_format = "YYYYMMDD"

        if date_rule == "generation_date" or not posting_date:
            date_value = datetime.now().date()
        else:
            date_value = None
            raw_date = str(posting_date).strip()
            for date_pattern in ("%Y-%m-%d", "%Y%m%d", "%d%m%Y", "%d/%m/%Y", "%m/%d/%Y"):
                try:
                    date_value = datetime.strptime(raw_date, date_pattern).date()
                    break
                except ValueError:
                    continue
            if date_value is None:
                digits = re.sub(r"\D", "", raw_date)
                for date_pattern in ("%Y%m%d", "%d%m%Y"):
                    try:
                        date_value = datetime.strptime(digits, date_pattern).date()
                        break
                    except ValueError:
                        continue
            if date_value is None:
                date_value = datetime.now().date()
        check_date_str = date_value.strftime("%Y%m%d" if date_format == "YYYYMMDD" else "%d%m%Y")

        # Amount formatted string without decimal if integer (e.g. 16561)
        target_amt_num = float(payment_info.get("amount") or 0.0)
        amt_str = str(int(target_amt_num)) if target_amt_num.is_integer() else f"{target_amt_num:.2f}"

        # Source / WIC
        wic_name = payment_info.get("source_wic") or raw_rec.get("SOURCE/WIC") or raw_rec.get("WIC NAME") or "WIC"
        wic_clean = re.sub(r"[^\w]", "_", str(wic_name)).strip("_")

        # Auth code if CARD
        auth_code = raw_rec.get("Author Code") or raw_rec.get("REMARK") or chq_no

        # Standard Remarks Defaults
        default_remark = ""
        default_reason = f"BDT{amt_str}"
        default_card_type = "CHECK"
        default_check_number = chq_no

        if op_type.upper() == "FTR":
            default_remark = f"FTR_BDT{amt_str}"
            default_card_type = "CHECK"
            default_check_number = str(format_rules.get("ftr_check_number") or "FTR")
        elif op_type.upper() == "CARD":
            default_remark = f"{wic_clean}_BDT{amt_str}"
            reason_str = str(auth_code) if str(auth_code).startswith("AUTH") else (f"AUTH{auth_code}" if auth_code and auth_code != "N/A" else f"BDT{amt_str}")
            default_reason = reason_str
            default_card_type = "CARD"
            clean_auth_num = re.sub(r"[^\d]", "", str(auth_code or chq_no)) or chq_no
            default_check_number = clean_auth_num if clean_auth_num and clean_auth_num != "N/A" else ""
        elif op_type.upper() == "CASH":
            default_remark = f"{wic_clean}_BDT{amt_str}"
            default_card_type = "CASH"
            default_check_number = ""
        else:  # CHQ
            default_remark = f"CHQ{chq_no}_BDT{amt_str}"
            default_card_type = "CHECK"
            default_check_number = chq_no

        # Issue & Deposit bank
        issue_bank = payment_info.get("issue_bank") or payment_info.get("bank") or raw_rec.get("ISSUE BANK ") or raw_rec.get("ISSUE BANK") or ""
        deposit_bank = payment_info.get("deposit_bank") or raw_rec.get("DEPOSITED BANK") or raw_rec.get("Deposit Bank  ") or raw_rec.get("Deposit Bank") or ("CASH" if op_type.upper() == "CASH" else issue_bank)
        ac_no_val = str(payment_info.get("account_no") or raw_rec.get("A.C NO") or raw_rec.get("Master Account No/") or "").strip()
        recv_date_val = str(raw_rec.get("RECEIVING DATE") or raw_rec.get("Date") or "").strip()
        cq_date_val = str(raw_rec.get("CQ/ DATE") or raw_rec.get("CQ/ DATE ") or "").strip()
        dep_date_val = str(raw_rec.get("DEPOSITED DATE") or raw_rec.get("Deposited Date") or "").strip()
        post_status_val = str(raw_rec.get("POSTING STATUS") or raw_rec.get("Posting Status") or "PENDING").strip()
        pay_type_val = str(payment_info.get("payment_type") or raw_rec.get("PAYMENT TYPE") or raw_rec.get("Payment Method") or op_type).strip()

        # Dynamic Operation Rules (Excel formula evaluation)
        op_rules = op_rules_all.get(op_type.upper(), {})
        clean_auth = re.sub(r"[^\d]", "", str(auth_code or "")) or str(auth_code or "").replace("AUTH", "").strip()

        formula_context = {
            "WIC": wic_clean,
            "SOURCE": wic_clean,
            "WIC_NAME": wic_clean,
            "AMOUNT": amt_str,
            "CHQ_AMOUNT": amt_str,
            "PAYMENT_AMOUNT": amt_str,
            "TOTAL_PAYABLE_AMOUNT": amt_str,
            "CHQ_NO": chq_no,
            "INSTRUMENT_NO": chq_no,
            "AUTH_CODE": clean_auth,
            "COMPANY": comp_name,
            "COMPANY_NAME": comp_name,
            "ACCOUNT_NO": ac_no_val,
            "AC_NO": ac_no_val,
            "MASTER_ACCOUNT_NO": ac_no_val,
            "BANK": issue_bank,
            "ISSUE_BANK": issue_bank,
            "DEPOSITED_BANK": deposit_bank,
            "DATE": check_date_str,
            "GENERATION_DATE": check_date_str,
            "RECEIVING_DATE": recv_date_val,
            "CQ_DATE": cq_date_val,
            "DEPOSITED_DATE": dep_date_val,
            "POSTING_STATUS": post_status_val,
            "STATUS": post_status_val,
            "PAYMENT_TYPE": pay_type_val,
            "TYPE": pay_type_val,
        }

        vlookup_table = rules.get("vlookup_table", {}) or {}
        op_rules = op_rules_all.get(op_type.upper(), {}) or {}
        col_field_map = op_rules.get("column_field_map") or {}
        if not isinstance(col_field_map, dict):
            col_field_map = {}

        def _get_col_map_spec(name: str):
            target = str(name or "").strip().lower()
            for mk, mv in col_field_map.items():
                if str(mk or "").strip().lower() == target:
                    return mv
            return None

        # Load processing & formatting rules
        proc_rules = rules.get("processing_rules", {})
        skip_zero = proc_rules.get("skip_zero_amount", True)
        decimals = int(proc_rules.get("amount_decimal_places", 4))
        require_msisdn = proc_rules.get("require_valid_msisdn", True)
        omit_total = proc_rules.get("omit_total_row", True)
        amt_num_format = "#,##0." + ("0" * decimals) if decimals > 0 else "#,##0"

        # Export payment column: chosen breakdown column value is written as Payment value.
        export_payment_column = str(payment_column or payment_info.get("payment_column") or "").strip()
        matched_amount_col = str(matched_amount_column or payment_info.get("matched_amount_column") or "").strip()

        def _parse_numeric_text(raw: Any) -> Optional[float]:
            if raw is None:
                return None
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                return float(raw)
            text = str(raw).strip()
            if not text:
                return None
            cleaned = re.sub(r"(?i)\b(?:bdt|tk|taka)\b", "", text).replace(",", "").strip()
            try:
                return float(cleaned)
            except (TypeError, ValueError):
                return None

        def _resolve_export_payment(row_data: Dict[str, Any], row_amt: float):
            if not export_payment_column:
                return row_amt, row_amt
            found, raw = _lookup_breakdown_field(row_data, export_payment_column)
            if not found:
                return row_amt, row_amt
            if matched_amount_col and export_payment_column.lower() == matched_amount_col.lower():
                # Same column used for matching; honour any inline edits to row amount.
                return row_amt, row_amt
            if raw is None:
                return "", 0.0
            raw_text = _cell_to_text(raw).strip()
            if not raw_text:
                return "", 0.0
            num_val = _parse_numeric_text(raw_text)
            if num_val is not None:
                rounded = round(num_val, decimals)
                return rounded, rounded
            return raw_text, 0.0

        # Write Data Rows (Strictly only valid MSISDN rows; ignore empty/total/zero rows)
        valid_rows = []
        for r in breakdown_rows:
            m = str(r.get("msisdn") or "").strip()
            if require_msisdn and (not m or "total" in m.lower()):
                continue
            a = float(r.get("amount") or 0.0)
            if skip_zero and round(a, decimals) <= 0.0:
                continue
            valid_rows.append(r)

        total_amt = 0.0
        for r_idx, row_data in enumerate(valid_rows, start=2):
            msisdn_val = normalize_msisdn(str(row_data.get("msisdn") or "").strip())
            if not msisdn_val:
                continue
            amt_val = round(float(row_data.get("amount") or 0.0), decimals)
            payment_value, payment_num = _resolve_export_payment(row_data, amt_val)
            total_amt += payment_num
            acc_val = str(row_data.get("account_no") or payment_info.get("account_no") or "").strip()

            row_ctx = dict(formula_context)
            row_ctx["MSISDN"] = msisdn_val
            row_ctx["MOBILE"] = msisdn_val
            row_ctx["ROW_AMOUNT"] = f"{amt_val:.{decimals}f}"
            row_ctx["PAYMENT_VALUE"] = str(payment_value)
            # Expose uploaded breakdown columns as {BD_<COLUMN>} formula tokens.
            raw_col_values = row_data.get("column_values") or row_data.get("raw_values") or {}
            if isinstance(raw_col_values, dict):
                for col_name, col_value in raw_col_values.items():
                    token_key = _formula_token_key(col_name)
                    if token_key:
                        row_ctx["BD_" + token_key] = _cell_to_text(col_value)
            bd_canonical = {
                "MSISDN": msisdn_val,
                "AMOUNT": f"{amt_val:.{decimals}f}",
                "ACCOUNT": row_data.get("account_no", ""),
                "ACCOUNT_NO": row_data.get("account_no", ""),
                "REMARKS": row_data.get("remarks", ""),
            }
            for col_name, col_value in bd_canonical.items():
                row_ctx["BD_" + _formula_token_key(col_name)] = _cell_to_text(col_value)
            row_base_ctx = dict(row_ctx)
            row_norm = dict(row_data)
            row_norm["msisdn"] = msisdn_val

            # Apply persisted per-column source rules for canonical FTR/format fields.
            for canonical_key, context_keys in CANONICAL_SOURCE_ALIASES.items():
                mapped_spec = _get_col_map_spec(canonical_key)
                if mapped_spec is None:
                    continue
                mapped_value = resolve_column_spec_value(
                    mapped_spec, row_base_ctx, row_norm, vlookup_table, payment_value
                )
                if mapped_value is None:
                    continue
                for ck in context_keys:
                    row_ctx[ck] = mapped_value

            # Resolve operation formulas per row so mapped source fields feed Excel formulas.
            row_effective = resolve_payment_formulas(rules, op_type, row_ctx)
            cur_wic = str(row_ctx.get("WIC") or "")
            cur_company = str(row_ctx.get("COMPANY") or comp_name)
            cur_amount = str(row_ctx.get("AMOUNT") or "")
            cur_chq = str(row_ctx.get("CHQ_NO") or chq_no)
            cur_bank = str(row_ctx.get("ISSUE_BANK") or issue_bank)
            cur_dep_bank = str(row_ctx.get("DEPOSITED_BANK") or deposit_bank)
            cur_account = str(row_ctx.get("ACCOUNT_NO") or ac_no_val)
            cur_date = str(row_ctx.get("GENERATION_DATE") or check_date_str)
            cur_auth = str(row_ctx.get("AUTH_CODE") or "")
            op_u = op_type.upper()

            if op_u == "FTR":
                default_remark = f"FTR_BDT{cur_amount}"
                default_reason = f"BDT{cur_amount}"
                default_card_type = "CHECK"
                default_check_number = str(format_rules.get("ftr_check_number") or "FTR")
            elif op_u == "CARD":
                default_remark = f"{cur_wic}_BDT{cur_amount}"
                default_reason = cur_auth if cur_auth.startswith("AUTH") else (
                    f"AUTH{cur_auth}" if cur_auth and cur_auth != "N/A" else f"BDT{cur_amount}"
                )
                default_card_type = "CARD"
                clean_auth_num = re.sub(r"[^\d]", "", cur_auth or cur_chq) or cur_chq
                default_check_number = clean_auth_num if clean_auth_num and clean_auth_num != "N/A" else ""
            elif op_u == "CASH":
                default_remark = f"{cur_wic}_BDT{cur_amount}"
                default_reason = f"BDT{cur_amount}"
                default_card_type = "CASH"
                default_check_number = ""
            else:
                default_remark = f"CHQ{cur_chq}_BDT{cur_amount}"
                default_reason = f"BDT{cur_amount}"
                default_card_type = "CHECK"
                default_check_number = cur_chq

            remarks_formula = row_effective.get("remarks_formula")
            reason_formula = row_effective.get("reason_code_formula")
            card_type_rule = row_effective.get("card_type")
            check_number_rule = row_effective.get("check_number")
            rem_val = evaluate_excel_formula(remarks_formula, row_ctx, vlookup_table) if remarks_formula else default_remark
            reason_val = evaluate_excel_formula(reason_formula, row_ctx, vlookup_table) if reason_formula else default_reason
            card_type_val = card_type_rule if card_type_rule else default_card_type
            check_val = evaluate_excel_formula(check_number_rule, row_ctx, vlookup_table) if check_number_rule else default_check_number

            def _resolve_mapped_col(c_name: str) -> Optional[str]:
                spec = _get_col_map_spec(c_name)
                if spec is None:
                    default_spec = FORMAT_FIELD_DEFAULT_SPECS.get(str(c_name).strip().upper())
                    if not default_spec or str(c_name).strip().upper() in ("REMARKS", "REASON CODE", "CHECK NUMBER"):
                        return None
                    spec = default_spec
                spec_u = str(spec).strip().upper()
                if str(c_name).strip().upper() == "PAYMENT AMOUNT" and spec_u in ("BREAKDOWN:AMOUNT", "EXPORT_SELECTED"):
                    return payment_value
                return resolve_column_spec_value(spec, row_ctx, row_norm, vlookup_table, payment_value)

            row_values = []
            for col_name in cols:
                cl = col_name.upper().strip()
                mapped_val = _resolve_mapped_col(col_name)
                if mapped_val is not None:
                    row_values.append(mapped_val)
                elif "MSISDN" in cl or "MOBILE" in cl:
                    row_values.append(row_ctx.get("MSISDN", msisdn_val))
                elif "PAYMENT AMOUNT" in cl or ("AMOUNT" in cl and "TOTAL" not in cl):
                    row_values.append(payment_value)
                elif "ACCOUNT TYPE" in cl:
                    row_values.append(default_account_type)
                elif "PAYMENT METHOD" in cl:
                    row_values.append(payment_method_code)
                elif "REMARK" in cl:
                    row_values.append(rem_val)
                elif "REASON" in cl:
                    row_values.append(reason_val)
                elif "BRANCH" in cl:
                    row_values.append(cur_dep_bank)
                elif "BANK" in cl:
                    row_values.append(cur_bank)
                elif "CARD HOLDER" in cl:
                    row_values.append("")
                elif "CARD TYPE" in cl:
                    row_values.append(card_type_val)
                elif "CREDIT CARD" in cl or "CARD NO" in cl:
                    row_values.append("")
                elif "CHECK NUMBER" in cl or "CHQ" in cl or "RECEIPT" in cl:
                    row_values.append(check_val)
                elif "CHECK DATE" in cl:
                    row_values.append(cur_date)
                elif "ACCOUNT HOLDER" in cl or "COMPANY" in cl:
                    row_values.append(cur_company)
                elif cl in ("SL", "#"):
                    row_values.append(r_idx - 1)
                elif "ACCOUNT" in cl or "ACCT" in cl:
                    row_values.append(cur_account)
                elif "DATE" in cl:
                    row_values.append(cur_date)
                else:
                    row_values.append("")

            # Sanitize strings so user-controlled values cannot become live Excel formulas.
            safe_row_values = [sanitize_formula_value(v) for v in row_values]
            ws.append(safe_row_values)
            if use_colors:
                ws.row_dimensions[r_idx].height = 20

            for c_idx, val in enumerate(safe_row_values, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                if use_colors:
                    cell.font = regular_font
                    cell.border = thin_border
                col_name = cols[c_idx - 1].upper()

                if "AMOUNT" in col_name and "TOTAL" not in col_name:
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        if use_colors:
                            cell.alignment = right_align
                        cell.number_format = amt_num_format
                    else:
                        if use_colors:
                            cell.alignment = left_align
                        cell.number_format = "@"
                elif col_name in ("SL", "#"):
                    if use_colors:
                        cell.alignment = center_align
                elif "MSISDN" in col_name or "MOBILE" in col_name or "DATE" in col_name or "ACCOUNT" in col_name or "CHECK" in col_name or "CHQ" in col_name:
                    if use_colors:
                        cell.alignment = center_align
                    cell.number_format = "@"
                elif use_colors:
                    cell.alignment = left_align

        # Auto-adjust column widths (Total summary row omitted per user requirement)
        for col_idx in range(1, len(cols) + 1):
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = max(len(cols[col_idx - 1]) + 6, 15)

        # File naming: Payment_<Company>_<Type>_<Amount>_<Timestamp>.xlsx
        clean_comp = re.sub(r"[^\w\-]", "_", comp_name)[:25]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"Payment_{clean_comp}_{op_type}_{int(total_amt)}_{timestamp}.xlsx"
        output_path = PAYMENT_PROCESSED_DIR / filename
        output_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(str(output_path))

        # Log to recent history
        batch_id = f"PAY-{datetime.now().strftime('%y%m%d%H%M%S')}"
        summary = {
            "batch_id": batch_id,
            "filename": filename,
            "output_path": str(output_path),
            "company_name": comp_name,
            "operation_type": op_type,
            "payment_type": op_type,
            "target_amount": float(payment_info.get("amount") or 0.0),
            "total_amount": round(total_amt, 2),
            "record_count": len(breakdown_rows),
            "msisdn_count": len(breakdown_rows),
            "chq_no": chq_no,
            "bank": bank_name,
            "payment_column": export_payment_column or matched_amount_col,
            "matched_amount_column": matched_amount_col,
            "processed_at": pd.Timestamp.now().strftime("%d %b %Y, %I:%M %p"),
        }
        self._log_history(summary)

        return summary

    def _log_history(self, item: Dict[str, Any]) -> None:
        with PAYMENT_HISTORY_LOCK:
            PAYMENT_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
            history: List[Dict[str, Any]] = []
            if PAYMENT_HISTORY_FILE.exists():
                try:
                    with open(PAYMENT_HISTORY_FILE, "r", encoding="utf-8") as f:
                        history = json.load(f)
                except Exception:
                    history = []
            history.insert(0, item)
            history = history[:100]  # Keep last 100 batches
            atomic_write_json(PAYMENT_HISTORY_FILE, history, indent=2)

    def get_recent_history(self) -> List[Dict[str, Any]]:
        with PAYMENT_HISTORY_LOCK:
            if PAYMENT_HISTORY_FILE.exists():
                try:
                    with open(PAYMENT_HISTORY_FILE, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception:
                    pass
        return []
