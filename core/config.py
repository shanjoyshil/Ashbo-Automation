"""
Application-wide constants for Credit / Operations Automation System.

All configurable values are defined here.
"""

import os
from pathlib import Path


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


# ============================================================================
# Project Paths
# ============================================================================

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = _PROJECT_ROOT / "config"

# DATA_DIR and LOGS_DIR can be overridden via environment variables for testing.
_DATA_DIR_ENV = os.environ.get("DATA_DIR", "")
_LOGS_DIR_ENV = os.environ.get("LOGS_DIR", "")

PROJECT_ROOT = _PROJECT_ROOT
DATA_DIR = Path(_DATA_DIR_ENV) if _DATA_DIR_ENV else _PROJECT_ROOT / "data"
LOGS_DIR = Path(_LOGS_DIR_ENV) if _LOGS_DIR_ENV else _PROJECT_ROOT / "logs"
OUTPUT_DIR = DATA_DIR / "outputs"


def _load_env_file() -> None:
    """Load environment variables from a local .env file (if present).

    Environment variables already set in the process take precedence.
    Never logs or prints secret values.

    AUTH_ENABLED is intentionally excluded from .env loading so that
    it is controlled exclusively by process environment variables.
    This allows the test suite to disable auth without modifying .env.
    """
    env_path = PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ and key != "AUTH_ENABLED":
                    os.environ[key] = value
    except Exception:
        # Silently ignore .env read errors; env vars remain the source of truth
        pass


_load_env_file()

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

# ============================================================================
# Authentication Configuration (Phase 1)
# ============================================================================

# Supabase Auth (anon key only; service-role key never on desktop)
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")

# Synthetic email domain for username-to-auth mapping.
# Must be verified against the hosted Supabase project before enabling.
SUPABASE_EMAIL_DOMAIN = os.environ.get("SUPABASE_EMAIL_DOMAIN", "portal.local")

# Session lifetime (seconds). Default 30 days.
SESSION_LIFETIME_SECONDS = int(os.environ.get("SESSION_LIFETIME_SECONDS", "2592000"))

# Offline authorization lease maximum validity (hours). Default 24 hours.
OFFLINE_LEASE_HOURS = int(os.environ.get("OFFLINE_LEASE_HOURS", "24"))

# Windows Credential Manager target name for token / signing-key storage.
CREDENTIAL_MANAGER_TARGET = os.environ.get("CREDENTIAL_MANAGER_TARGET", "CreditLimitPortal")

# Application version (recorded in report history)
APP_VERSION = os.environ.get("APP_VERSION", "1.4.2")

# How often (seconds) an authenticated portal session is re-checked against the
# user's Supabase profile so deactivated accounts lose access promptly. When
# Supabase is unreachable the local offline lease status is used instead.
AUTH_PROFILE_REVALIDATE_SECONDS = int(os.environ.get("AUTH_PROFILE_REVALIDATE_SECONDS", "60"))

# Admin Panel URL used for role-based redirects and single sign-on handoff.
# Admins who sign in on the Flask portal are sent to this Admin Dashboard.
ADMIN_PANEL_URL = os.environ.get("ADMIN_PANEL_URL", "http://127.0.0.1:8788").rstrip("/")

# Enable authentication gate on protected routes (default off until configured)
AUTH_ENABLED = _env_flag("AUTH_ENABLED", False)
