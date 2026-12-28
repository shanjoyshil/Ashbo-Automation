"""
Utility functions for the Credit Limit Processing System V1.
"""

import re
from pathlib import Path
from typing import Optional


def normalize_line_endings(text: str) -> str:
    """
    Normalize all line endings to Unix-style (\\n).

    Args:
        text: Input text with potentially mixed line endings.

    Returns:
        Text with all line endings normalized to \\n.
    """
    if not text:
        return text
    text = text.replace("\r\n", "\n")
    text = text.replace("\r", "\n")
    return text


def collapse_whitespace(text: str) -> str:
    """
    Collapse multiple consecutive whitespace characters into a single space.

    Args:
        text: Input text.

    Returns:
        Text with collapsed whitespace.
    """
    if not text:
        return text
    return re.sub(r"[ \t]+", " ", text)


def strip_html_tags(html: str) -> str:
    """
    Remove HTML tags from text.

    Args:
        html: HTML-formatted text.

    Returns:
        Plain text with HTML tags removed.
    """
    if not html:
        return html
    text = re.sub(r"<[^>]+>", "", html)
    text = text.replace("&nbsp;", " ")
    text = text.replace("&lt;", "<")
    text = text.replace("&gt;", ">")
    text = text.replace("&amp;", "&")
    text = text.replace("&quot;", '"')
    text = text.replace("&#39;", "'")
    return text


def normalize_msisdn(number: str) -> str:
    """
    Normalize MSISDN to standard 8801XXXXXXXXX format.

    Args:
        number: Raw number string (8801XXXXXXXXX or 01XXXXXXXXX).

    Returns:
        Normalized number in 8801XXXXXXXXX format.

    Raises:
        ValueError: If number cannot be normalized.
    """
    number = str(number).strip()
    number = re.sub(r"[\s\-]", "", number)
    if number.startswith("+"):
        number = number[1:]
    if number.startswith("00880"):
        number = number[2:]

    if re.fullmatch(r"8801[3-9][0-9]{8}", number):
        return number
    if re.fullmatch(r"01[3-9][0-9]{8}", number):
        return "88" + number
    # 10-digit local format without leading 0 or 88 (e.g., 1892213224, 1636011110) -> always add 880
    if re.fullmatch(r"1[3-9][0-9]{8}", number):
        return "880" + number
    # 12-digit legacy malformed format missing '0' after '88' (e.g., 881895674190 -> 8801895674190)
    if re.fullmatch(r"881[3-9][0-9]{8}", number):
        return "880" + number[2:]

    raise ValueError(f"Cannot normalize MSISDN: {number}")


def is_valid_msisdn_format(number: str) -> bool:
    """
    Check if a string matches the MSISDN pattern.

    Args:
        number: String to validate.

    Returns:
        True if the string matches MSISDN pattern, False otherwise.
    """
    if not number:
        return False
    return bool(re.fullmatch(r"(?:8801|01)[3-9][0-9]{8}", number))


def ensure_directory(path: Path) -> None:
    """
    Ensure a directory exists, creating it if necessary.

    Args:
        path: Directory path to ensure.
    """
    path.mkdir(parents=True, exist_ok=True)
