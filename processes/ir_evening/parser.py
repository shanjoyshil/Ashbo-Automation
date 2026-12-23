"""Pure parser for IR Report (Evening) Outlook emails and reply chains."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from core.models import Email
from core.utils import normalize_line_endings, strip_html_tags
from processes.ir_evening.rules import DEFAULT_RULES, load_rules

# Chain boundary patterns splitting the top reply from quoted older messages
_CHAIN_SEPARATOR_RE = re.compile(
    r"(?im)"
    r"(?:^\s*-{3,}\s*Original Message\s*-{3,}\s*$)"
    r"|(?:^\s*_{10,}\s*$)"
    r"|(?:^\s*From:\s*.+\r?\n\s*(?:Sent|Date):\s*.+)"
    r"|(?:^\s*On\s+.+?\bwrote:\s*$)"
)

_SIGNATURE_START_RE = re.compile(
    r"(?im)^\s*(?:(?:best|warm)\s+|thanks\s*(?:&|and)\s*)?regards\s*[:,.]?\s*(.*)$"
)
_SIGNATURE_STOP_RE = re.compile(
    r"(?i)^(?:"
    r"from\s*:|sent\s*:|to\s*:|subject\s*:|date\s*:|cc\s*:|"
    r"msisdn\s*:|card\s*(?:info|no|number)\s*:|expiry(?:\s*date)?\s*:|bank(?:\s*name)?\s*:|"
    r"account\s*name|dear\s+concern|please\s+(?:activate|arrange|do\s+the\s+needful)|"
    r"ref\s*:|-{3,}|_{10,}"
    r")"
)
_CONTACT_NOISE_LINE_RE = re.compile(
    r"(?im)^\s*(?:mobile(?:\s*no)?|pull\s*phone(?:\s*no)?|cell|phone|tel|telephone|hotline|fax|ext|group\s*e-?mail|e-?mail|web)\s*[:.]?.*$"
)
_NON_NAME_SIG_RE = re.compile(
    r"(?i)(?:robi|axiata|ashbo|communication\s+world|customer\s+experience|market\s+operation|international\s+roaming|"
    r"robi\s+credit|mobile|pull\s*phone|cell|phone|tel|hotline|fax|email|@|\+?\d{5,}|plc|ltd|limited|executive|"
    r"manager|officer|specialist|analyst|associate|intern|engineer|http|www\.|disclaimer)"
)

_MSISDN_LABEL_RE = re.compile(
    r"(?im)(?:^|\b)(?:msisdn|service\s*(?:no\.?|number)|mobile\s*(?:no|number)|robi\s*(?:no|number)|customer\s*(?:no|number))\s*(?:[:=-]\s*([^\r\n]+)|\r?\n(?:\s*\r?\n)*([^\r\n]+))"
)
_BD_PHONE_CANDIDATE_RE = re.compile(
    r"(?<!\d)(?:\+?88\s*[-\s]*)?0?1[3-9](?:[\s-]?\d){8}(?!\d)"
)
_BD_STRICT_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?880|0)1[3-9]\d{8}(?!\d)"
)

_CARD_LABEL_RE = re.compile(
    r"(?im)^\s*card\s*(?:info|no\.?|number)\s*(?:[:=-]\s*([^\r\n]+)|\r?\n(?:\s*\r?\n)*([^\r\n]+))"
)
_CARD_INLINE_RE = re.compile(
    r"(?i)\bcard\s*(?:info|no\.?|number)\s*[:=-]\s*([0-9Xx*\s-]{12,25})"
)
_CARD_FALLBACK_RE = re.compile(
    r"(?<!\d)(?:\d{4}[\s-]?){3}\d{3,4}(?!\d)"
)

_EXPIRY_LABEL_RE = re.compile(
    r"(?im)^\s*(?:card\s*)?expir(?:y|ation)(?:\s*date)?\s*(?:[:=-]\s*([^\r\n]+)|\r?\n(?:\s*\r?\n)*([^\r\n]+))"
)
_BANK_LABEL_RE = re.compile(
    r"(?im)^\s*(?:card\s*issuing\s*|issuing\s*)?bank(?:\s*name)?\s*(?:[:=-]\s*([^\r\n]+)|\r?\n(?:\s*\r?\n)*([^\r\n]+))"
)

# Classification patterns
_PREPAID_TRIGGERS = (
    "please activate prepaid ir service",
    "activate prepaid ir service",
)
_CARD_UPDATE_TRIGGER_HEAD = "card information updated accordingly"
_CARD_UPDATE_TRIGGER_BODIES = (
    "ir bill deducted amount",
    "ir bill bdt",
    "ir service is ok",
    "ir service ok",
    "ir service is active",
    "provided ir temporary limit",
    "has been deducted & updated accordingly",
    "updated accordingly for below",
    "as per dcrm",
)
_POSTPAID_TRIGGERS = (
    "please arrange to create roaming account",
    "create roaming account using respective credit card",
    "credit policy for ir account",
    "please confirm by return mail once ir activated",
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def _extract_email_text(email: Email) -> str:
    body = (email.body or "").strip()
    if not body and email.html_body:
        body = strip_html_tags(email.html_body)
    return normalize_line_endings(body)


def split_chain_messages(text: str) -> Tuple[str, str]:
    """Return (top_message_text, full_chain_text)."""
    clean = normalize_line_endings(text or "")
    match = _CHAIN_SEPARATOR_RE.search(clean)
    if match:
        top = clean[: match.start()].strip()
        return (top or clean), clean
    return clean, clean


def _strip_signatures_preserve_chain(text: str) -> str:
    """
    Remove sender signature blocks (including Mobile: +8801805997333) while
    preserving quoted messages and labeled customer fields inside email chains.
    """
    lines = normalize_line_endings(text or "").split("\n")
    kept: List[str] = []
    in_sig = False
    sig_lines = 0

    for line in lines:
        stripped = line.strip()
        if not in_sig:
            if _SIGNATURE_START_RE.match(stripped):
                in_sig = True
                sig_lines = 0
                continue
            if _CONTACT_NOISE_LINE_RE.match(stripped):
                continue
            kept.append(line)
            continue

        sig_lines += 1
        if _SIGNATURE_STOP_RE.match(stripped) or sig_lines > 8:
            in_sig = False
            if not _CONTACT_NOISE_LINE_RE.match(stripped):
                kept.append(line)

    return "\n".join(kept)


def extract_regards_name(text: str) -> str:
    """Extract the sender name immediately following 'Regards,' in mail text."""
    lines = normalize_line_endings(text or "").split("\n")
    for idx, line in enumerate(lines):
        match = _SIGNATURE_START_RE.match(line)
        if not match:
            continue

        inline = (match.group(1) or "").strip(" ,.-:")
        if inline and not _NON_NAME_SIG_RE.search(inline):
            return inline

        checked = 0
        for look_idx in range(idx + 1, min(len(lines), idx + 8)):
            candidate = lines[look_idx].strip()
            if not candidate:
                continue
            if _SIGNATURE_STOP_RE.match(candidate):
                break
            checked += 1
            if _NON_NAME_SIG_RE.search(candidate):
                if checked >= 5:
                    break
                continue
            cleaned = candidate.strip(" ,.;:-")
            if 2 <= len(cleaned) <= 60 and any(ch.isalpha() for ch in cleaned):
                return cleaned
            if checked >= 4:
                break
    return ""


def _normalize_single_msisdn(raw: str) -> Optional[str]:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10 and digits.startswith("1") and digits[1] in "3456789":
        return "880" + digits
    if len(digits) == 11 and digits.startswith("01") and digits[2] in "3456789":
        return "88" + digits
    if len(digits) == 12 and digits.startswith("801") and digits[3] in "3456789":
        return "8" + digits
    if len(digits) == 13 and digits.startswith("8801") and digits[4] in "3456789":
        return digits
    return None


def extract_chain_msisdns(chain_text: str, subject: str = "") -> List[int]:
    """
    Extract normalized 13-digit Bangladesh MSISDNs (as int 8801XXXXXXXXX),
    ignoring signature footer phone numbers such as 'Mobile: +8801805997333'.
    """
    sanitized = _strip_signatures_preserve_chain(chain_text)
    found: List[int] = []
    seen = set()

    def _add_candidate(raw_val: str) -> None:
        norm = _normalize_single_msisdn(raw_val)
        if norm:
            num = int(norm)
            if num not in seen:
                seen.add(num)
                found.append(num)

    # 1. Explicit MSISDN / Service Number / Ref labels across sanitized chain
    for match in _MSISDN_LABEL_RE.finditer(sanitized):
        segment = (match.group(1) or match.group(2) or "").strip()
        if not segment:
            continue
        for cand in _BD_PHONE_CANDIDATE_RE.finditer(segment):
            _add_candidate(cand.group(0))
        if not _BD_PHONE_CANDIDATE_RE.search(segment):
            _add_candidate(segment)

    if found:
        return found

    # 2. Subject fallback
    for cand in _BD_STRICT_PHONE_RE.finditer(subject or ""):
        _add_candidate(cand.group(0))
    if found:
        return found

    # 3. General sanitized body fallback
    for cand in _BD_STRICT_PHONE_RE.finditer(sanitized):
        _add_candidate(cand.group(0))

    return found


def format_expiry_mm_yy(raw: str) -> str:
    """Normalize card expiry formats like '12—28', '12/2028', '30/06/2031', '12-28' to 'MM--YY'."""
    val = (raw or "").strip()
    if not val:
        return ""

    # Handle DD/MM/YYYY or DD-MM-YYYY (e.g. 30/06/2031 -> 06--31)
    m_dmy = re.search(r"\b(?:0?[1-9]|[12]\d|3[01])\s*[\-/\. ]\s*(0?[1-9]|1[0-2])\s*[\-/\. ]\s*(\d{2,4})\b", val)
    if m_dmy:
        mm = int(m_dmy.group(1))
        yy = m_dmy.group(2)[-2:]
        return f"{mm:02d}--{yy}"

    # Handle em-dash, en-dash, hyphen, slash, or dot between MM and YY/YYYY
    m = re.search(r"\b(0?[1-9]|1[0-2])\s*[\u2014\u2013\-/\.]+\s*(\d{2,4})\b", val)
    if m:
        mm = int(m.group(1))
        yy = m.group(2)[-2:]
        return f"{mm:02d}--{yy}"

    digits = re.sub(r"\D", "", val)
    if len(digits) == 4:
        mm = int(digits[:2])
        if 1 <= mm <= 12:
            return f"{mm:02d}--{digits[2:]}"
    if len(digits) == 6:
        mm = int(digits[:2])
        if 1 <= mm <= 12:
            return f"{mm:02d}--{digits[4:]}"

    return val


def extract_card_number(chain_text: str) -> str:
    """Extract card number cleanly from labeled Card Info/Card no or 15/16-digit groups."""
    for pattern in (_CARD_LABEL_RE, _CARD_INLINE_RE):
        for match in pattern.finditer(chain_text):
            raw = (match.group(1) or (match.group(2) if match.lastindex and match.lastindex >= 2 else "") or "").strip()
            if not raw:
                continue
            # Stop if another field label leaked onto the same line
            raw = re.split(r"(?i)\b(?:expiry|bank|msisdn|service\s*number|account)\b", raw)[0].strip()
            compact = re.sub(r"[\s-]+", "", raw)
            if len(compact) >= 12 and re.search(r"\d", compact):
                return compact

    m = _CARD_FALLBACK_RE.search(chain_text)
    if m:
        return re.sub(r"[\s-]+", "", m.group(0))
    return ""


def extract_bank_name(chain_text: str) -> str:
    """Extract issuing bank name from labeled Bank Name fields."""
    for match in _BANK_LABEL_RE.finditer(chain_text):
        raw = (match.group(1) or match.group(2) or "").strip()
        if not raw:
            continue
        raw = re.split(
            r"(?i)\b(?:account\s*name|card\s*(?:h\.?\s*name|type)|msisdn|service\s*number|expiry|card\s*info|deductible|due\s*bill)\b",
            raw,
        )[0].strip(" :-\t")
        if raw:
            return raw
    return ""


def extract_expiry_date(chain_text: str) -> str:
    """Extract and normalize card expiry date to MM--YY."""
    for match in _EXPIRY_LABEL_RE.finditer(chain_text):
        candidate = (match.group(1) or match.group(2) or "").strip()
        if not candidate:
            continue
        formatted = format_expiry_mm_yy(candidate)
        if formatted:
            return formatted
    return ""


def _detect_category(text: str, rules: Optional[Dict[str, Any]] = None) -> Optional[str]:
    norm = _norm_ws(text)
    if not norm:
        return None

    active_rules = rules if rules is not None else load_rules()

    # 0. Check user-defined exclusion triggers first
    exclusions = active_rules.get("exclusion_triggers") or []
    if any(marker in norm for marker in exclusions if marker):
        return None

    # 1. Card Update first so replies quoting Postpaid Activation are classified as Card Update
    card_head = str(active_rules.get("card_update_trigger_head") or _CARD_UPDATE_TRIGGER_HEAD).strip().lower()
    card_bodies = active_rules.get("card_update_trigger_bodies") or _CARD_UPDATE_TRIGGER_BODIES
    if card_head in norm and any(marker in norm for marker in card_bodies if marker):
        return "card_update"

    # 2. Prepaid Activation (Must have prepaid intent and match a prepaid trigger)
    prepaid_triggers = active_rules.get("prepaid_triggers") or _PREPAID_TRIGGERS
    has_prepaid_intent = "prepaid" in norm or "pre-paid" in norm
    if has_prepaid_intent and any(marker in norm for marker in prepaid_triggers if marker):
        return "prepaid"

    # 3. Postpaid Activation (Must have postpaid roaming intent and match a postpaid trigger)
    postpaid_triggers = active_rules.get("postpaid_triggers") or _POSTPAID_TRIGGERS
    has_postpaid_intent = any(k in norm for k in ("roaming", "postpaid", "credit card", "credit policy", "auto debit", "idd service"))
    if has_postpaid_intent and any(marker in norm for marker in postpaid_triggers if marker):
        return "postpaid"
    if "card info" in norm and "bank name" in norm and "msisdn" in norm:
        return "postpaid"

    return None


def classify_and_parse_email(email: Email, rules: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """
    Classify a single Outlook Email into 'prepaid', 'postpaid', or 'card_update',
    extracting chain fields cleanly while ignoring sender signature phones.
    """
    chain_text = _extract_email_text(email)
    if not chain_text:
        return None

    top_text, full_text = split_chain_messages(chain_text)
    category = _detect_category(top_text, rules=rules)
    if category is None:
        category = _detect_category(full_text, rules=rules)
    if category is None:
        return None

    msisdns = extract_chain_msisdns(full_text, subject=email.subject or "")
    regards_name = extract_regards_name(top_text) or extract_regards_name(full_text)
    bank_name = extract_bank_name(full_text)
    card_number = extract_card_number(full_text)
    expiry_date = extract_expiry_date(full_text)

    received_str = ""
    if email.received_time:
        received_str = email.received_time.strftime("%Y-%m-%d %I:%M %p")

    return {
        "category": category,
        "entry_id": email.entry_id or "",
        "subject": (email.subject or "").strip(),
        "sender_email": (email.sender_email or "").strip(),
        "received_time": received_str,
        "msisdns": msisdns,
        "regards_name": regards_name,
        "bank_name": bank_name,
        "card_number": card_number,
        "expiry_date": expiry_date,
        "body_preview": full_text[:1500],
    }


def _dedup_key(row_type: str, msisdn: Any, card_number: str, subject: str, received_time: str) -> Tuple[str, str, str]:
    if msisdn:
        return (row_type, str(msisdn), card_number or "")
    return (row_type, subject.lower(), received_time)


def parse_evening_emails(emails: List[Email], rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Parse a list of Outlook Email objects into the 3 IR Report (Evening) sections:
      - prepaid_rows: MSISDN, Regards Name, Subject, Time
      - postpaid_rows: MSISDN, Bank Name, Regards Name, Subject, Time
      - postpaid_and_card_rows: ALL Postpaid Activation + Card Update items with
        Type, MSISDN, Card Number, Expiry Date (MM--YY), Bank Name, Subject, Time
    """
    active_rules = rules if rules is not None else load_rules()
    prepaid_rows: List[Dict[str, Any]] = []
    postpaid_rows: List[Dict[str, Any]] = []
    postpaid_and_card_rows: List[Dict[str, Any]] = []

    seen_prepaid = set()
    seen_postpaid = set()
    seen_combined = set()

    matched_email_count = 0
    scanned_log: List[Dict[str, Any]] = []

    for email in emails:
        parsed = classify_and_parse_email(email, rules=active_rules)
        t_str = email.received_time.strftime("%Y-%m-%d %I:%M %p") if email.received_time else ""
        scanned_log.append(
            {
                "time": t_str,
                "subject": (email.subject or "").strip(),
                "category": (
                    {"prepaid": "Prepaid Activation", "postpaid": "Postpaid Activation", "card_update": "Card Update"}.get(parsed["category"], "Matched")
                    if parsed
                    else "Not Matched"
                ),
                "msisdns": ", ".join(str(m) for m in parsed["msisdns"]) if parsed and parsed["msisdns"] else "-",
            }
        )
        if not parsed or not parsed.get("msisdns"):
            continue
        matched_email_count += 1

        cat = parsed["category"]
        msisdns = parsed["msisdns"]

        for msisdn in msisdns:
            if cat == "prepaid":
                dkey = _dedup_key("prepaid", msisdn, "", parsed["subject"], parsed["received_time"])
                if dkey in seen_prepaid:
                    continue
                seen_prepaid.add(dkey)
                prepaid_rows.append(
                    {
                        "sl": len(prepaid_rows) + 1,
                        "msisdn": msisdn,
                        "regards_name": parsed["regards_name"],
                        "subject": parsed["subject"],
                        "received_time": parsed["received_time"],
                        "sender": parsed["sender_email"],
                        "body_preview": parsed["body_preview"],
                    }
                )
            elif cat == "postpaid":
                dkey = _dedup_key("postpaid", msisdn, parsed["card_number"], parsed["subject"], parsed["received_time"])
                if dkey not in seen_postpaid:
                    seen_postpaid.add(dkey)
                    postpaid_rows.append(
                        {
                            "sl": len(postpaid_rows) + 1,
                            "msisdn": msisdn,
                            "bank_name": parsed["bank_name"],
                            "regards_name": parsed["regards_name"],
                            "subject": parsed["subject"],
                            "received_time": parsed["received_time"],
                            "sender": parsed["sender_email"],
                            "body_preview": parsed["body_preview"],
                        }
                    )

                ckey = _dedup_key("Postpaid Activation", msisdn, parsed["card_number"], parsed["subject"], parsed["received_time"])
                if ckey not in seen_combined:
                    seen_combined.add(ckey)
                    postpaid_and_card_rows.append(
                        {
                            "sl": len(postpaid_and_card_rows) + 1,
                            "source_type": "Postpaid Activation",
                            "msisdn": msisdn,
                            "card_number": parsed["card_number"],
                            "expiry_date": parsed["expiry_date"],
                            "bank_name": parsed["bank_name"],
                            "subject": parsed["subject"],
                            "received_time": parsed["received_time"],
                            "body_preview": parsed["body_preview"],
                        }
                    )
            elif cat == "card_update":
                ckey = _dedup_key("Card Update", msisdn, parsed["card_number"], parsed["subject"], parsed["received_time"])
                if ckey not in seen_combined:
                    seen_combined.add(ckey)
                    postpaid_and_card_rows.append(
                        {
                            "sl": len(postpaid_and_card_rows) + 1,
                            "source_type": "Card Update",
                            "msisdn": msisdn,
                            "card_number": parsed["card_number"],
                            "expiry_date": parsed["expiry_date"],
                            "bank_name": parsed["bank_name"],
                            "subject": parsed["subject"],
                            "received_time": parsed["received_time"],
                            "body_preview": parsed["body_preview"],
                        }
                    )

    return {
        "total_scanned": len(emails),
        "matched_emails": matched_email_count,
        "prepaid_count": len(prepaid_rows),
        "postpaid_count": len(postpaid_rows),
        "postpaid_and_card_count": len(postpaid_and_card_rows),
        "card_update_only_count": sum(
            1 for r in postpaid_and_card_rows if r["source_type"] == "Card Update"
        ),
        "prepaid_rows": prepaid_rows,
        "postpaid_rows": postpaid_rows,
        "postpaid_and_card_rows": postpaid_and_card_rows,
        "scanned_log": scanned_log[:250],
    }
