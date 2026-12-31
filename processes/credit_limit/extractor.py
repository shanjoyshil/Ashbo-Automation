"""
MSISDN Extractor Module for Credit Limit Processing System V1.

Uses a state machine parser to extract MSISDN numbers from email content.
State transitions:
  SEARCHING → HEADER_FOUND → READING_NUMBERS → STOP
"""

import logging
import re
from typing import List, Optional, Tuple

from core.config import MSISDN_PATTERN
from core.models import Email, MsisdnRow
from core.utils import is_valid_msisdn_format, normalize_msisdn
from core.logging import get_logger

logger = get_logger(__name__)


class StateMachineParser:
    """
    State machine parser for MSISDN extraction.

    States:
        SEARCHING - Looking for MSISDN header or inline label
        HEADER_FOUND - MSISDN header detected, expecting numbers
        READING_NUMBERS - Actively reading numbers from list/table
        SIGNATURE_FOUND - Signature detected, stop parsing
        STOP - Parsing complete
    """

    SEARCHING = "SEARCHING"
    HEADER_FOUND = "HEADER_FOUND"
    READING_NUMBERS = "READING_NUMBERS"
    SIGNATURE_FOUND = "SIGNATURE_FOUND"
    STOP = "STOP"

    def __init__(self) -> None:
        """Initialize parser with compiled regex patterns."""
        self.msisdn_pattern = re.compile(MSISDN_PATTERN)
        # Bare 10-digit BD numbers (or legacy 881... 12-digit) accepted strictly inside
        # explicit MSISDN tables/contextual credit-limit blocks (excluding enhancement reports).
        self.table_10digit_pattern = re.compile(
            r"(?<![0-9])(?:881|1)[3-9][0-9]{8}(?![0-9])"
        )
        self.header_pattern = re.compile(
            r"\b(?:MSISDN|MSISD)\b[:\s\-–=]*", re.IGNORECASE
        )
        self.inline_pattern = re.compile(
            r"\b(?:MSISDN|MSISD)\b[:\s\-–=]*[^\d]*((?:8801|881|01|1)[3-9][0-9]{8})",
            re.IGNORECASE,
        )
        self.exclusion_pattern = re.compile(
            r"\b(?:Mobile|Cell|Phone|Contact|Alternative|Alternate|Secondary|Hotline|Customer\s+Alt\s+Number|Mobile\s+no|Mobile\s+Number|Contact\s+Number|Group\s+Email|E-mail|Tel|Telephone|Direct|Extension|Ext)\b",
            re.IGNORECASE,
        )
        self.signature_pattern = re.compile(
            r"^\s*(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b",
            re.IGNORECASE,
        )
        self.disclaimer_pattern = re.compile(r"\bDISCLAIMER\b", re.IGNORECASE)
        self.company_signatures = [
            "Robi Axiata",
            "Customer Experience",
            "Market Operation",
            "Service Provider",
        ]

    @staticmethod
    def _strip_formatting(number: str) -> str:
        """
        Strip surrounding formatting characters from a number.

        Handles wrapping characters like:
        *8801841975292*
        (8801841975292)
        [8801841975292]

        Args:
            number: Raw number string possibly wrapped in formatting characters.

        Returns:
            Number string with surrounding formatting characters removed.
        """
        return number.strip("*()[]{}<>")

    def _is_disclaimer(self, line: str) -> bool:
        """Check if line contains DISCLAIMER keyword."""
        return bool(self.disclaimer_pattern.search(line))

    def _is_signature(self, line: str) -> bool:
        """Check if line indicates email signature."""
        if self.signature_pattern.search(line):
            return True
        line_lower = line.lower()
        for sig in self.company_signatures:
            if sig.lower() in line_lower:
                return True
        return False

    def _has_msisdn(self, line: str, allow_bare_10digit: bool = False) -> bool:
        """Check if line contains any valid MSISDN pattern."""
        if self.msisdn_pattern.search(line):
            return True
        if allow_bare_10digit and self.table_10digit_pattern.search(line):
            return True
        return False

    def _extract_numbers(self, line: str, allow_bare_10digit: bool = False) -> List[str]:
        """Extract all MSISDN patterns from a line."""
        numbers = list(self.msisdn_pattern.findall(line))
        if allow_bare_10digit:
            for num in self.table_10digit_pattern.findall(line):
                if num not in numbers:
                    numbers.append(num)
        return numbers

    def _is_exclusion(self, line: str) -> bool:
        """Check if line contains exclusion keywords (Mobile, Alternative, etc.)."""
        return bool(self.exclusion_pattern.search(line))

    def _is_embedded_msisdn(self, line: str, msisdn: str) -> bool:
        """
        Check if an MSISDN is embedded within alphanumeric text without separators
        (e.g. 'RADIANT PHARMACEUTICALS01811409805').

        Allows valid MSISDNs directly preceded by 'MSISDN'/'MSISD' (e.g. 'MSISDN01895696412')
        or followed by a glued non-digit label word (e.g. '8801895710213Present').
        """
        msisdn_pos = line.find(msisdn)
        while msisdn_pos >= 0:
            before = line[:msisdn_pos]
            after = line[msisdn_pos + len(msisdn):]

            has_before_alnum = before[-1].isalnum() if before else False
            if has_before_alnum and re.search(r"(?:msisdn|msisd)$", before, re.IGNORECASE):
                has_before_alnum = False

            # Only reject trailing digits (already prevented by regex), not glued label words like 'Present'
            has_after_digit = after[0].isdigit() if after else False

            if not has_before_alnum and not has_after_digit:
                return False
            msisdn_pos = line.find(msisdn, msisdn_pos + len(msisdn))

        return True if line.find(msisdn) >= 0 else False

    def _handle_searching(self, line: str, numbers: List[str]) -> str:
        """
        Handle line while in SEARCHING state.

        Args:
            line: Current line text.
            numbers: Accumulated numbers list.

        Returns:
            Next state.
        """
        # Hard exclusion: contact/signature lines should never produce numbers
        if self._is_exclusion(line):
            return self.SEARCHING

        inline_match = self.inline_pattern.search(line)
        if inline_match:
            numbers.append(inline_match.group(1))
            return self.SEARCHING

        if self.header_pattern.search(line) and not self.msisdn_pattern.search(line):
            return self.HEADER_FOUND

        return self.SEARCHING

    def _handle_header_found(
        self, line: str, numbers: List[str], allow_bare_10digit: bool = False
    ) -> str:
        """
        Handle line while in HEADER_FOUND state.

        Args:
            line: Current line text.
            numbers: Accumulated numbers list.
            allow_bare_10digit: Whether bare 10-digit table numbers (e.g. 1841998610) are allowed.

        Returns:
            Next state.
        """
        if not line:
            return self.HEADER_FOUND

        # Hard exclusion: contact/signature lines should never produce numbers
        if self._is_exclusion(line):
            return self.HEADER_FOUND

        # Check for new header before checking inline pattern
        if self.header_pattern.search(line) and not self._has_msisdn(line, allow_bare_10digit) and not self.inline_pattern.search(line):
            return self.HEADER_FOUND

        inline_match = self.inline_pattern.search(line)
        if inline_match:
            numbers.append(inline_match.group(1))
            return self.HEADER_FOUND

        if self._has_msisdn(line, allow_bare_10digit):
            numbers.extend(self._extract_numbers(line, allow_bare_10digit))
            return self.READING_NUMBERS

        # Stay in HEADER_FOUND to preserve table context
        # Allows headers like "New Credit Limit Amount" and tolerates
        # intermediate non-number lines before data rows begin.
        return self.HEADER_FOUND

    def _handle_reading_numbers(
        self, line: str, numbers: List[str], allow_bare_10digit: bool = False
    ) -> str:
        """
        Handle line while in READING_NUMBERS state.

        Args:
            line: Current line text.
            numbers: Accumulated numbers list.
            allow_bare_10digit: Whether bare 10-digit table numbers are allowed.

        Returns:
            Next state.
        """
        if not line:
            return self.READING_NUMBERS

        # Hard exclusion: contact/signature lines should never produce numbers
        if self._is_exclusion(line):
            return self.READING_NUMBERS

        # Check for new header (allows nested tables / new sections)
        if self.header_pattern.search(line) and not self._has_msisdn(line, allow_bare_10digit) and not self.inline_pattern.search(line):
            return self.HEADER_FOUND

        inline_match = self.inline_pattern.search(line)
        if inline_match:
            numbers.append(inline_match.group(1))
            return self.READING_NUMBERS

        if self._has_msisdn(line, allow_bare_10digit):
            numbers.extend(self._extract_numbers(line, allow_bare_10digit))
            return self.READING_NUMBERS

        return self.READING_NUMBERS

    def _extract_from_subject(self, subject: str) -> List[str]:
        """
        Extract any MSISDN from subject line (Rule 4).
        Includes bare 10-digit BD numbers (1[3-9]XXXXXXXX) when subject has CL context.
        """
        if not subject:
            return []
        nums = list(self.msisdn_pattern.findall(subject))
        for num in self.table_10digit_pattern.findall(subject):
            if num not in nums:
                nums.append(num)
        return nums

    def _normalize_context_text(self, text: str) -> str:
        """
        Normalize common typos in credit-limit context text.

        This makes context detection tolerant of minor spelling variations
        without affecting MSISDN extraction.

        Args:
            text: Input text.

        Returns:
            Normalized text with common typos corrected.
        """
        replacements = {
            "creadit": "credit",
            "requst": "request",
            "adjsut": "adjust",
            "recude": "reduce",
            "remoVe": "remove",
        }
        result = text
        for old, new in replacements.items():
            result = result.replace(old, new)
        return result

    def _has_credit_limit_context(self, text: str, subject: str = "") -> bool:
        """
        Check if email contains strong credit-limit context keywords.

        Args:
            text: Email body text.
            subject: Email subject text (optional).

        Returns:
            True if credit-limit context is detected.
        """
        context_keywords = [
            "credit limit",
            "zero credit",
            "remove credit",
            "adjust credit",
            "reduce credit",
            "customer request",
            "new credit limit",
            "credit limit amount",
            "initial credit limit",
            "initial limit",
            "limit withdrawal",
            "limit withdraw",
            "credit limit issue",
            "credit limit zero",
            "zero limit",
            "zero initial credit",
            "credit limits adjust",
            "credit limit adjust",
            "credit limit reduce",
            "credit limit withdrawal",
            "credit limit withdraw",
            "remove initial credit limit",
            "cancel initial credit limit",
            "request to cancel initial credit limit",
            "request for zero initial credit",
            "requesting you to remove credit limit",
            "customer request for zero credit limit",
            "request for credit limit zero",
            "initial limit zero",
            "recredit",
            "credit limit set",
            "credit limit enhancement",
        ]
        combined = (text + " " + subject).lower()
        normalized = self._normalize_context_text(combined)
        return any(keyword in normalized for keyword in context_keywords)

    def _extract_contextual_block(self, text: str, subject: str = "") -> List[str]:
        """
        Extract MSISDNs from a contextual number block.

        Strategy:
        1. Check if email has credit-limit context
        2. Scan lines in order
        3. Look for consecutive MSISDN lines before signature/disclaimer
        4. Extract all valid MSISDNs from that block

        Args:
            text: Email body text.
            subject: Email subject text (optional).

        Returns:
            List of raw MSISDN strings found in contextual block.
        """
        if not text or not self._has_credit_limit_context(text, subject):
            return []

        allow_bare_10digit = "credit_limit_enhancement_report" not in text.lower()
        lines = text.split("\n")
        numbers: List[str] = []
        in_block = False

        for line_idx, line in enumerate(lines):
            line_stripped = line.strip()

            # Stop at disclaimer
            if self._is_disclaimer(line_stripped):
                break

            # Stop at signature
            if self._is_signature(line_stripped):
                break

            # Skip exclusion lines
            if self._is_exclusion(line_stripped):
                in_block = False
                continue

            # Check for MSISDN
            if self._has_msisdn(line_stripped, allow_bare_10digit):
                if not in_block:
                    in_block = True
                numbers.extend(self._extract_numbers(line_stripped, allow_bare_10digit))
            else:
                # Allow blank lines within block
                if not line_stripped:
                    continue
                # Non-blank, non-MISDN line breaks the block
                in_block = False

        logger.debug(f"[DIAG][extractor] Contextual block finished at line {line_idx}, numbers={numbers}")
        return numbers

    def parse(
        self, text: str, subject: str = ""
    ) -> Tuple[List[str], Optional[str]]:
        """
        Parse text and extract MSISDN numbers using state machine.

        Processing order:
        1. Extract from subject if subject has credit-limit context
        2. Run state machine on body text
        3. Run contextual block extraction on body
        4. Combine subject + body + contextual numbers and deduplicate

        Args:
            text: Email body text.
            subject: Email subject line.

        Returns:
            Tuple of (list of raw MSISDN strings, failure reason or None).
        """
        subject_numbers: List[str] = []
        if subject and self._has_credit_limit_context("", subject):
            subject_numbers = self._extract_from_subject(subject)

        if not text:
            return subject_numbers, None if subject_numbers else "Empty content"

        allow_bare_10digit = "credit_limit_enhancement_report" not in text.lower()
        lines = text.split("\n")
        body_numbers: List[str] = []
        state = self.SEARCHING
        failure_reason: Optional[str] = None

        logger.debug(f"[DIAG][extractor] State machine starting with {len(lines)} lines")
        for line_idx, line in enumerate(lines):
            line_stripped = line.strip()

            if self._is_disclaimer(line_stripped):
                state = self.STOP
                break

            if state != self.STOP and self._is_signature(line_stripped):
                state = self.SIGNATURE_FOUND
                break

            if state == self.STOP:
                break

            if state == self.SEARCHING:
                state = self._handle_searching(line_stripped, body_numbers)
            elif state == self.HEADER_FOUND:
                state = self._handle_header_found(
                    line_stripped, body_numbers, allow_bare_10digit=allow_bare_10digit
                )
            elif state == self.READING_NUMBERS:
                state = self._handle_reading_numbers(
                    line_stripped, body_numbers, allow_bare_10digit=allow_bare_10digit
                )

        logger.debug(f"[DIAG][extractor] State machine finished at line {line_idx}, state={state}, numbers={body_numbers}")

        # Strategy 3: Contextual credit-limit number block
        # Runs when state machine finds no numbers but email has credit-limit context
        logger.debug("[DIAG][extractor] Contextual block extraction started")
        contextual_numbers = self._extract_contextual_block(text, subject)
        logger.debug(f"[DIAG][extractor] Contextual block extraction found {len(contextual_numbers)} numbers")

        # Combine body and contextual numbers first
        body_and_context = list(dict.fromkeys(body_numbers + contextual_numbers))

        # Combine subject, body, and contextual numbers.
        # Subject numbers are only populated when the subject itself has
        # credit-limit context, so they are safe to include alongside body numbers.
        all_numbers = list(dict.fromkeys(subject_numbers + body_and_context))

        if not all_numbers:
            if state in (self.STOP, self.SIGNATURE_FOUND):
                failure_reason = "Parsing stopped by disclaimer or signature"
            elif state == self.HEADER_FOUND:
                failure_reason = "MSISDN header found but no numbers in body"
            elif state == self.READING_NUMBERS:
                failure_reason = "Numbers found but all excluded or invalid"
            else:
                failure_reason = "No MSISDN pattern detected in email"

        return all_numbers, failure_reason


class MsisdnExtractor:
    """
    Extracts MSISDN numbers from email content using state machine parser.

    Supports:
    - Inline labels: MSISDN: 8801..., MSISD - 8801..., etc.
    - Table format: MSISDN header followed by rows of numbers
    - Multi-line lists: MSISDN followed by blank line then numbers
    - Subject extraction: Any MSISDN in subject line
    - Context filtering: ignore Mobile, Alternative, signatures, disclaimers
    - Formatting character stripping: *8801..., (8801...), [8801...]
    """

    def __init__(self) -> None:
        """Initialize extractor with state machine parser."""
        self.parser = StateMachineParser()

    def extract(self, email: Email, cleaned_body: str) -> List[MsisdnRow]:
        """
        Extract MSISDN numbers from email using state machine parser.

        Args:
            email: Email object with metadata.
            cleaned_body: Cleaned plain text body.

        Returns:
            List of MsisdnRow objects, one per valid MSISDN found.
        """
        raw_numbers, _ = self.extract_with_reason(email, cleaned_body)
        return raw_numbers

    def extract_with_reason(
        self, email: Email, cleaned_body: str
    ) -> Tuple[List[MsisdnRow], Optional[str]]:
        """
        Extract MSISDN numbers with failure reason.

        Args:
            email: Email object with metadata.
            cleaned_body: Cleaned plain text body.

        Returns:
            Tuple of (list of MsisdnRow objects, failure reason or None).
        """
        raw_numbers, failure_reason = self.parser.parse(cleaned_body, email.subject)

        seen: set = set()
        unique_raw: List[str] = []
        for num in raw_numbers:
            if num not in seen:
                seen.add(num)
                unique_raw.append(num)

        rows: List[MsisdnRow] = []
        for raw_number in unique_raw:
            # Strip surrounding formatting characters before normalization
            stripped = StateMachineParser._strip_formatting(raw_number)

            try:
                normalized = normalize_msisdn(stripped)
            except ValueError as e:
                logger.warning(f"Failed to normalize MSISDN '{raw_number}': {e}")
                continue

            if not is_valid_msisdn_format(normalized):
                logger.warning(f"Invalid MSISDN format after normalization: {normalized}")
                continue

            # Check for embedded MSISDN (e.g., "RADIANT PHARMACEUTICALS01811409805")
            # Use the raw/stripped number for the check since that's what appears in the text
            parser = self.parser
            if parser._is_embedded_msisdn(cleaned_body, stripped):
                logger.debug(f"Rejecting embedded MSISDN: {normalized}")
                continue

            rows.append(
                MsisdnRow(
                    entry_id=email.entry_id,
                    msisdn=normalized,
                    received_time=email.received_time,
                    sender=email.sender_email,
                    subject=email.subject,
                )
            )

        if not rows and not failure_reason:
            failure_reason = "No valid MSISDN found in email"

        return rows, failure_reason


def extract_msisdns(email: Email, cleaned_body: str) -> List[MsisdnRow]:
    """
    Convenience function to extract MSISDNs from an email.

    Args:
        email: Email object with metadata.
        cleaned_body: Cleaned plain text body.

    Returns:
        List of MsisdnRow objects.
    """
    extractor = MsisdnExtractor()
    return extractor.extract(email, cleaned_body)


def extract_msisdns_with_reason(
    email: Email, cleaned_body: str
) -> Tuple[List[MsisdnRow], Optional[str]]:
    """
    Convenience function to extract MSISDNs with failure reason.

    Args:
        email: Email object with metadata.
        cleaned_body: Cleaned plain text body.

    Returns:
        Tuple of (list of MsisdnRow objects, failure reason or None).
    """
    extractor = MsisdnExtractor()
    return extractor.extract_with_reason(email, cleaned_body)


