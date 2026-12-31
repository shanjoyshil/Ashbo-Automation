"""Pure formatting, MSISDN extraction, card expiry, and KPI helpers for IR Unbill."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd


def _clean_str(val: Any) -> str:
    """Convert value to clean stripped string, removing floating .0."""
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


def _format_msisdn(val: Any) -> str:
    """Format any Bangladesh mobile number to standard 8801[3-9]XXXXXXXX."""
    raw = _clean_str(val)
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if digits.startswith("880") and len(digits) == 13:
        return digits
    if digits.startswith("0") and len(digits) == 11:
        return "88" + digits
    if len(digits) == 10 and digits.startswith("1"):
        return "880" + digits
    if digits.startswith("88") and len(digits) == 12 and digits[2] == "1":
        return "880" + digits[2:]
    return digits


def _extract_msisdn_from_remarks(val: Any) -> Optional[str]:
    """
    Extract clean 13-digit 8801[3-9]XXXXXXXX MSISDN from freeform text / Remarks.
    E.g. '8801722919490IRUB' -> '8801722919490'
         'IRUB-8801819234567' -> '8801819234567'
    """
    text = _clean_str(val)
    if not text:
        return None
    m = re.search(r"(?:88)?(01[3-9]\d{8})", text)
    if m:
        return "88" + m.group(1)
    m2 = re.search(r"(?<!\d)(1[3-9]\d{8})(?!\d)", text)
    if m2:
        return "880" + m2.group(1)
    return None


def _find_col_by_aliases(columns: List[str], aliases: List[str]) -> Optional[str]:
    """Find column matching any alias (case-insensitive, ignoring special chars)."""
    norm_cols = {re.sub(r"[_\s\.\-]", "", str(c).lower()): c for c in columns}
    for alias in aliases:
        norm_alias = re.sub(r"[_\s\.\-]", "", alias.lower())
        if norm_alias in norm_cols:
            return norm_cols[norm_alias]
    for alias in aliases:
        norm_alias = re.sub(r"[_\s\.\-]", "", alias.lower())
        for nc, orig in norm_cols.items():
            if norm_alias in nc:
                return orig
    return None


def _find_msisdn_col(columns: List[str], df: Optional[pd.DataFrame] = None) -> Optional[str]:
    """Find MSISDN column by header name or sample values."""
    aliases = [
        "msisdn",
        "subscriber_no",
        "subscriber no",
        "mobile",
        "mobile_no",
        "phone",
        "phone_number",
        "service_no",
        "service_number",
        "sub_id",
        "sub_number",
    ]
    col = _find_col_by_aliases(columns, aliases)
    if col:
        return col

    if df is not None and not df.empty:
        for c in columns:
            series = df[c].dropna().astype(str).str.strip()
            if series.empty:
                continue
            sample = series.head(25)
            bd_count = sum(1 for v in sample if re.match(r"^(?:8801|01|1)[3-9]\d{7,8}$", re.sub(r"\D", "", v)))
            if bd_count >= max(2, len(sample) // 3):
                return c

    return columns[0] if columns else None


def is_card_expired(exp_val: Any, ref_date: Optional[datetime] = None) -> Tuple[bool, str]:
    """
    Check if a card expiry string indicates expiration.
    Expected formats: MMYY (e.g. 0924, 1126), MM/YY, YYMM, MM-YY.
    """
    if exp_val is None or pd.isna(exp_val):
        return True, "Missing Expiry"
    s = _clean_str(exp_val)
    if not s:
        return True, "Missing Expiry"

    digits = re.sub(r"\D", "", s)
    if len(digits) < 4:
        return True, f"Invalid Expiry ({s})"

    ref = ref_date or datetime.now()
    cur_year = ref.year
    cur_month = ref.month

    if len(digits) == 4:
        m1, y1 = int(digits[:2]), 2000 + int(digits[2:])
        if 1 <= m1 <= 12:
            exp_year = y1
            exp_month = m1
        else:
            y2, m2 = 2000 + int(digits[:2]), int(digits[2:])
            if 1 <= m2 <= 12:
                exp_year = y2
                exp_month = m2
            else:
                return True, f"Invalid Expiry ({s})"

        if exp_year < cur_year or (exp_year == cur_year and exp_month < cur_month):
            return True, f"Expired ({s})"
        return False, f"Valid ({s})"

    if len(digits) == 6:
        if int(digits[2:]) >= 2000:
            exp_month = int(digits[:2])
            exp_year = int(digits[2:])
        else:
            exp_year = int(digits[:4])
            exp_month = int(digits[4:])
        if exp_year < cur_year or (exp_year == cur_year and exp_month < cur_month):
            return True, f"Expired ({s})"
        return False, f"Valid ({s})"

    return False, f"Unknown ({s})"


def parse_currency_num(val: Any) -> float:
    """Parse numeric currency value safely handling commas, brackets, negatives, and currencies."""
    if val is None or pd.isna(val):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val) if not math.isnan(val) else 0.0
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "-", ""):
        return 0.0
    is_neg = False
    if s.startswith("(") and s.endswith(")"):
        is_neg = True
        s = s[1:-1]
    elif "-" in s:
        is_neg = True
    cleaned = re.sub(r"[^\d\.]", "", s)
    if not cleaned:
        return 0.0
    try:
        n = float(cleaned)
        return -n if is_neg else n
    except Exception:
        return 0.0


def compute_unbill_kpi_metrics(df: pd.DataFrame) -> Dict[str, Any]:
    """Calculate 4 critical KPI sums from daily unbill dataframe."""
    if df is None or df.empty:
        return {
            "total_msisdn": 0,
            "total_current_balance": 0.0,
            "total_unbilled_amount": 0.0,
            "total_credit_exposure": 0.0,
        }
    cols = list(df.columns)
    cur_bal_col = _find_col_by_aliases(cols, [
        "acct_cur_balance", "acctcurbalance", "current_balance", "currentbalance",
        "cur_balance", "balance", "cur balance", "current bal", "acct_cur_bal"
    ])
    unbilled_col = _find_col_by_aliases(cols, [
        "unbilled_amount", "unbilledamount", "unbilled", "unbill_amount",
        "unbill amount", "unbilled_amt", "unbill_amt"
    ])
    exposure_col = _find_col_by_aliases(cols, [
        "credit_exposure", "creditexposure", "exposure", "total_credit_exposure",
        "total_exposure", "credit_exp", "total exposure"
    ])

    total_msisdn = len(df)
    total_cur_balance = float(df[cur_bal_col].apply(parse_currency_num).sum()) if cur_bal_col else 0.0
    total_unbilled = float(df[unbilled_col].apply(parse_currency_num).sum()) if unbilled_col else 0.0
    total_exposure = float(df[exposure_col].apply(parse_currency_num).sum()) if exposure_col else 0.0

    return {
        "total_msisdn": total_msisdn,
        "total_current_balance": round(total_cur_balance, 2),
        "total_unbilled_amount": round(total_unbilled, 2),
        "total_credit_exposure": round(total_exposure, 2),
    }
