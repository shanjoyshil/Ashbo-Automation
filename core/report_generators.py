"""
Report Generators Engine for IR Operations.

Implements rule-based report extraction and Excel formatting for:
1. Pre Bar Reports (from Prebar source):
   - Pre Bar Report of Null Account
   - Pre Bar Report of Individual account are BillCycle
   - Taxing_Type_Class_Change — Null to IND
2. Credit Limit Enhancement Reports (from Credit Limit Enhancement source):
   - Daily Activation Report of Individual A/C
   - Credit limit enhancement Corporate Individual A/C
3. Welcome Call Reports (from Welcome Call source):
   - Daily activation report of corporate A/C
4. Dunning Class Reports (from Dunning Class source):
   - 10 specific audit and anomaly extraction rules
5. CDR Reports (Multi-file CDR processing)
"""

import os
import re
import math
import zipfile
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from core.security import sanitize_formula_value

logger = logging.getLogger(__name__)

# Lightweight in-memory dataframe cache for instant report generation & preview
_DF_CACHE = {}


def clear_dataframe_cache() -> None:
    """Clear in-memory cached dataframes."""
    global _DF_CACHE
    _DF_CACHE.clear()


def _load_dataframe(
    file_path: Union[Path, str, Sequence[Union[Path, str]]],
    nrows: Optional[int] = None,
) -> pd.DataFrame:
    """
    Load dataframe from one or multiple .csv, .xlsx, .xls, or .zip files with smart caching.
    When multiple files are provided for the same report slot, reads and concatenates them cleanly.
    """
    global _DF_CACHE
    if isinstance(file_path, (list, tuple)):
        paths = [Path(p) for p in file_path if p is not None]
        if not paths:
            raise FileNotFoundError("No source files provided.")
        if len(paths) == 1:
            return _load_dataframe(paths[0], nrows=nrows)

        dfs: List[pd.DataFrame] = []
        if nrows is not None:
            per_file = max(1, (nrows + len(paths) - 1) // len(paths))
            for p in paths:
                dfs.append(_load_dataframe(p, nrows=per_file))
        else:
            for p in paths:
                dfs.append(_load_dataframe(p, nrows=None))
        return pd.concat(dfs, ignore_index=True) if len(dfs) > 1 else dfs[0]

    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"Source file not found: {file_path}")

    # Use cache for full-file reads (nrows is None)
    if nrows is None:
        try:
            mtime = file_path.stat().st_mtime
            cache_key = (str(file_path.resolve()), mtime)
            if cache_key in _DF_CACHE:
                return _DF_CACHE[cache_key].copy()
        except Exception:
            pass

    ext = file_path.suffix.lower()
    df = None
    if ext == ".csv":
        # Try utf-8, fallback to latin1
        try:
            df = pd.read_csv(file_path, nrows=nrows, low_memory=False)
        except UnicodeDecodeError:
            df = pd.read_csv(file_path, nrows=nrows, encoding="latin1", low_memory=False)
    elif ext in (".xlsx", ".xls"):
        df = pd.read_excel(file_path, nrows=nrows)
    elif ext == ".zip":
        with zipfile.ZipFile(file_path, "r") as z:
            csv_names = [n for n in z.namelist() if n.lower().endswith(".csv") and not n.startswith("__MACOSX")]
            excel_names = [n for n in z.namelist() if n.lower().endswith((".xlsx", ".xls")) and not n.startswith("__MACOSX")]

            if csv_names:
                # Sort for deterministic part ordering (e.g. part1, part2)
                csv_names.sort()
                if nrows is not None:
                    with z.open(csv_names[0]) as f:
                        df = pd.read_csv(f, nrows=nrows, low_memory=False)
                else:
                    dfs = []
                    for name in csv_names:
                        with z.open(name) as f:
                            try:
                                dfs.append(pd.read_csv(f, low_memory=False))
                            except UnicodeDecodeError:
                                with z.open(name) as f2:
                                    dfs.append(pd.read_csv(f2, encoding="latin1", low_memory=False))
                    df = pd.concat(dfs, ignore_index=True) if len(dfs) > 1 else dfs[0]
            elif excel_names:
                excel_names.sort()
                with z.open(excel_names[0]) as f:
                    df = pd.read_excel(f, nrows=nrows)
            else:
                raise ValueError("No readable .csv or .xlsx found inside the ZIP archive.")
    else:
        raise ValueError(f"Unsupported format: {ext}")

    if nrows is None:
        try:
            if len(_DF_CACHE) >= 3:
                _DF_CACHE.pop(next(iter(_DF_CACHE)))
            _DF_CACHE[cache_key] = df.copy()
        except Exception:
            pass

    return df


def _normalize_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Standardize column names to lowercase stripped strings for matching."""
    df = df.copy()
    col_map = {c: str(c).strip().lower() for c in df.columns}
    return df, col_map


def _find_col(col_map: Dict[str, str], *candidates: str) -> Optional[str]:
    """Find actual column name matching any of candidate names (case-insensitive)."""
    for orig, norm in col_map.items():
        for cand in candidates:
            if norm == cand.lower():
                return orig
    return None


_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")

_EXCEL_THIN_SIDE = Side(border_style="thin", color="64748B")
_EXCEL_BORDER = Border(
    left=_EXCEL_THIN_SIDE,
    right=_EXCEL_THIN_SIDE,
    top=_EXCEL_THIN_SIDE,
    bottom=_EXCEL_THIN_SIDE,
)
_EXCEL_HEADER_FONT = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
_EXCEL_HEADER_FILL = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
_EXCEL_HEADER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)
_EXCEL_DATA_FONT = Font(name="Calibri", size=9, color="0F172A")
_EXCEL_NUM_ALIGN = Alignment(horizontal="right", vertical="center")
_EXCEL_TEXT_ALIGN = Alignment(horizontal="left", vertical="center")


def coerce_excel_number(val: Any) -> Any:
    """
    Convert numeric values and purely numeric strings (up to 15 digits, without
    meaningful leading zeros) to native Python int/float for Excel Number mode.
    """
    if val is None or isinstance(val, bool):
        return val
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        if val.is_integer() and abs(val) < 10**15:
            return int(val)
        return val

    # Handle numpy scalar numeric types
    if hasattr(val, "item") and not isinstance(val, (str, bytes)):
        try:
            return coerce_excel_number(val.item())
        except Exception:
            pass

    if isinstance(val, str):
        s = val.strip()
        if not s:
            return ""
        if _INT_RE.match(s):
            digits = s.lstrip("-")
            if len(digits) > 15 or (len(digits) > 1 and digits.startswith("0")):
                return s
            return int(s)
        if _FLOAT_RE.match(s):
            digits = s.lstrip("-")
            int_part, frac_part = digits.split(".", 1)
            if (len(int_part) + len(frac_part)) > 15 or (
                len(int_part) > 1 and int_part.startswith("0")
            ):
                return s
            if frac_part.strip("0") == "":
                return int(float(s))
            return float(s)

    return val


def prepare_numeric_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of df with numeric strings/whole floats normalized to Python int/float."""
    out = df.copy()
    for col in out.columns:
        series = out[col]
        if pd.api.types.is_integer_dtype(series):
            continue
        if pd.api.types.is_float_dtype(series):
            non_na = series.dropna()
            if not non_na.empty and bool(((non_na % 1) == 0).all()) and float(non_na.abs().max()) < 10**15:
                out[col] = series.astype("Int64")
            continue
        if pd.api.types.is_object_dtype(series) or isinstance(series.dtype, pd.StringDtype):
            out[col] = series.map(coerce_excel_number)
    return out


def format_display_value(val: Any) -> Tuple[str, bool]:
    """
    Format a cell value for clean plain/HTML table rendering without scientific notation
    or spurious '.0' decimals, returning (display_text, is_numeric).
    """
    coerced = coerce_excel_number(val)
    if coerced is None or coerced == "":
        return "", False
    if isinstance(coerced, int) and not isinstance(coerced, bool):
        return str(coerced), True
    if isinstance(coerced, float):
        if coerced.is_integer() and abs(coerced) < 10**15:
            return str(int(coerced)), True
        return format(coerced, "f").rstrip("0").rstrip(".") or "0", True
    return str(coerced), False


def write_styled_excel(df: pd.DataFrame, output_path: Path, sheet_name: str = "Sheet1") -> None:
    """
    Export dataframe to a cleanly bordered Excel workbook with true Number mode ('0')
    on all numeric cells so MSISDN, ACCT_CODE, and limits copy-paste cleanly without
    scientific notation or 'Number Stored as Text' warnings.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    numeric_df = prepare_numeric_dataframe(df)

    with pd.ExcelWriter(str(output_path), engine="openpyxl") as writer:
        numeric_df.to_excel(writer, sheet_name=sheet_name, index=False)
        ws = writer.sheets[sheet_name]

        col_count = len(numeric_df.columns)
        for col_idx in range(1, col_count + 1):
            cell = ws.cell(row=1, column=col_idx)
            if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "-", "@")):
                cell.value = sanitize_formula_value(cell.value)
            cell.font = _EXCEL_HEADER_FONT
            cell.fill = _EXCEL_HEADER_FILL
            cell.alignment = _EXCEL_HEADER_ALIGN
            cell.border = _EXCEL_BORDER

        max_row = ws.max_row or 1
        for row in ws.iter_rows(min_row=2, max_row=max_row, min_col=1, max_col=col_count):
            for cell in row:
                cell.border = _EXCEL_BORDER
                cell.font = _EXCEL_DATA_FONT
                val = cell.value
                if isinstance(val, int) and not isinstance(val, bool):
                    cell.number_format = "0"
                    cell.alignment = _EXCEL_NUM_ALIGN
                elif isinstance(val, float):
                    cell.number_format = "General"
                    cell.alignment = _EXCEL_NUM_ALIGN
                else:
                    cell.alignment = _EXCEL_TEXT_ALIGN
                    if isinstance(val, str) and val.startswith(('=', '+', '-', '@')):
                        cell.value = sanitize_formula_value(val)

        # Compute generous column widths from formatted display strings so integers never show '###'
        sample_df = numeric_df.head(500)
        for col_idx, col_name in enumerate(numeric_df.columns, start=1):
            s = sample_df[col_name].dropna().map(lambda v: format_display_value(v)[0])
            max_val_len = int(s.str.len().max()) if not s.empty else 0
            col_width = min(max(max(max_val_len, len(str(col_name))) + 4, 12), 55)
            ws.column_dimensions[get_column_letter(col_idx)].width = col_width


def _format_excel(df: pd.DataFrame, output_path: Path, sheet_name: str = "Sheet1") -> None:
    """Export dataframe to clean styled Excel workbook."""
    write_styled_excel(df, output_path, sheet_name=sheet_name)


def _safe_msisdn(val) -> str:
    """Normalize MSISDN string ensuring 88 prefix."""
    if pd.isna(val) or val is None:
        return ""
    val_str = str(val).strip()
    if val_str.endswith(".0"):
        val_str = val_str[:-2]
    val_str = "".join(ch for ch in val_str if ch.isdigit())
    if not val_str:
        return ""
    if val_str.startswith("01"):
        return "88" + val_str
    if val_str.startswith("1") and len(val_str) == 10:
        return "880" + val_str
    if not val_str.startswith("88") and len(val_str) >= 10:
        return "88" + val_str
    return val_str


# ============================================================================
# 1. PREBAR REPORT GENERATORS
# ============================================================================

def generate_prebar_null_to_ind(file_path: Path, output_path: Path) -> int:
    """
    Taxing_Type_Class_Change — Null to IND
    Rule: customer_type is null/empty/NaN or 'null'
    Output: MSISDN, TAXING Model, Account SUB Type, Customer Class
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    msisdn_col = _find_col(col_map, "msisdn", "mobile", "phone_number") or df.columns[0]
    cust_col = _find_col(col_map, "customer_type", "cust_type", "type")

    if cust_col:
        is_null_cust = df[cust_col].isna() | (df[cust_col].astype(str).str.strip().str.lower().isin(["", "null", "nan", "none"]))
        filtered = df[is_null_cust].copy()
    else:
        filtered = df.copy()

    msisdns = filtered[msisdn_col].apply(_safe_msisdn)
    valid_mask = msisdns != ""
    filtered = filtered[valid_mask].copy()
    msisdns = msisdns[valid_mask]

    out_df = pd.DataFrame({
        "MSISDN": msisdns.tolist(),
        "TAXING Model": "Robi Standard CPS",
        "Account SUB Type": "Individual",
        "Customer Class": "Individual",
    })

    _format_excel(out_df, output_path, sheet_name="Taxing_Class_Change")
    return len(out_df)


def generate_prebar_null_account(file_path: Path, output_path: Path) -> int:
    """
    Pre Bar Report of Null Account
    Rule: customer_type is null/NaN or 'null' (case-insensitive)
    Output: all original columns preserved
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    cust_col = _find_col(col_map, "customer_type", "cust_type")
    if cust_col:
        is_null_type = df[cust_col].isna() | df[cust_col].astype(str).str.strip().str.lower().isin(["null", "nan", "none", ""])
        filtered = df[is_null_type].copy()
    else:
        filtered = df.copy()

    _format_excel(filtered, output_path, sheet_name="Null_Account")
    return len(filtered)


def generate_prebar_individual_billcycle(file_path: Path, output_path: Path) -> int:
    """
    Pre Bar Report of Individual account are BillCycle
    Rule: customer_type == 'Individual' and credit_class == 'billcycle'
    Output: all original columns preserved
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    cust_col = _find_col(col_map, "customer_type", "cust_type")
    class_col = _find_col(col_map, "credit_class", "creditclass", "class")

    mask = pd.Series(True, index=df.index)
    if cust_col:
        mask = mask & (df[cust_col].astype(str).str.strip().str.lower() == "individual")
    if class_col:
        mask = mask & (df[class_col].astype(str).str.strip().str.lower() == "billcycle")

    filtered = df[mask].copy()
    _format_excel(filtered, output_path, sheet_name="Individual_BillCycle")
    return len(filtered)


# ============================================================================
# 2. CREDIT LIMIT ENHANCEMENT REPORT GENERATORS
# ============================================================================

def generate_enhancement_daily_activation_ind(file_path: Path, output_path: Path) -> int:
    """
    Daily Activation Report of Individual A/C
    Rule: CUSTOMER_TYPE == 'Individual', NEW_LIMIT > 200, ACCT_CODE does not end with .IR
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    cust_col = _find_col(col_map, "customer_type", "cust_type")
    limit_col = _find_col(col_map, "new_limit", "newlimit", "credit_limit")
    acct_col = _find_col(col_map, "acct_code", "account_code", "acct_num")

    mask = pd.Series(True, index=df.index)
    if cust_col:
        mask = mask & (df[cust_col].astype(str).str.strip().str.lower() == "individual")
    if limit_col:
        num_limits = pd.to_numeric(df[limit_col], errors="coerce").fillna(0)
        mask = mask & (num_limits > 200)
    if acct_col:
        mask = mask & (~df[acct_col].astype(str).str.strip().str.upper().str.endswith(".IR"))

    filtered = df[mask].copy()
    _format_excel(filtered, output_path, sheet_name="Daily_Activation_Ind")
    return len(filtered)


def generate_enhancement_corporate_ind(file_path: Path, output_path: Path) -> int:
    """
    Credit limit enhancement Corporate Individual A/C
    Rule: CUSTOMER_TYPE == 'Corporate Individual', NEW_LIMIT > 5000
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    cust_col = _find_col(col_map, "customer_type", "cust_type")
    limit_col = _find_col(col_map, "new_limit", "newlimit", "credit_limit")

    mask = pd.Series(True, index=df.index)
    if cust_col:
        mask = mask & (df[cust_col].astype(str).str.strip().str.lower() == "corporate individual")
    if limit_col:
        num_limits = pd.to_numeric(df[limit_col], errors="coerce").fillna(0)
        mask = mask & (num_limits > 5000)

    filtered = df[mask].copy()
    _format_excel(filtered, output_path, sheet_name="Corp_Ind_Enhancement")
    return len(filtered)


# ============================================================================
# 3. WELCOME CALL REPORT GENERATOR
# ============================================================================

def generate_welcome_call_corporate(file_path: Path, output_path: Path) -> int:
    """
    Daily activation report of corporate A/C
    Rule: customer_type == 'Corporate Individual', credit_limit > 300, STATUS == 'Active'
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    cust_col = _find_col(col_map, "customer_type", "cust_type")
    limit_col = _find_col(col_map, "credit_limit", "creditlimit")
    status_col = _find_col(col_map, "status", "sub_status")

    mask = pd.Series(True, index=df.index)
    if cust_col:
        mask = mask & (df[cust_col].astype(str).str.strip().str.lower() == "corporate individual")
    if limit_col:
        num_limits = pd.to_numeric(df[limit_col], errors="coerce").fillna(0)
        mask = mask & (num_limits > 300)
    if status_col:
        mask = mask & (df[status_col].astype(str).str.strip().str.lower() == "active")

    filtered = df[mask].copy()
    _format_excel(filtered, output_path, sheet_name="Corporate_Activation")
    return len(filtered)


# ============================================================================
# 4. DUNNING CLASS 10 AUDIT REPORT GENERATORS
# ============================================================================

def generate_dunning_audit(rule_id: str, file_path: Path, output_path: Path) -> Tuple[int, str]:
    """
    Generate one of the 10 Dunning Class audit exception reports:
    1. Individual connections having a master account
    2. Corporate connections tagged with individual customer type
    3. Individual connections without a dunning class
    4. Individual connections with incorrect dunning class (must be 90 days dunning class)
    5. Bill medium must be e-bill for individual connections (no paper bill should be assigned)
    6. Billing cycle must not be G4 (staff) for individual connections
    7. Incorrect assignment of 5% auto-debit discount
    8. Incorrectly assigned Auto Debit / Auto Bills Pay class
    9. Mismatch between Credit Policy and Dunning Class
    10. Incorrectly assigned No Barring facility for individual connections
    """
    df = _load_dataframe(file_path)
    df, col_map = _normalize_cols(df)

    cust_col = _find_col(col_map, "customer_type", "cust_type", "customer_class")
    master_col = _find_col(col_map, "master_acct_code", "master_acct", "master_code", "parent_acct")
    dunning_col = _find_col(col_map, "dunning_class", "dunning_schedule", "dunning")
    bill_medium_col = _find_col(col_map, "bill_medium", "bill_delivery_mode", "medium")
    billcycle_col = _find_col(col_map, "billcycle", "bill_cycle", "cycle")
    discount_col = _find_col(col_map, "discount", "discount_type", "auto_debit_discount")
    autodebit_col = _find_col(col_map, "auto_debit", "auto_pay", "auto_bill_pay", "autobillpay")
    policy_col = _find_col(col_map, "credit_policy", "creditpolicy", "policy")
    barring_col = _find_col(col_map, "barring_facility", "no_barring", "barring", "facility")

    mask = pd.Series(False, index=df.index)
    title = ""

    if rule_id == "dunning_1_ind_with_master":
        title = "Individual with Master Account"
        is_ind = df[cust_col].astype(str).str.strip().str.lower().str.contains("individual") if cust_col else pd.Series(True, index=df.index)
        has_master = df[master_col].notna() & (~df[master_col].astype(str).str.strip().str.lower().isin(["", "nan", "null", "none", "0"])) if master_col else pd.Series(False, index=df.index)
        mask = is_ind & has_master

    elif rule_id == "dunning_2_corp_tagged_ind":
        title = "Corporate tagged Individual"
        # Corporate name/tagging but customer type is individual
        is_ind = df[cust_col].astype(str).str.strip().str.lower() == "individual" if cust_col else pd.Series(False, index=df.index)
        has_corp_master = df[master_col].astype(str).str.strip().str.upper().str.contains("CORP|ENT|LTD|PVT") if master_col else pd.Series(False, index=df.index)
        mask = is_ind & has_corp_master

    elif rule_id == "dunning_3_ind_without_dunning":
        title = "Individual without Dunning Class"
        is_ind = df[cust_col].astype(str).str.strip().str.lower().str.contains("individual") if cust_col else pd.Series(True, index=df.index)
        no_dunning = df[dunning_col].isna() | df[dunning_col].astype(str).str.strip().str.lower().isin(["", "null", "nan", "none"]) if dunning_col else pd.Series(True, index=df.index)
        mask = is_ind & no_dunning

    elif rule_id == "dunning_4_ind_incorrect_dunning_class":
        title = "Individual Incorrect Dunning (Not 90 Days)"
        is_ind = df[cust_col].astype(str).str.strip().str.lower().str.contains("individual") if cust_col else pd.Series(True, index=df.index)
        # Must be 90 days dunning class
        if dunning_col:
            not_90 = ~df[dunning_col].astype(str).str.contains("90")
            mask = is_ind & not_90
        else:
            mask = is_ind

    elif rule_id == "dunning_5_bill_medium_not_ebill":
        title = "Individual Bill Medium not e-Bill"
        is_ind = df[cust_col].astype(str).str.strip().str.lower().str.contains("individual") if cust_col else pd.Series(True, index=df.index)
        if bill_medium_col:
            is_paper = ~df[bill_medium_col].astype(str).str.strip().str.lower().str.contains("e-bill|ebill|email|sms")
            mask = is_ind & is_paper
        else:
            mask = is_ind

    elif rule_id == "dunning_6_billing_cycle_g4_staff":
        title = "Individual with G4 Staff Cycle"
        is_ind = df[cust_col].astype(str).str.strip().str.lower().str.contains("individual") if cust_col else pd.Series(True, index=df.index)
        if billcycle_col:
            is_g4 = df[billcycle_col].astype(str).str.strip().str.upper().str.contains("G4|STAFF")
            mask = is_ind & is_g4
        else:
            mask = is_ind

    elif rule_id == "dunning_7_incorrect_auto_debit_discount":
        title = "Incorrect 5% Auto-Debit Discount"
        if discount_col:
            has_disc = df[discount_col].astype(str).str.contains("5%|auto|discount", case=False)
            no_auto = df[autodebit_col].isna() | ~df[autodebit_col].astype(str).str.contains("yes|active|true|1", case=False) if autodebit_col else pd.Series(True, index=df.index)
            mask = has_disc & no_auto
        else:
            mask = pd.Series(False, index=df.index)

    elif rule_id == "dunning_8_incorrect_auto_bills_pay_class":
        title = "Incorrect Auto Debit Class"
        if autodebit_col:
            has_class = df[autodebit_col].astype(str).str.contains("auto", case=False)
            mask = has_class
        else:
            mask = pd.Series(False, index=df.index)

    elif rule_id == "dunning_9_mismatch_policy_dunning":
        title = "Policy and Dunning Mismatch"
        if policy_col and dunning_col:
            # Check policy vs dunning discrepancy
            mask = (df[policy_col].astype(str).str.strip() != "") & (df[dunning_col].astype(str).str.strip() == "")
        else:
            mask = pd.Series(False, index=df.index)

    elif rule_id == "dunning_10_no_barring_facility_ind":
        title = "Individual with No Barring Facility"
        is_ind = df[cust_col].astype(str).str.strip().str.lower().str.contains("individual") if cust_col else pd.Series(True, index=df.index)
        if barring_col:
            has_no_barring = df[barring_col].astype(str).str.contains("no barring|nobarring|vip|exempt", case=False)
            mask = is_ind & has_no_barring
        else:
            mask = is_ind

    filtered = df[mask].copy()
    sheet_name = title[:30].replace("/", "_").replace(":", "_")
    _format_excel(filtered, output_path, sheet_name=sheet_name)
    return len(filtered), title
