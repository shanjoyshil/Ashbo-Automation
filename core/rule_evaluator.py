"""
Pure MSISDN Filtering & Template Matching Evaluators for the Dynamic Rule Engine.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, List, Optional, Set, Union

import pandas as pd

logger = logging.getLogger(__name__)


def normalize_msisdn_variants(raw_val: Any) -> Set[str]:
    """Return a set containing all standard variations of a phone number/MSISDN for foolproof matching."""
    if raw_val is None:
        return set()
    s = str(raw_val).strip()
    if s.endswith(".0"):
        s = s[:-2].strip()
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return {s} if s else set()

    variants = {digits, s}
    if digits.startswith("880") and len(digits) >= 13:
        variants.add(digits[2:])  # 01...
        variants.add(digits[3:])  # 1...
    elif digits.startswith("01") and len(digits) >= 11:
        variants.add("88" + digits)  # 8801...
        variants.add(digits[1:])  # 1...
    elif digits.startswith("1") and len(digits) >= 10:
        variants.add("880" + digits)  # 8801...
        variants.add("0" + digits)  # 01...
    return variants


def extract_filter_msisdns(
    file_obj: Any = None,
    file_path: Optional[Union[str, Path]] = None,
    text_content: Optional[str] = None,
) -> Set[str]:
    """Extract and normalize all MSISDNs from an uploaded file (xlsx/csv/txt) or text input."""
    msisdn_set: Set[str] = set()

    if text_content and str(text_content).strip():
        tokens = re.split(r"[\r\n,;\t\s]+", str(text_content).strip())
        for token in tokens:
            t = token.strip()
            if t:
                msisdn_set.update(normalize_msisdn_variants(t))

    if file_obj or file_path:
        target = file_obj if file_obj is not None else file_path
        filename = getattr(file_obj, "filename", "") or str(file_path or "")
        ext = Path(filename).suffix.lower()

        try:
            if ext in (".xlsx", ".xls", ".xlsm"):
                df = pd.read_excel(target, dtype=str)
                col_found = None
                for col in df.columns:
                    col_clean = str(col).strip().upper()
                    if any(k in col_clean for k in ["MSISDN", "MOBILE", "PHONE", "NUMBER", "SUBSCRIBER"]):
                        col_found = col
                        break
                if col_found is None and len(df.columns) > 0:
                    col_found = df.columns[0]
                if col_found is not None:
                    for val in df[col_found].dropna():
                        msisdn_set.update(normalize_msisdn_variants(val))
            elif ext in (".csv", ".tsv", ".txt"):
                try:
                    df = pd.read_csv(target, dtype=str, sep=None, engine="python")
                    col_found = None
                    for col in df.columns:
                        col_clean = str(col).strip().upper()
                        if any(k in col_clean for k in ["MSISDN", "MOBILE", "PHONE", "NUMBER", "SUBSCRIBER"]):
                            col_found = col
                            break
                    if col_found is None and len(df.columns) == 1:
                        col_found = df.columns[0]
                    if col_found is not None:
                        for val in df[col_found].dropna():
                            msisdn_set.update(normalize_msisdn_variants(val))
                    else:
                        if hasattr(target, "seek"):
                            target.seek(0)
                            content = target.read()
                            if isinstance(content, bytes):
                                content = content.decode("utf-8", errors="replace")
                        else:
                            with open(target, "r", encoding="utf-8", errors="replace") as f:
                                content = f.read()
                        tokens = re.split(r"[\r\n,;\t\s]+", content)
                        for token in tokens:
                            if token.strip():
                                msisdn_set.update(normalize_msisdn_variants(token.strip()))
                except Exception:
                    if hasattr(target, "seek"):
                        target.seek(0)
                        content = target.read()
                        if isinstance(content, bytes):
                            content = content.decode("utf-8", errors="replace")
                    else:
                        with open(target, "r", encoding="utf-8", errors="replace") as f:
                            content = f.read()
                    tokens = re.split(r"[\r\n,;\t\s]+", content)
                    for token in tokens:
                        if token.strip():
                            msisdn_set.update(normalize_msisdn_variants(token.strip()))
        except Exception as e:
            logger.warning(f"Error extracting MSISDNs from file {filename}: {e}")

    return msisdn_set


def _canonical_msisdn_key(value: Any) -> str:
    """Canonicalize a phone number to the local 11-digit 01XXXXXXXXX form when possible."""
    if value is None:
        return ""
    s = str(value).strip()
    if s.endswith(".0"):
        s = s[:-2].strip()
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return ""
    if len(digits) == 13 and digits.startswith("880"):
        return digits[2:]
    if len(digits) == 15 and digits.startswith("00880"):
        return digits[4:]
    if len(digits) == 10 and digits.startswith("1"):
        return "0" + digits
    return digits


def filter_dataframe_by_msisdns(df: pd.DataFrame, msisdns_set: Set[str]) -> pd.DataFrame:
    """Filter dataframe rows to only those whose MSISDN matches the filter set.

    Both the dataframe values and the filter values are normalized so
    880XXXXXXXXXX, 01XXXXXXXXX and 1XXXXXXXXX forms match each other.
    Raises ValueError when the dataset has no identifiable MSISDN column,
    and never falls back to returning the full dataset.
    """
    if df.empty:
        return df

    target_col = None
    for c in df.columns:
        c_upper = str(c).strip().upper()
        if c_upper == "MSISDN":
            target_col = c
            break
        if any(k in c_upper for k in ["MSISDN", "MOBILE_NO", "MOBILE", "PHONE_NO", "PHONE", "SUBSCRIBER_NO"]):
            target_col = c
            break

    if target_col is None:
        raise ValueError(
            "MSISDN column was not found in the generated dataset, so the requested "
            "MSISDN filter cannot be applied. No file was exported. Rename the phone "
            "column to MSISDN (or add it to the rule's output columns) and try again."
        )

    target_keys = {_canonical_msisdn_key(v) for v in (msisdns_set or set())}
    target_keys.discard("")
    if not target_keys:
        # A filter was requested but contained no usable phone numbers: match nothing.
        return df.iloc[0:0].copy()

    col_keys = df[target_col].map(_canonical_msisdn_key)
    mask = col_keys.isin(target_keys)
    return df[mask]


def match_template_and_report(
    template_df: pd.DataFrame,
    report_df: pd.DataFrame,
    template_key: Optional[str] = None,
    report_key: Optional[str] = None,
    mode: str = "filter_only",
    merge_columns: Optional[List[str]] = None,
) -> pd.DataFrame:
    """
    Match and merge a user-uploaded Excel template with a generated report dataset.
    Modes:
      - 'filter_only': Filter report_df to rows matching keys in template_df.
      - 'vlookup_merge': Left-join report_df columns into template_df (Excel VLOOKUP style).
      - 'matched_only': Inner-join template_df with report_df.
    """
    if template_df.empty or report_df.empty:
        return report_df if mode == "filter_only" else template_df

    if not template_key or template_key not in template_df.columns:
        for c in template_df.columns:
            if any(k in str(c).upper() for k in ["MSISDN", "MOBILE", "PHONE", "ACCOUNT", "NUMBER"]):
                template_key = c
                break
        if not template_key and len(template_df.columns) > 0:
            template_key = template_df.columns[0]

    if not report_key or report_key not in report_df.columns:
        if template_key and template_key in report_df.columns:
            report_key = template_key
        else:
            for c in report_df.columns:
                if any(k in str(c).upper() for k in ["MSISDN", "MOBILE", "PHONE", "ACCOUNT", "NUMBER"]):
                    report_key = c
                    break
            if not report_key and len(report_df.columns) > 0:
                report_key = report_df.columns[0]

    if not template_key or not report_key:
        return report_df

    def _clean_key(series: pd.Series) -> pd.Series:
        return (
            series.astype(str)
            .str.strip()
            .str.replace(r"\.0$", "", regex=True)
            .str.replace(r"^880", "0", regex=True)
        )

    t_norm = _clean_key(template_df[template_key])
    r_norm = _clean_key(report_df[report_key])

    if mode == "filter_only":
        valid_keys = set(t_norm.dropna().unique())
        mask = r_norm.isin(valid_keys)
        return report_df[mask].copy()

    temp_copy = template_df.copy()
    rep_copy = report_df.copy()
    temp_copy["_join_key_"] = t_norm
    rep_copy["_join_key_"] = r_norm

    if merge_columns:
        cols_to_keep = [c for c in merge_columns if c in rep_copy.columns and c != "_join_key_"]
        if cols_to_keep:
            rep_copy = rep_copy[["_join_key_"] + cols_to_keep]

    rep_copy_dedup = rep_copy.drop_duplicates(subset=["_join_key_"], keep="first")

    join_how = "inner" if mode == "matched_only" else "left"
    merged = pd.merge(temp_copy, rep_copy_dedup, on="_join_key_", how=join_how, suffixes=("", "_report"))
    merged = merged.drop(columns=["_join_key_"], errors="ignore")

    return merged
