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
    r"(?:^\s*-{2,}\s*(?:Original Message|Previous Message)\s*-{2,}\s*$)"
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


def _split_chain_segments(text: str) -> List[str]:
    """Split an email chain into ordered messages: [top, nearest quote, ..., oldest quote]."""
    clean = normalize_line_endings(text or "")
    if not clean.strip():
        return []

    segments: List[str] = []
    last = 0
    for match in _CHAIN_SEPARATOR_RE.finditer(clean):
        segment = clean[last: match.start()].strip()
        if segment:
            segments.append(segment)
        last = match.end()

    tail = clean[last:].strip()
    if tail:
        segments.append(tail)

    if not segments:
        return [clean.strip()]
    return segments


def split_chain_messages(text: str) -> Tuple[str, str]:
    """Return (top_message_text, full_chain_text)."""
    clean = normalize_line_endings(text or "")
    segments = _split_chain_segments(clean)
    top = segments[0] if segments else clean.strip()
    return (top or clean), clean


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


def _is_suppressed_status_number(text: str, start: int, end: int) -> bool:
    """Return True when a candidate number is only part of a status/declined/no-bill note."""
    before_raw = text[max(0, start - 240):start]
    after_raw = text[end:min(len(text), end + 140)]
    after = re.sub(r"\s+", " ", after_raw).strip().lower()

    # Status table rows where the status follows the number on the next line.
    if re.match(
        r"^(?:"
        r"bar\s*\(|barred\b|barring\b|"
        r"local\s+cbs\s+pre[-\s]?deactive|pre[-\s]?deactive\b|deactive\b|deactivated\b|"
        r"inactive\b|blocked\b|suspended\b|"
        r"no\s+ir\s+due\s+bill|no\s+due\s+bill|"
        r"(?:credit\s+)?card\s+(?:has\s+been\s+)?declined|declined\b"
        r")",
        after,
    ):
        return True

    # Prose status notes where the number appears after the decline/no-bill phrase.
    before = re.sub(r"\s+", " ", before_raw).strip().lower()
    clause = re.split(r"[.;\n]", before)[-1]
    if re.search(
        r"(?:no\s+ir\s+due\s+bill|no\s+due\s+bill|"
        r"(?:credit\s+)?card\s+(?:has\s+been\s+)?declined|"
        r"card\s+has\s+been\s+expired|card\s+has\s+expired)",
        clause,
    ):
        return True

    return False


def _extract_segment_msisdns(text: str) -> List[int]:
    """Extract MSISDNs from one message segment, combining explicit labels and general matches."""
    sanitized = _strip_signatures_preserve_chain(text or "")
    spans: List[Tuple[int, int, str]] = []

    # 1. Explicit MSISDN / Service Number / Ref labels
    for match in _MSISDN_LABEL_RE.finditer(sanitized):
        group_idx = 1 if match.group(1) is not None else 2
        segment = (match.group(group_idx) or "").strip()
        if not segment:
            continue
        segment_offset = match.start(group_idx)
        cands = list(_BD_PHONE_CANDIDATE_RE.finditer(segment))
        if cands:
            for cand in cands:
                spans.append((segment_offset + cand.start(), segment_offset + cand.end(), cand.group(0)))
        else:
            normalized = _normalize_single_msisdn(segment)
            if normalized:
                spans.append((segment_offset, segment_offset + len(segment), normalized))

    # 2. General strict 8801XXXXXXXXX / 01XXXXXXXXX fallback anywhere in the same segment.
    # Do not early-return after explicit labels: emails can carry one labeled MSISDN and
    # another MSISDN inside the same confirmation paragraph/table.
    for cand in _BD_STRICT_PHONE_RE.finditer(sanitized):
        spans.append((cand.start(), cand.end(), cand.group(0)))

    spans.sort(key=lambda item: item[0])
    found: List[int] = []
    seen = set()
    for start, end, raw_val in spans:
        norm = _normalize_single_msisdn(raw_val)
        if not norm:
            continue
        if _is_suppressed_status_number(sanitized, start, end):
            continue
        num = int(norm)
        if num not in seen:
            seen.add(num)
            found.append(num)
    return found


def extract_chain_msisdns(chain_text: str, subject: str = "") -> List[int]:
    """
    Extract normalized 13-digit Bangladesh MSISDNs (as int 8801XXXXXXXXX),
    ignoring signature footer phones and status-only/declined/no-bill notes.
    """
    found = _extract_segment_msisdns(chain_text)
    if found:
        return found

    # Subject fallback only when the chain body has no usable number.
    found_subject: List[int] = []
    seen = set()
    for cand in _BD_STRICT_PHONE_RE.finditer(subject or ""):
        norm = _normalize_single_msisdn(cand.group(0))
        if norm:
            num = int(norm)
            if num not in seen:
                seen.add(num)
                found_subject.append(num)
    return found_subject


def _extract_easypay_irbill_msisdns(text: str) -> List[int]:
    """City Easypay nightly checking: keep only numbers tagged IRBILL (not IRPREPAID/untagged)."""
    clean = normalize_line_endings(text or "")
    found: List[int] = []
    seen = set()
    for match in re.finditer(
        r"(?<!\d)(?P<num>(?:\+?88\s*[-\s]*)?0?1[3-9](?:[\s-]?\d){8})(?!\d)\s*IRBILL\b",
        clean,
        re.I,
    ):
        norm = _normalize_single_msisdn(match.group("num"))
        if norm:
            num = int(norm)
            if num not in seen:
                seen.add(num)
                found.append(num)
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


def _detect_category(
    text: str,
    rules: Optional[Dict[str, Any]] = None,
    subject: str = "",
) -> Optional[str]:
    norm = _norm_ws(text)
    norm_subject = _norm_ws(subject)
    if not norm and not norm_subject:
        return None

    active_rules = rules if rules is not None else load_rules()
    combined = f"{norm} {norm_subject}".strip()

    # 0. Check user-defined exclusion triggers first
    exclusions = active_rules.get("exclusion_triggers") or []
    if any(marker in combined for marker in exclusions if marker):
        return None

    # 1. Card Update first so replies quoting Postpaid Activation are classified as Card Update
    raw_head = active_rules.get("card_update_trigger_head")
    card_head = _norm_ws(_CARD_UPDATE_TRIGGER_HEAD if raw_head is None else raw_head)
    raw_bodies = active_rules.get("card_update_trigger_bodies")
    card_bodies = _CARD_UPDATE_TRIGGER_BODIES if raw_bodies is None else raw_bodies
    if card_head and any(marker in norm for marker in card_bodies if marker) and card_head in norm:
        return "card_update"

    # 1b. Optional card-update extra triggers (short confirmations, request phrasing,
    # subject-only card update requests). Missing key means disabled for custom rules.
    extra_triggers = active_rules.get("card_update_extra_triggers") or []
    if any(marker in combined for marker in extra_triggers if marker):
        return "card_update"

    # 1c. City Easypay checking mails are parsed as Card Update using IRBILL-tagged rows only.
    easy_triggers = active_rules.get("easypay_triggers") or []
    if any(marker in norm for marker in easy_triggers if marker):
        return "card_update"

    # 2. Prepaid Activation (match any configured prepaid trigger phrase)
    raw_prepaid = active_rules.get("prepaid_triggers")
    prepaid_triggers = _PREPAID_TRIGGERS if raw_prepaid is None else raw_prepaid
    if any(marker in norm for marker in prepaid_triggers if marker):
        return "prepaid"

    # 3. Postpaid Activation (match any configured postpaid trigger phrase)
    raw_postpaid = active_rules.get("postpaid_triggers")
    postpaid_triggers = _POSTPAID_TRIGGERS if raw_postpaid is None else raw_postpaid
    if any(marker in norm for marker in postpaid_triggers if marker):
        return "postpaid"

    return None


def classify_and_parse_email(email: Email, rules: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """
    Classify a single Outlook Email into 'prepaid', 'postpaid', or 'card_update',
    extracting numbers from the matched message (or its nearest number-bearing quote)
    and ignoring sender signature phones / status-only table numbers.
    """
    chain_text = _extract_email_text(email)
    if not chain_text:
        return None

    active_rules = rules if rules is not None else load_rules()
    subject = email.subject or ""
    full_text = normalize_line_endings(chain_text)
    segments = _split_chain_segments(full_text)
    top_text = segments[0] if segments else full_text

    is_easypay = any(
        marker in _norm_ws(top_text)
        for marker in (active_rules.get("easypay_triggers") or [])
        if marker
    )

    # Classification is intentionally top-message based. Quoted older messages are
    # only used as a number/field fallback, never to reclassify unrelated replies,
    # forwards, declines, or status threads that merely quote an old request.
    category = _detect_category(top_text, rules=active_rules, subject=subject)
    matched_text = top_text
    matched_index = 0
    if category is None:
        return None

    if is_easypay:
        msisdns = _extract_easypay_irbill_msisdns(top_text)
        if not msisdns:
            return None
    else:
        # Use the matched message first. If it has no usable number (short reply
        # such as "IR bill updated." / "We have already updated." / "Card
        # information updated accordingly."), use the nearest quoted message that
        # contains a number — never sweep the entire quoted chain at once.
        msisdns = _extract_segment_msisdns(matched_text)
        if not msisdns:
            if matched_index == 0:
                order = list(range(1, len(segments)))
            else:
                order = [i for i in range(len(segments)) if i != matched_index]
            for idx in order:
                msisdns = _extract_segment_msisdns(segments[idx])
                if msisdns:
                    break
        if not msisdns:
            msisdns = extract_chain_msisdns("", subject=subject)
        if not msisdns:
            return None

    regards_name = (
        extract_regards_name(top_text)
        or extract_regards_name(matched_text)
        or extract_regards_name(full_text)
    )
    field_text = matched_text
    bank_name = extract_bank_name(field_text) or extract_bank_name(full_text)
    card_number = extract_card_number(field_text) or extract_card_number(full_text)
    expiry_date = extract_expiry_date(field_text) or extract_expiry_date(full_text)

    received_str = ""
    if email.received_time:
        received_str = email.received_time.strftime("%Y-%m-%d %I:%M %p")

    return {
        "category": category,
        "entry_id": email.entry_id or "",
        "subject": subject.strip(),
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
                if msisdn in seen_prepaid:
                    continue
                seen_prepaid.add(msisdn)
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
                if msisdn not in seen_postpaid:
                    seen_postpaid.add(msisdn)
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

                if msisdn not in seen_combined:
                    seen_combined.add(msisdn)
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
                if msisdn not in seen_combined:
                    seen_combined.add(msisdn)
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
