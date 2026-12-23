"""
Credit Limit Processing System V1 - CLI Entry Point.

Reads emails from Outlook 'Credit Limit Requests' folder,
extracts MSISDN numbers, and exports to Excel.

Usage:
    python main.py --from "01-08-2026 00:00" --to "06-08-2026 23:59"
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from core.config import EXCEL_DEFAULT_FILENAME, MAX_EMAILS_PER_RUN
from processes.credit_limit.cleaners import EmailCleaner
from infrastructure.files.excel import export_to_excel
from processes.credit_limit.extractor import extract_msisdns_with_reason
from infrastructure.outlook.reader import read_credit_limit_emails
from core.logging import setup_logging


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Credit Limit Processing System V1 - Extract MSISDN from Outlook emails"
    )
    parser.add_argument(
        "--from",
        dest="date_from",
        required=True,
        help="Start date and time (DD-MM-YYYY HH:MM or YYYY-MM-DD HH:MM)",
    )
    parser.add_argument(
        "--to",
        dest="date_to",
        required=True,
        help="End date and time (DD-MM-YYYY HH:MM or YYYY-MM-DD HH:MM)",
    )
    parser.add_argument(
        "--output",
        dest="output",
        default=None,
        help=f"Output Excel file path (default: {EXCEL_DEFAULT_FILENAME})",
    )
    parser.add_argument(
        "--max-emails",
        dest="max_emails",
        type=int,
        default=MAX_EMAILS_PER_RUN,
        help=f"Maximum number of emails to process (default: {MAX_EMAILS_PER_RUN})",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose (DEBUG) logging",
    )
    return parser.parse_args()


def print_summary(
    total_emails: int,
    processed_emails: int,
    total_rows: int,
    unique_msisdns: int,
    output_path: Path,
) -> None:
    """
    Print processing summary to console.

    Args:
        total_emails: Total emails found in date range.
        processed_emails: Emails actually processed (after limit).
        total_rows: Total Excel rows generated.
        unique_msisdns: Number of unique MSISDNs extracted.
        output_path: Path to exported Excel file.
    """
    print("\n" + "=" * 60)
    print("PROCESSING SUMMARY")
    print("=" * 60)
    print(f"Total emails found:      {total_emails}")
    print(f"Emails processed:        {processed_emails}")
    print(f"Total rows exported:     {total_rows}")
    print(f"Unique MSISDNs:          {unique_msisdns}")
    print(f"Output file:             {output_path}")
    print("=" * 60)


def main() -> int:
    """
    Main entry point for the Credit Limit Processing System.

    Returns:
        Exit code (0 for success, non-zero for failure).
    """
    args = parse_args()

    # Setup logging
    log_level = "DEBUG" if args.verbose else "INFO"
    logger = setup_logging(__name__, level=log_level)

    logger.info("=" * 60)
    logger.info("Credit Limit Processing System V1")
    logger.info("=" * 60)
    logger.info(f"Date range: {args.date_from} to {args.date_to}")
    logger.info(f"Max emails: {args.max_emails}")

    # Initialize components
    cleaner = EmailCleaner()
    output_path = Path(args.output) if args.output else Path.cwd() / EXCEL_DEFAULT_FILENAME

    # Step 1: Read emails from Outlook
    logger.info("Reading emails from Outlook...")
    try:
        emails = read_credit_limit_emails(args.date_from, args.date_to)
    except Exception as e:
        logger.error(f"Failed to read emails: {e}")
        return 1

    total_emails = len(emails)

    if not emails:
        logger.warning("No emails found in the specified date range")
        print_summary(0, 0, 0, 0, output_path)
        return 0

    # Apply max emails limit
    if total_emails > args.max_emails:
        logger.warning(
            f"Limiting processing to {args.max_emails} emails (found {total_emails})"
        )
        emails = emails[: args.max_emails]

    processed_emails = len(emails)
    logger.info(f"Found {total_emails} email(s), processing {processed_emails}")

    # Step 2: Clean and extract MSISDNs from each email
    logger.info("Extracting MSISDNs...")
    all_rows = []
    unmatched_emails = []

    for email in emails:
        try:
            cleaned_body = cleaner.clean(email.body, email.html_body)
            rows, failure_reason = extract_msisdns_with_reason(email, cleaned_body)
            all_rows.extend(rows)

            if not rows:
                unmatched_emails.append({
                    "Received Time": email.received_time.isoformat() if email.received_time else None,
                    "Sender": email.sender_email,
                    "Subject": email.subject,
                    "Cleaned Body": cleaned_body,
                    "Why extraction failed": failure_reason or "No valid MSISDN found in email",
                })
        except Exception as e:
            logger.error(f"Failed to process email '{email.subject}': {e}")
            unmatched_emails.append({
                "Received Time": email.received_time.isoformat() if email.received_time else None,
                "Sender": email.sender_email,
                "Subject": email.subject,
                "Cleaned Body": "",
                "Why extraction failed": f"Processing error: {e}",
            })
            continue

    total_rows = len(all_rows)
    unique_msisdns = total_rows

    if not all_rows:
        logger.warning("No valid MSISDNs found in any emails")
        print_summary(total_emails, processed_emails, total_rows, unique_msisdns, output_path)
        return 0

    logger.info(f"Extracted {total_rows} MSISDN(s) total")

    # Step 3: Export to Excel
    logger.info(f"Exporting to Excel: {output_path}")
    try:
        export_to_excel(all_rows, output_path=output_path)
    except Exception as e:
        logger.error(f"Failed to export Excel: {e}")
        return 1

    # Step 4: Export unmatched emails if any
    if unmatched_emails:
        unmatched_path = Path.cwd() / "unmatched_emails.xlsx"
        try:
            unmatched_df = pd.DataFrame(unmatched_emails)
            unmatched_df.to_excel(unmatched_path, index=False)
            logger.info(f"Exported {len(unmatched_emails)} unmatched emails to {unmatched_path}")
        except Exception as e:
            logger.error(f"Failed to export unmatched emails: {e}")

    # Print summary
    print_summary(total_emails, processed_emails, total_rows, unique_msisdns, output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

