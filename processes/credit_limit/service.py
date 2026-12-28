"""
Credit Limit Process Service.

Orchestrates the Credit Limit processing workflow:
Outlook → Clean → Extract → Excel
"""

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.config import OUTPUT_DIR
from core.models import Email
from processes.credit_limit.cleaners import EmailCleaner
from processes.credit_limit.extractor import extract_msisdns_with_reason
from processes.credit_limit.rules import is_credit_limit_email, load_credit_limit_rules
from processes.credit_limit.progress_tracker import (
    mark_completed as mark_cl_completed,
    mark_error as mark_cl_error,
    update_stage as update_cl_stage,
)
from processes.credit_limit.models import ProcessingStage, ProcessingStatus
from infrastructure.outlook.reader import (
    read_credit_limit_emails,
    read_selected_credit_limit_emails,
)
from infrastructure.files.excel import export_to_excel

logger = logging.getLogger(__name__)

_DIRECT_200TK_RE = re.compile(
    r"(?:(?<!\$)\b200\s*(?:tk|taka|bdt)\b|\b200\s*/-|\b(?:tk|taka|bdt)\.?\s*200\b)",
    re.IGNORECASE,
)
_BARE_200_RE = re.compile(
    r"(?<!\$)(?<!USD\s)(?<!\d\.)\b200\b(?!\s*(?:%|usd|\$|mb|gb|kbps|mbps|min|mins|sec|secs|pcs|day|days))",
    re.IGNORECASE,
)
_CL_200_CONTEXT_RE = re.compile(
    r"\b(?:add|added|adjust|adjusted|instead\s+of|credit\s*limit|cl|limit|enhance|increase|reduce|amount|make\s+it|set|tk|taka|bdt)\b",
    re.IGNORECASE,
)


def detect_200tk_request(subject: str, cleaned_body: str, raw_body: str = "") -> Optional[str]:
    """
    Detect whether a Credit Limit email mentions adding/adjusting 200 TK.

    Returns a short matching snippet for UI display, or None if not matched.
    """
    subject_text = (subject or "").strip()
    body_text = (cleaned_body or raw_body or "").strip()

    if subject_text and (
        _DIRECT_200TK_RE.search(subject_text)
        or (_BARE_200_RE.search(subject_text) and _CL_200_CONTEXT_RE.search(subject_text))
    ):
        # Also look for an informative line in body if present
        for raw_line in body_text.splitlines():
            line = " ".join(raw_line.split())
            if line and (_DIRECT_200TK_RE.search(line) or (_BARE_200_RE.search(line) and _CL_200_CONTEXT_RE.search(line))):
                return line[:180]
        return f"Subject: {subject_text}"[:180]

    for raw_line in body_text.splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue
        if _DIRECT_200TK_RE.search(line):
            return line[:180]
        if _BARE_200_RE.search(line) and _CL_200_CONTEXT_RE.search(line):
            return line[:180]

    return None


class CreditLimitProcess:
    """
    Service layer for Credit Limit operations.
    """

    def __init__(self, output_dir: Optional[Path] = None) -> None:
        self.output_dir = Path(output_dir) if output_dir else OUTPUT_DIR
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.cleaner = EmailCleaner()

    def process(
        self,
        date_from: str,
        date_to: str,
        max_emails: int,
        output_filename: str,
        rules: Optional[Dict] = None,
        selected_folder_ids: Optional[List[str]] = None,
    ) -> Dict:
        """
        Run the full Credit Limit processing workflow.

        Args:
            date_from: Start date/time string.
            date_to: End date/time string.
            max_emails: Maximum emails to process.
            output_filename: Target Excel filename.
            rules: Optional custom rules dictionary.

        Returns:
            Dictionary with processing results.
        """
        active_rules = rules if rules is not None else load_credit_limit_rules()

        # Step 1: Read emails
        update_cl_stage(None, ProcessingStage.CONNECTING_OUTLOOK, "Connecting to Outlook...")
        if selected_folder_ids:
            emails = read_selected_credit_limit_emails(
                date_from,
                date_to,
                selected_folder_ids,
            )
        else:
            emails = read_credit_limit_emails(date_from, date_to)
        total_emails = len(emails)

        if total_emails == 0:
            return {
                "total_emails": 0,
                "processed_emails": 0,
                "total_rows": 0,
                "unique_msisdns": 0,
                "output_path": "",
                "filename": "",
                "tk200_emails": [],
            }

        if total_emails > max_emails:
            emails = emails[:max_emails]

        processed_emails = len(emails)

        # Step 2: Clean and extract
        update_cl_stage(None, ProcessingStage.PROCESSING_EMAILS, f"Processing {processed_emails} emails...")
        all_rows = []
        unmatched_emails = []
        tk200_emails = []

        for idx, email in enumerate(emails, 1):
            try:
                cleaned_body = self.cleaner.clean(email.body, email.html_body)
                filter_body = cleaned_body or email.body

                if not is_credit_limit_email(filter_body, email.subject, rules=active_rules):
                    continue

                rows, failure_reason = extract_msisdns_with_reason(email, cleaned_body)
                # Check if cleaned_body itself yielded any body MSISDNs; if not, fallback to
                # chain-preserved body so forwarded MSISDN lists are never missed.
                body_only_rows, _ = extract_msisdns_with_reason(
                    Email(
                        entry_id=email.entry_id,
                        subject="",
                        body=email.body,
                        html_body=email.html_body,
                        sender_email=email.sender_email,
                        received_time=email.received_time,
                    ),
                    cleaned_body,
                )
                if not body_only_rows:
                    chain_body = self.cleaner.clean_preserve_chain(email.body, email.html_body)
                    if chain_body and chain_body != cleaned_body:
                        chain_rows, chain_reason = extract_msisdns_with_reason(email, chain_body)
                        if chain_rows:
                            existing_nums = {r.msisdn for r in rows}
                            for cr in chain_rows:
                                if cr.msisdn not in existing_nums:
                                    rows.append(cr)
                                    existing_nums.add(cr.msisdn)
                            failure_reason = None
                        elif not rows and chain_reason:
                            failure_reason = chain_reason
                all_rows.extend(rows)

                tk200_snippet = detect_200tk_request(email.subject, cleaned_body or filter_body, "")
                if tk200_snippet is not None:
                    seen_email_msisdns = list(dict.fromkeys(r.msisdn for r in rows if r.msisdn))
                    tk200_emails.append({
                        "received_time": email.received_time.strftime("%Y-%m-%d %H:%M") if email.received_time else "",
                        "sender": email.sender_email or "",
                        "subject": email.subject or "(No Subject)",
                        "msisdns": seen_email_msisdns,
                        "snippet": tk200_snippet,
                    })

                if not rows:
                    unmatched_emails.append({
                        "received_time": email.received_time.strftime("%Y-%m-%d %H:%M") if email.received_time else "",
                        "sender": email.sender_email or "",
                        "subject": email.subject or "(No Subject)",
                        "body_preview": (cleaned_body or filter_body or "")[:240],
                        "reason": failure_reason or "No valid MSISDN found in email",
                    })
            except Exception as e:
                logger.warning(f"Failed to process email '{email.subject}': {e}")
                continue

        # Step 3: Deduplicate
        seen = set()
        unique_rows = []
        for row in all_rows:
            if row.msisdn not in seen:
                seen.add(row.msisdn)
                unique_rows.append(row)

        total_rows = len(all_rows)
        unique_msisdns = len(unique_rows)

        if not unique_rows:
            return {
                "total_emails": total_emails,
                "processed_emails": processed_emails,
                "total_rows": total_rows,
                "unique_msisdns": unique_msisdns,
                "output_path": "",
                "filename": "",
                "tk200_emails": tk200_emails,
                "unmatched_emails": unmatched_emails,
            }

        # Step 4: Export to Excel
        update_cl_stage(None, ProcessingStage.GENERATING_EXCEL, "Generating Excel file...")
        output_path = self.output_dir / output_filename
        result_path = export_to_excel(unique_rows, output_path=output_path)

        return {
            "total_emails": total_emails,
            "processed_emails": processed_emails,
            "total_rows": total_rows,
            "unique_msisdns": unique_msisdns,
            "output_path": str(result_path),
            "filename": result_path.name,
            "tk200_emails": tk200_emails,
            "unmatched_emails": unmatched_emails,
        }
