"""
Credit Limit Background Service

Windows background service that continuously monitors Outlook for Credit Limit requests.
"""

import os
import time
import json
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Set

from core.report_history import record_activity, STATUS_SUCCESS, STATUS_FAILED
from infrastructure.outlook.reader import read_credit_limit_emails
from processes.credit_limit.cleaners import EmailCleaner
from processes.credit_limit.extractor import extract_msisdns_with_reason
from processes.credit_limit.rules import is_credit_limit_email, load_credit_limit_rules
from infrastructure.files.excel import export_to_excel

BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "logs"
CACHE_FILE = BASE_DIR / "processed_cache.json"

LOGS_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(LOGS_DIR / "app.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def load_processed_cache() -> Set[str]:
    """Load cached processed email IDs."""
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r") as f:
                data = json.load(f)
                return set(data.get("processed_ids", []))
        except (json.JSONDecodeError, IOError):
            return set()
    return set()


def save_processed_cache(processed_ids: Set[str]) -> None:
    """Save processed email IDs to cache."""
    try:
        with open(CACHE_FILE, "w") as f:
            json.dump({"processed_ids": list(processed_ids)}, f)
    except IOError as e:
        logger.error(f"Failed to save cache: {e}")


def process_new_emails(since_minutes: int = 1) -> Dict:
    """
    Process emails received in the last N minutes.

    Args:
        since_minutes: Minutes to look back for new emails.

    Returns:
        Dictionary with processing statistics.
    """
    processed_ids = load_processed_cache()
    new_processed_ids = set()

    date_from = datetime.now() - timedelta(minutes=since_minutes)
    date_to = datetime.now()

    logger.info(f"Checking for emails from {date_from} to {date_to}")

    emails = read_credit_limit_emails(
        date_from.strftime("%d-%m-%Y %H:%M"),
        date_to.strftime("%d-%m-%Y %H:%M"),
    )

    # Load saved credit-limit rules (accept/ignore keywords)
    active_rules = load_credit_limit_rules()
    logger.info(f"Loaded credit-limit rules: {len(active_rules.get('accept_keywords', []))} accept, {len(active_rules.get('ignore_keywords', []))} ignore")

    # Filter by already-processed emails
    new_emails = []
    skipped_count = 0

    for email in emails:
        if email.entry_id in processed_ids:
            skipped_count += 1
            continue

        new_emails.append(email)
        if email.entry_id:
            new_processed_ids.add(email.entry_id)

    logger.info(f"Found {len(new_emails)} new emails")

    cleaner = EmailCleaner()
    all_numbers = []

    # Record activity history STARTED event
    bg_activity_id = record_activity(
        None,
        activity_type="Generate",
        category="Payment",
        input_filename=None,
    )
    for email in new_emails:
        try:
            cleaned_body = cleaner.clean(email.body, email.html_body)

            if cleaner.is_roaming_unbilled_exclusion(cleaned_body):
                continue

            if cleaner.is_enhancement_report_exclusion(cleaned_body):
                continue

            # Validate email against saved credit-limit rules before any extraction
            if not is_credit_limit_email(cleaned_body, email.subject, rules=active_rules):
                logger.debug(f"Skipping email '{email.subject}': does not match saved credit-limit rules")
                continue

            rows, _ = extract_msisdns_with_reason(email, cleaned_body)
            all_numbers.extend(rows)
        except Exception as e:
            logger.error(f"Error processing email {email.entry_id}: {e}")

    # Record activity history SUCCESS event
    record_activity(
        None,
        activity_type="Generate",
        category="Payment",
        input_filename=None,
        duration_ms=0,
        activity_id=bg_activity_id,
    )

    if all_numbers:
        output_path = BASE_DIR / "credit_limit_numbers.xlsx"
        export_to_excel(all_numbers, output_path=output_path)
        logger.info(f"Saved {len(all_numbers)} numbers to {output_path}")

    if new_processed_ids:
        processed_ids.update(new_processed_ids)
        save_processed_cache(processed_ids)

    return {
        "total_emails": len(emails),
        "new_emails": len(new_emails),
        "skipped": skipped_count,
        "numbers_extracted": len(all_numbers),
        "numbers": [row.msisdn for row in all_numbers],
    }


def run_continuous(poll_interval: int = 30):
    """
    Run continuous monitoring loop.

    Args:
        poll_interval: Seconds between Outlook checks.
    """
    logger.info(f"Starting Credit Limit background service (poll every {poll_interval}s)")

    while True:
        try:
            result = process_new_emails()
            logger.info(f"Cycle complete: {result['new_emails']} new, {result['numbers_extracted']} numbers")

        except Exception as e:
            logger.error(f"Error in processing cycle: {e}")

        time.sleep(poll_interval)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Credit Limit Background Service")
    parser.add_argument("--once", action="store_true", help="Run single check and exit")
    parser.add_argument("--interval", type=int, default=30, help="Poll interval in seconds")

    args = parser.parse_args()

    if args.once:
        result = process_new_emails()
        print(f"Processed: {result['new_emails']} emails, {result['numbers_extracted']} numbers extracted")
    else:
        run_continuous(args.interval)
