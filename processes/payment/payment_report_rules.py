"""Keyword filters for Outlook Payment Report emails."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from core.config import DATA_DIR
from core.storage import atomic_write_json

RULES_FILE = DATA_DIR / "payment_report_rules.json"
MAX_KEYWORDS = 100
MAX_KEYWORD_LENGTH = 160
DEFAULT_PAYMENT_REPORT_RULES = {"include_keywords": [], "exclude_keywords": []}


def _clean_terms(value: Any, field_name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list of phrases.")
    if len(value) > MAX_KEYWORDS:
        raise ValueError(f"Use no more than {MAX_KEYWORDS} phrases per rule list.")
    terms = []
    seen = set()
    for item in value:
        phrase = " ".join(str(item).split()).strip()
        if not phrase:
            continue
        if len(phrase) > MAX_KEYWORD_LENGTH:
            raise ValueError(f"Each phrase must be {MAX_KEYWORD_LENGTH} characters or fewer.")
        normalized = phrase.casefold()
        if normalized not in seen:
            terms.append(phrase)
            seen.add(normalized)
    return terms


def normalize_payment_report_rules(rules: Any) -> dict[str, list[str]]:
    if not isinstance(rules, dict):
        raise ValueError("Payment Report rules must be an object.")
    return {
        "include_keywords": _clean_terms(rules.get("include_keywords"), "Include phrases"),
        "exclude_keywords": _clean_terms(rules.get("exclude_keywords"), "Exclude phrases"),
    }


def load_payment_report_rules() -> dict[str, list[str]]:
    if not RULES_FILE.exists():
        return {key: list(value) for key, value in DEFAULT_PAYMENT_REPORT_RULES.items()}
    try:
        with RULES_FILE.open("r", encoding="utf-8") as handle:
            return normalize_payment_report_rules(json.load(handle))
    except (OSError, json.JSONDecodeError, ValueError):
        return {key: list(value) for key, value in DEFAULT_PAYMENT_REPORT_RULES.items()}


def save_payment_report_rules(rules: Any) -> dict[str, list[str]]:
    cleaned = normalize_payment_report_rules(rules)
    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(RULES_FILE, cleaned, indent=2, ensure_ascii=False)
    return cleaned


def reset_payment_report_rules() -> dict[str, list[str]]:
    return save_payment_report_rules(DEFAULT_PAYMENT_REPORT_RULES)


def current_message_text(email_message) -> str:
    """Return only the new message content, excluding quoted reply/forward chains."""
    body = str(getattr(email_message, "body", "") or "")
    if not body.strip():
        markup = str(getattr(email_message, "html_body", "") or "")
        markup = re.sub(r"(?is)<(blockquote|div)[^>]*(?:gmail_quote|divrplyfwdmsg)[^>]*>.*", " ", markup)
        body = html.unescape(re.sub(r"<[^>]*>", " ", markup))

    separators = (
        r"(?im)^\s*-{2,}\s*original message\s*-{2,}",
        r"(?im)^\s*-{2,}\s*forwarded message\s*-{2,}",
        r"(?im)^\s*From:\s*[^\n]+\n\s*Sent:\s*[^\n]+",
        r"(?im)^\s*On .{1,200}wrote:\s*$",
    )
    for separator in separators:
        body = re.split(separator, body, maxsplit=1)[0]
    return body.strip()


def _normalized_compact(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def matches_payment_report_email(email_message, rules: dict[str, list[str]]) -> bool:
    """Require a Bank File subject and matching current-message content."""
    subject = str(getattr(email_message, "subject", "") or "").strip()
    match = re.fullmatch(r"Bank File_(.+)", subject, flags=re.IGNORECASE)
    if not match:
        return False

    body = current_message_text(email_message)
    if not body:
        return False
    # The subject's identifying name/ref must occur in this message, not only in a quoted chain.
    identifier = _normalized_compact(match.group(1))
    if not identifier or identifier not in _normalized_compact(body):
        return False

    normalized_text = " ".join(f"{subject} {body}".split()).casefold()
    include = [" ".join(str(term).split()).casefold() for term in rules.get("include_keywords", []) if str(term).strip()]
    exclude = [" ".join(str(term).split()).casefold() for term in rules.get("exclude_keywords", []) if str(term).strip()]
    if include and not any(term in normalized_text for term in include):
        return False
    return not any(term in normalized_text for term in exclude)
