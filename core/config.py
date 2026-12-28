"""
Application-wide constants for Credit / Operations Automation System.

All configurable values are defined here.
"""

import os
from pathlib import Path

# ============================================================================
# Project Paths
# ============================================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
LOGS_DIR = PROJECT_ROOT / "logs"
DATA_DIR = PROJECT_ROOT / "data"
OUTPUT_DIR = DATA_DIR / "outputs"

# ============================================================================
# Outlook Configuration
# ============================================================================

OUTLOOK_FOLDER_TARGET = "Credit Limit Requests"
OUTLOOK_INBOX_NAME = "Inbox"
OUTLOOK_MAIL_ITEM_CLASS = 43  # OlObjectClass.olMail

# ============================================================================
# MSISDN Configuration
# ============================================================================

# Bangladesh mobile number patterns
# Supports: 8801XXXXXXXXX (13 digits), 01XXXXXXXXX (11 digits),
# and numbers without leading 88/0 (e.g., 189XXXXXXX, 163XXXXXXX)
MSISDN_PATTERN = r"(?<![0-9])(?:(?:8801|01)[3-9][0-9]{8}|(?:88)?(?:189|163)[0-9]{7})(?![0-9])"
MSISDN_NORMALIZED_PREFIX = "88"

# ============================================================================
# Excel Configuration
# ============================================================================

EXCEL_DEFAULT_FILENAME = "credit_limit_numbers.xlsx"
EXCEL_SHEET_NAME = "Extracted Numbers"
EXCEL_COLUMNS = [
    "EntryID",
    "MSISDN",
    "Received Time",
    "Sender",
    "Subject",
]

# ============================================================================
# Performance Configuration
# ============================================================================

OUTLOOK_ITERATION_LIMIT = 1000  # Safety limit for item iteration
OUTLOOK_BATCH_SIZE = 100  # Items to process in one batch
EXCEL_APPEND_CHUNK_SIZE = 500  # Rows per chunk for large appends
MAX_EMAILS_PER_RUN = 10000  # Maximum emails to process in one run

# ============================================================================
# Logging Configuration
# ============================================================================

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_LEVEL = "INFO"
LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
LOG_BACKUP_COUNT = 5

# ============================================================================
# Retry Configuration
# ============================================================================

MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 2
RETRY_BACKOFF_FACTOR = 2
