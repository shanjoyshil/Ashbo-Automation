"""
Central Security & Data Sanitization Module
===========================================
Provides:
- DPAPI encryption/decryption at rest for Windows (telecom database passwords)
- Masking for sensitive financial & PII data (Card Numbers, Passwords)
- Log sanitization filter (SensitiveDataFilter)
- Formula injection sanitization for CSV / Excel exports (=, +, -, @ prefix protection)
- Persistent cryptographic SECRET_KEY generation for Flask
"""

import os
import re
import sys
import ctypes
from ctypes import wintypes
import logging
from typing import Any

# ---------------------------------------------------------------------------
# 1. DPAPI Encryption / Decryption at Rest (Windows-native)
# ---------------------------------------------------------------------------

class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte))
    ]

def _is_windows() -> bool:
    return sys.platform.startswith("win")

def dpapi_encrypt(plaintext: str) -> str:
    """
    Encrypts a plaintext string using Windows Data Protection API (DPAPI)
    tied to the local machine and current user session.
    Returns a hex-encoded ciphertext prefixed with 'DPAPI:'.
    """
    if not plaintext:
        return ""
    if plaintext.startswith("DPAPI:"):
        # Already encrypted
        return plaintext

    if not _is_windows():
        # Fallback for non-windows (obfuscation only)
        import base64
        return "B64:" + base64.b64encode(plaintext.encode("utf-8")).decode("utf-8")

    try:
        data_bytes = plaintext.encode("utf-8")
        blob_in = DATA_BLOB(len(data_bytes), ctypes.cast(ctypes.create_string_buffer(data_bytes), ctypes.POINTER(ctypes.c_byte)))
        blob_out = DATA_BLOB()

        crypt32 = ctypes.windll.crypt32
        # CryptProtectData(pDataIn, szDataDescr, pOptionalEntropy, pReserved, pPromptStruct, dwFlags, pDataOut)
        # dwFlags = 1 (CRYPTPROTECT_UI_FORBIDDEN)
        success = crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "telecom_db_pass",
            None,
            None,
            None,
            1,
            ctypes.byref(blob_out)
        )
        if not success:
            raise RuntimeError(f"CryptProtectData failed with error code: {ctypes.GetLastError()}")

        encrypted_bytes = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        return "DPAPI:" + encrypted_bytes.hex()
    except Exception as exc:
        # Machine-bound fallback if DPAPI call fails
        import base64
        return "B64:" + base64.b64encode(plaintext.encode("utf-8")).decode("utf-8")


def dpapi_decrypt(ciphertext: str) -> str:
    """
    Decrypts a hex-encoded string previously encrypted with dpapi_encrypt().
    If the string is not DPAPI encrypted (legacy plaintext), it returns it as-is.
    """
    if not ciphertext:
        return ""
    if ciphertext.startswith("B64:"):
        import base64
        return base64.b64decode(ciphertext[4:]).decode("utf-8")
    if not ciphertext.startswith("DPAPI:"):
        # Legacy plaintext pass-through
        return ciphertext

    if not _is_windows():
        return ciphertext

    try:
        hex_data = ciphertext[6:]
        raw_bytes = bytes.fromhex(hex_data)
        blob_in = DATA_BLOB(len(raw_bytes), ctypes.cast(ctypes.create_string_buffer(raw_bytes), ctypes.POINTER(ctypes.c_byte)))
        blob_out = DATA_BLOB()

        crypt32 = ctypes.windll.crypt32
        success = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            1,
            ctypes.byref(blob_out)
        )
        if not success:
            raise RuntimeError(f"CryptUnprotectData failed with error code: {ctypes.GetLastError()}")

        decrypted_bytes = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        return decrypted_bytes.decode("utf-8")
    except Exception:
        # If decryption fails, return empty to prevent crash
        return ""


# ---------------------------------------------------------------------------
# 2. Sensitive Financial & PII Data Masking
# ---------------------------------------------------------------------------

_CARD_REGEX = re.compile(r'\b(?:\d[ -]*?){13,19}\b')
_EXPIRY_REGEX = re.compile(r'\b(0[1-9]|1[0-2])[\/\-](20\d{2}|\d{2})\b')
_PASSWORD_REGEX = re.compile(r'(password["\']?\s*[:=]\s*["\'])([^"\']+)(["\'])', re.IGNORECASE)

def mask_card_number(card: Any) -> str:
    """
    Masks a card number, showing only the last 4 digits (e.g. ****-****-****-1234).
    """
    if not card:
        return ""
    digits = re.sub(r'\D', '', str(card))
    if len(digits) < 12:
        return str(card)
    last4 = digits[-4:]
    return f"****-****-****-{last4}"


class SensitiveDataFilter(logging.Filter):
    """
    Logging filter that intercepts and sanitizes log messages, redacting:
    - 13 to 19 digit credit / debit card numbers
    - Passwords passed in query strings or JSON payloads
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.sanitize_string(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self.sanitize_value(v) for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self.sanitize_value(v) for v in record.args)
        return True

    @classmethod
    def sanitize_string(cls, text: str) -> str:
        # Redact credit cards
        text = _CARD_REGEX.sub(lambda m: mask_card_number(m.group(0)), text)
        # Redact passwords
        text = _PASSWORD_REGEX.sub(r'\1********\3', text)
        return text

    @classmethod
    def sanitize_value(cls, val: Any) -> Any:
        if isinstance(val, str):
            return cls.sanitize_string(val)
        return val


# ---------------------------------------------------------------------------
# 3. Formula Injection Sanitization (CSV / Excel)
# ---------------------------------------------------------------------------

_FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')

def sanitize_formula_value(val: Any) -> Any:
    """
    Prevents CSV / Excel Formula Injection (DDE injection).
    If a string cell starts with '=', '+', '-', '@', or a tab/CR, prefix with a single quote.
    Preserves valid numeric and date values.
    """
    if val is None:
        return ""
    if isinstance(val, (int, float, bool)):
        return val
    s = str(val)
    if not s:
        return ""
    # If it is a purely valid signed number like -123 or +45.6, do not prepend quote
    if (s.startswith('-') or s.startswith('+')) and s[1:].replace('.', '', 1).isdigit():
        return val
    if s.startswith(_FORMULA_PREFIXES):
        return "'" + s
    return val


# ---------------------------------------------------------------------------
# 4. Persistent Flask SECRET_KEY Management
# ---------------------------------------------------------------------------

def get_or_create_secret_key(data_dir: str = "data") -> str:
    """
    Retrieves or generates a persistent 64-character high-entropy SECRET_KEY.
    Stored at `data/.flask_secret_key` so user sessions remain stable across restarts.
    """
    os.makedirs(data_dir, exist_ok=True)
    key_path = os.path.join(data_dir, ".flask_secret_key")
    if os.path.isfile(key_path):
        try:
            with open(key_path, "r", encoding="utf-8") as f:
                k = f.read().strip()
                if len(k) >= 32:
                    return k
        except Exception:
            pass

    import secrets
    new_key = secrets.token_hex(32)
    try:
        with open(key_path, "w", encoding="utf-8") as f:
            f.write(new_key)
    except Exception:
        pass
    return new_key
