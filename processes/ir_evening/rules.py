"""
IR Evening Email Parsing Rules Management.

Provides persistent storage, default fallback rules, and thread-safe CRUD
for trigger phrases used to classify Outlook emails into:
- Prepaid Activation
- Postpaid Activation
- Card Update
- Exclusions
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from core.storage import atomic_write_json

logger = logging.getLogger(__name__)

RULES_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "ir_evening_rules.json"

GENERIC_STOP_PHRASES: Set[str] = {
    "dear concern", "dear concern,", "dear all", "dear sir", "dear madam",
    "dear team", "hello", "hi", "thanks", "thank you", "regards",
    "best regards", "warm regards", "ref:", "ref", "subject:",
    "please do the needful", "as soon as possible", "asap",
    "please check", "please find", "kind regards", "sincerely",
    "account name / card h. name:", "msisdn: *********",
    "card info: 1111 1111 1111 1111", "expiry: 12—28", "bank name: ********",
}

DEFAULT_RULES: Dict[str, Any] = {
    "prepaid_triggers": [
        "please activate prepaid ir service as soon as possible.",
        "please activate prepaid ir service",
        "activate prepaid ir service",
        "activate prepaid roaming",
        "prepaid ir service",
    ],
    "postpaid_triggers": [
        "please arrange to create roaming account using respective credit card",
        "please arrange to create roaming account",
        "create roaming account using respective credit card",
        "credit policy for ir account",
        "please confirm by return mail once ir activated",
        "assign ir plan as desired by the customer",
        "arrange to create roaming account",
    ],
    "card_update_trigger_head": "card information updated accordingly",
    "card_update_trigger_bodies": [
        "ir bill deducted amount",
        "ir bill bdt",
        "ir service is ok",
        "ir service ok",
        "ir service is active",
        "as per dcrm",
        "card information updated",
        "card info updated",
    ],
    "exclusion_triggers": [
        "complaint management",
        "credit note waiver",
    ],
}


def _clean_phrase_list(raw_list: List[Any], required_word: Optional[str] = None) -> List[str]:
    """Clean and filter out generic stop-words and irrelevant phrases."""
    result: List[str] = []
    seen = set()
    for item in raw_list:
        val = str(item or "").strip().lower()
        if not val or len(val) < 5:
            continue
        if val in GENERIC_STOP_PHRASES:
            continue
        if required_word and required_word not in val:
            continue
        if val not in seen:
            seen.add(val)
            result.append(val)
    return result


def load_rules() -> Dict[str, Any]:
    """Load trigger rules from disk or return default rules."""
    if not RULES_FILE.exists():
        return dict(DEFAULT_RULES)
    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            merged = {
                "prepaid_triggers": list(DEFAULT_RULES["prepaid_triggers"]),
                "postpaid_triggers": list(DEFAULT_RULES["postpaid_triggers"]),
                "card_update_trigger_head": DEFAULT_RULES["card_update_trigger_head"],
                "card_update_trigger_bodies": list(DEFAULT_RULES["card_update_trigger_bodies"]),
                "exclusion_triggers": list(DEFAULT_RULES["exclusion_triggers"]),
            }
            if isinstance(data, dict):
                prepaid = _clean_phrase_list(data.get("prepaid_triggers", []), required_word="prepaid")
                if prepaid:
                    # Union custom with defaults
                    combined_prepaid = list(dict.fromkeys(prepaid + DEFAULT_RULES["prepaid_triggers"]))
                    merged["prepaid_triggers"] = combined_prepaid

                postpaid = _clean_phrase_list(data.get("postpaid_triggers", []))
                postpaid = [p for p in postpaid if any(k in p for k in ("roaming", "postpaid", "credit", "card", "plan", "limit", "account"))]
                if postpaid:
                    combined_postpaid = list(dict.fromkeys(postpaid + DEFAULT_RULES["postpaid_triggers"]))
                    merged["postpaid_triggers"] = combined_postpaid

                head = str(data.get("card_update_trigger_head") or "").strip().lower()
                if head and head not in GENERIC_STOP_PHRASES:
                    merged["card_update_trigger_head"] = head

                bodies = _clean_phrase_list(data.get("card_update_trigger_bodies", []))
                if bodies:
                    combined_bodies = list(dict.fromkeys(bodies + DEFAULT_RULES["card_update_trigger_bodies"]))
                    merged["card_update_trigger_bodies"] = combined_bodies

                if isinstance(data.get("exclusion_triggers"), list):
                    merged["exclusion_triggers"] = [str(x).strip().lower() for x in data["exclusion_triggers"] if str(x).strip()]

            return merged
    except Exception as exc:
        logger.warning(f"Error reading IR evening rules from {RULES_FILE}: {exc}. Using defaults.")
        return dict(DEFAULT_RULES)


def save_rules(rules: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist trigger rules to data/ir_evening_rules.json."""
    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)

    prepaid = _clean_phrase_list(rules.get("prepaid_triggers", []), required_word="prepaid")
    if not prepaid:
        prepaid = list(DEFAULT_RULES["prepaid_triggers"])

    postpaid = _clean_phrase_list(rules.get("postpaid_triggers", []))
    postpaid = [p for p in postpaid if any(k in p for k in ("roaming", "postpaid", "credit", "card", "plan", "limit", "account"))]
    if not postpaid:
        postpaid = list(DEFAULT_RULES["postpaid_triggers"])

    head = str(rules.get("card_update_trigger_head") or DEFAULT_RULES["card_update_trigger_head"]).strip().lower()
    if not head or head in GENERIC_STOP_PHRASES:
        head = DEFAULT_RULES["card_update_trigger_head"]

    bodies = _clean_phrase_list(rules.get("card_update_trigger_bodies", []))
    if not bodies:
        bodies = list(DEFAULT_RULES["card_update_trigger_bodies"])

    exclusions = [
        str(x).strip().lower() for x in rules.get("exclusion_triggers", []) if str(x).strip() and str(x).strip().lower() not in GENERIC_STOP_PHRASES
    ]

    cleaned: Dict[str, Any] = {
        "prepaid_triggers": prepaid,
        "postpaid_triggers": postpaid,
        "card_update_trigger_head": head,
        "card_update_trigger_bodies": bodies,
        "exclusion_triggers": exclusions,
    }

    atomic_write_json(RULES_FILE, cleaned, indent=2, ensure_ascii=False)
    return cleaned


def reset_rules() -> Dict[str, Any]:
    """Reset rules to system defaults and persist."""
    return save_rules(DEFAULT_RULES)
