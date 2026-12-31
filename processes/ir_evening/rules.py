"""
IR Evening Email Parsing Rules Management.

Provides persistent storage, default fallback rules, and thread-safe CRUD
for trigger phrases used to classify Outlook emails into:
- Prepaid Activation
- Postpaid Activation
- Card Update
- Exclusions

Saved rules are the single source of truth: once the user edits and saves
them, loading returns exactly what was saved (no hidden re-merging with
factory defaults and no silent keyword-based rejection of custom phrases).
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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
    # Optional extra trigger lists (backward-compatible: old saved rule files
    # that do not contain these keys keep loading exactly as saved).
    "card_update_extra_triggers": [
        "we have already updated",
        "update credit card",
        "one dollar updated accordingly",
        "we have received ir card update",
        "credit card update beside postpaid ir number",
        "deduct the roaming bill and update the card information",
    ],
    "easypay_triggers": [
        "checked till the below numbers",
    ],
    "exclusion_triggers": [
        "complaint management",
        "credit note waiver",
    ],
}

_LIST_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("prepaid_triggers", "Prepaid Activation trigger"),
    ("postpaid_triggers", "Postpaid Activation trigger"),
    ("card_update_trigger_bodies", "Card Update body marker"),
    ("exclusion_triggers", "Exclusion trigger"),
)

_OPTIONAL_LIST_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("card_update_extra_triggers", "Card Update extra trigger"),
    ("easypay_triggers", "City Easypay IRBILL trigger"),
)

_HEAD_FIELD = "card_update_trigger_head"


def _normalize_phrase(value: Any) -> str:
    """Trim, lowercase, and collapse internal whitespace for consistent matching."""
    return " ".join(str(value or "").split()).strip().lower()


def _coerce_list(raw: Any) -> List[Any]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return raw.splitlines()
    if isinstance(raw, (list, tuple, set)):
        return list(raw)
    return []


def _clean_phrase_list(
    raw_list: Any,
    *,
    field_label: str = "Rule",
    strict: bool = True,
) -> Tuple[List[str], List[str]]:
    """
    Normalize user-provided phrases.

    Returns (cleaned_phrases, errors). In strict mode (save), generic stop
    phrases and single-character phrases are rejected with an explicit error
    instead of being silently dropped. In non-strict mode (load), they are
    simply skipped so a hand-edited file can never break classification.
    """
    cleaned: List[str] = []
    errors: List[str] = []
    seen = set()

    for item in _coerce_list(raw_list):
        val = _normalize_phrase(item)
        if not val:
            continue
        if len(val) < 2:
            if strict:
                errors.append(f"{field_label} '{val}' is too short (minimum 2 characters).")
            continue
        if val in GENERIC_STOP_PHRASES:
            if strict:
                errors.append(
                    f"{field_label} '{val}' is a generic stop phrase and cannot be used as a trigger."
                )
            continue
        if val not in seen:
            seen.add(val)
            cleaned.append(val)

    return cleaned, errors


def _defaults_copy() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_RULES)


def load_rules() -> Dict[str, Any]:
    """Load trigger rules from disk or return default rules."""
    if not RULES_FILE.exists():
        return _defaults_copy()

    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        logger.warning(f"Error reading IR evening rules from {RULES_FILE}: {exc}. Using defaults.")
        return _defaults_copy()

    if not isinstance(data, dict):
        return _defaults_copy()

    merged = _defaults_copy()

    # Saved values fully replace defaults when the key is present, including
    # empty lists (meaning the user intentionally disabled that trigger set).
    for key, label in _LIST_FIELDS:
        if key in data:
            cleaned, _ = _clean_phrase_list(data.get(key), field_label=label, strict=False)
            merged[key] = cleaned

    # Optional fields are only returned when present in the saved file, so a
    # custom rules payload without these keys round-trips exactly.
    for key, label in _OPTIONAL_LIST_FIELDS:
        if key in data:
            cleaned, _ = _clean_phrase_list(data.get(key), field_label=label, strict=False)
            merged[key] = cleaned
        else:
            merged.pop(key, None)

    if _HEAD_FIELD in data:
        head = _normalize_phrase(data.get(_HEAD_FIELD))
        if head in GENERIC_STOP_PHRASES:
            head = ""
        merged[_HEAD_FIELD] = head

    return merged


def save_rules(rules: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist trigger rules to data/ir_evening_rules.json.

    Raises ValueError with a user-facing message when a rule is invalid.
    """
    if not isinstance(rules, dict):
        raise ValueError("Invalid rules payload: expected a JSON object.")

    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)

    # Partial updates are merged onto the currently active rules.
    base = load_rules()
    base_from_file = RULES_FILE.exists()
    errors: List[str] = []

    cleaned: Dict[str, Any] = {}

    for key, label in _LIST_FIELDS:
        if key in rules:
            raw = rules.get(key)
            if raw is not None and not isinstance(raw, (list, tuple, set, str)):
                errors.append(f"{label} must be a list of phrases.")
                raw = []
        else:
            raw = base.get(key, [])
        phrases, field_errors = _clean_phrase_list(raw, field_label=label, strict=True)
        errors.extend(field_errors)
        cleaned[key] = phrases

    # Optional lists are emitted only when explicitly supplied or already
    # present in a saved file being partially updated.
    for key, label in _OPTIONAL_LIST_FIELDS:
        if key in rules:
            raw = rules.get(key)
            if raw is not None and not isinstance(raw, (list, tuple, set, str)):
                errors.append(f"{label} must be a list of phrases.")
                raw = []
        elif base_from_file and key in base:
            raw = base.get(key)
        else:
            continue
        phrases, field_errors = _clean_phrase_list(raw, field_label=label, strict=True)
        errors.extend(field_errors)
        cleaned[key] = phrases

    if _HEAD_FIELD in rules:
        head_raw = rules.get(_HEAD_FIELD)
    else:
        head_raw = base.get(_HEAD_FIELD, DEFAULT_RULES[_HEAD_FIELD])

    head = _normalize_phrase(head_raw)
    if head and len(head) < 2:
        errors.append("Card Update head phrase is too short (minimum 2 characters).")
    elif head in GENERIC_STOP_PHRASES:
        errors.append(
            f"Card Update head phrase '{head}' is a generic stop phrase and cannot be used as a trigger."
        )
    cleaned[_HEAD_FIELD] = head

    if errors:
        raise ValueError(" ".join(errors))

    atomic_write_json(RULES_FILE, cleaned, indent=2, ensure_ascii=False)
    return cleaned


def reset_rules() -> Dict[str, Any]:
    """Reset rules to system defaults and persist."""
    return save_rules(_defaults_copy())
