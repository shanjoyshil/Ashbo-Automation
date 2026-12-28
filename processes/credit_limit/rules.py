"""
Credit Limit Email Filter Rules Management.

Provides persistent storage, default fallback rules, and validation
for accept (inclusion) and ignore (exclusion) trigger keywords.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.storage import atomic_write_json

logger = logging.getLogger(__name__)

RULES_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "credit_limit_rules.json"

DEFAULT_CREDIT_LIMIT_RULES: Dict[str, Any] = {
    "accept_keywords": [
        "credit limit",
        "credit_limit",
        "credit limits",
        "zero credit",
        "zero limit",
        "initial credit",
        "initial limit",
        "limit set zero",
        "limit zero",
        "remove credit",
        "adjust credit",
        "reduce credit",
        "recredit",
        "cl zero",
        "cl-0",
        "cl 0",
        "new credit limit",
        "credit limit amount",
        "credit limit increase",
        "credit limit enhancement",
        "cl enhancement",
        "cl increase",
        "cl request",
        "temporary limit",
        "temp limit",
        "200 tk",
        "200tk",
        "200 taka",
        "200 bdt",
    ],
    "ignore_keywords": [
        "credit note waiver",
        "workflow credit note",
        "complaint management team",
        "credit_limit_enhancement_report",
        "unbilled usage",
        "cards declined",
        "cards have been declined",
        "cards has been declined",
        "ir bill deducted amount",
        "card information updated accordingly",
        "payment reminder",
        "dunning notice",
        "internal reminder",
        "please activate prepaid ir service",
        "activate prepaid ir service",
        "please arrange to create roaming account",
        "create roaming account using respective credit card",
        "auto debit mandate",
        "roaming welcome",
    ],
}


def load_credit_limit_rules() -> Dict[str, Any]:
    """Load trigger rules from disk or return default rules."""
    if not RULES_FILE.exists():
        return {
            "accept_keywords": list(DEFAULT_CREDIT_LIMIT_RULES["accept_keywords"]),
            "ignore_keywords": list(DEFAULT_CREDIT_LIMIT_RULES["ignore_keywords"]),
        }
    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            merged = {
                "accept_keywords": list(DEFAULT_CREDIT_LIMIT_RULES["accept_keywords"]),
                "ignore_keywords": list(DEFAULT_CREDIT_LIMIT_RULES["ignore_keywords"]),
            }
            if isinstance(data, dict):
                if isinstance(data.get("accept_keywords"), list) and data["accept_keywords"]:
                    merged["accept_keywords"] = [str(x).strip().lower() for x in data["accept_keywords"] if str(x).strip()]
                if isinstance(data.get("ignore_keywords"), list):
                    merged["ignore_keywords"] = [str(x).strip().lower() for x in data["ignore_keywords"] if str(x).strip()]
            return merged
    except Exception as exc:
        logger.warning(f"Error reading credit limit rules from {RULES_FILE}: {exc}. Using defaults.")
        return {
            "accept_keywords": list(DEFAULT_CREDIT_LIMIT_RULES["accept_keywords"]),
            "ignore_keywords": list(DEFAULT_CREDIT_LIMIT_RULES["ignore_keywords"]),
        }


def save_credit_limit_rules(rules: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist credit limit rules to data/credit_limit_rules.json."""
    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)

    accept = [
        str(x).strip().lower() for x in rules.get("accept_keywords", []) if str(x).strip()
    ]
    if not accept:
        accept = list(DEFAULT_CREDIT_LIMIT_RULES["accept_keywords"])

    ignore = [
        str(x).strip().lower() for x in rules.get("ignore_keywords", []) if str(x).strip()
    ]

    cleaned: Dict[str, Any] = {
        "accept_keywords": accept,
        "ignore_keywords": ignore,
    }

    atomic_write_json(RULES_FILE, cleaned, indent=2, ensure_ascii=False)
    return cleaned


def reset_credit_limit_rules() -> Dict[str, Any]:
    """Reset rules to system defaults and persist."""
    return save_credit_limit_rules(DEFAULT_CREDIT_LIMIT_RULES)


def is_credit_limit_email(
    text: str,
    subject: str = "",
    rules: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    Determine whether an email is a genuine Credit Limit request based on
    active accept and ignore trigger rules.
    """
    active_rules = rules if rules is not None else load_credit_limit_rules()

    combined = f"{subject or ''} {text or ''}".lower()
    if not combined.strip():
        return False

    # Normalize common typos
    for old, new in (
        ("creadit", "credit"),
        ("requst", "request"),
        ("adjsut", "adjust"),
        ("recude", "reduce"),
    ):
        combined = combined.replace(old, new)

    # 1. Ignore / Exclude checks (if any ignore keyword matches, immediately drop)
    ignore_keywords = active_rules.get("ignore_keywords") or []
    for kw in ignore_keywords:
        if kw and kw in combined:
            return False

    # 2. Hard exclusions
    if "credit note waiver" in combined or "workflow credit note" in combined:
        return False
    if "complaint management team" in combined and ("waiver" in combined or "credit note" in combined):
        return False
    if "credit_limit_enhancement_report" in combined:
        return False
    if "roaming" in combined and "unbilled usage" in combined and (
        "cards declined" in combined or "cards have been declined" in combined or "cards has been declined" in combined
    ):
        return False
    if "activate prepaid ir service" in combined or "create roaming account using respective credit card" in combined:
        return False

    # 3. Accept keywords check
    accept_keywords = active_rules.get("accept_keywords") or DEFAULT_CREDIT_LIMIT_RULES["accept_keywords"]
    if any(kw in combined for kw in accept_keywords if kw):
        return True

    # 4. Special 200 TK pattern
    if re.search(r"(?<!\$)\b200\s*(?:tk|taka|bdt)\b|\b(?:tk|taka|bdt)\.?\s*200\b", combined):
        if any(w in combined for w in ("limit", "credit", "add", "adjust", "roaming")):
            return True

    return False
