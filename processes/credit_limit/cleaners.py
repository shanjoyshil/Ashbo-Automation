"""
Email Cleaner Module for Credit Limit Processing System V1.

Normalizes email content by:
- Converting HTML to plain text
- Removing forwarded/quoted content
- Removing signature blocks
- Removing disclaimer text
- Normalizing line endings
- Collapsing whitespace
"""

import logging
import re
from typing import Optional

from core.utils import collapse_whitespace, normalize_line_endings, strip_html_tags
from core.logging import get_logger

logger = get_logger(__name__)


class EmailCleaner:
    """Cleans and normalizes email content for MSISDN extraction."""

    # Patterns that indicate forwarded/quoted content boundaries
    FORWARD_MARKERS = [
        r"\n\s*-+\s*Original Message\s*-+\s*\n",
        r"\n\s*-+\s*Forwarded Message\s*-+\s*\n",
        r"\n\s*Forwarded message\s*\n",
        r"\n-----Original",
        r"\n----- Forwarded",
    ]

    def __init__(self, debug: bool = False) -> None:
        """
        Initialize the email cleaner.

        Args:
            debug: If True, store intermediate cleaning stages for diagnostic output.
        """
        self.debug = debug
        self._last_current_message = ""
        self._last_removed_content = ""

    def clean(self, email_body: str, html_body: Optional[str] = None) -> str:
        """
        Clean email body content.

        Pipeline:
        1. Choose source (prefer HTML if body is empty/short)
        2. Normalize line endings
        3. Convert HTML to plain text
        4. Remove forwarded/quoted content
        5. Remove signatures and disclaimers
        6. Collapse whitespace

        Args:
            email_body: Plain text body from Outlook.
            html_body: HTML body from Outlook (optional).

        Returns:
            Cleaned plain text ready for MSISDN extraction.
        """
        # Choose source: prefer HTML if body is empty/short
        if not email_body or len(email_body.strip()) < 10:
            if html_body:
                logger.debug("Using HTML body (plain text body is empty or too short)")
                text = html_body
            else:
                logger.debug("Email has no body content")
                return ""
        else:
            text = email_body

        # Step 1: Normalize line endings
        text = normalize_line_endings(text)

        # Step 3: Convert HTML to plain text
        if "<" in text and ">" in text:
            logger.debug("[DIAG][cleaner] HTML detected, preparing tables and blockquotes")
            text = self._prepare_html_table(text)
            text = self._remove_html_blockquotes(text)
            text = strip_html_tags(text)

        # Step 4: Remove forwarded/quoted content
        logger.debug("[DIAG][cleaner] Removing quoted content")
        text, removed = self._remove_quoted_content(text)

        # Step 5: Remove signatures and disclaimers
        logger.debug("[DIAG][cleaner] Removing signatures/disclaimers")
        text = self._remove_signatures_and_disclaimers(text)

        # Step 5: Collapse whitespace
        text = collapse_whitespace(text)

        # Step 6: Strip leading/trailing whitespace
        text = text.strip()

        # Store diagnostic info if debug mode
        if self.debug:
            self._last_current_message = text
            self._last_removed_content = removed

        logger.debug(f"Cleaned email body: {len(email_body or '')} chars -> {len(text)} chars")
        return text

    def clean_preserve_chain(
        self, email_body: str, html_body: Optional[str] = None
    ) -> str:
        """
        Clean HTML and signatures/disclaimers while preserving forwarded/quoted
        email bodies so forwarded MSISDN tables are not lost.
        """
        if not email_body or len(email_body.strip()) < 10:
            if html_body:
                text = html_body
            else:
                return ""
        else:
            text = email_body

        text = normalize_line_endings(text)
        if "<" in text and ">" in text:
            text = self._prepare_html_table(text)
            text = strip_html_tags(text)

        text = self._remove_signatures_and_disclaimers(text)
        text = collapse_whitespace(text)
        return text.strip()

    def _prepare_html_table(self, text: str) -> str:
        """
        Convert HTML table cells/rows into newline-separated text.

        Before stripping HTML tags, replace table cell/row end tags
        with newlines so that adjacent cell contents are separated.

        Example:
            <td>8801895615434</td><td>0</td>
            becomes:
            8801895615434
            0

        Args:
            text: Input HTML text.

        Returns:
            Text with table structure preserved as newlines.
        """
        text_lower = text.lower()
        if "<table" not in text_lower and "<td" not in text_lower:
            return text

        # Replace </td> with newline to separate cells
        text = re.sub(r"</td>", "\n", text, flags=re.IGNORECASE)
        # Replace </tr> with newline to separate rows
        text = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
        return text

    def _find_email_header_block(self, text: str) -> Optional[int]:
        """
        Find the start of an email header block using line-based scanning.

        Detects quoted email headers by looking for a From: line followed by
        Sent:, To:, and/or Subject: lines within a small window.

        This line-based approach avoids catastrophic backtracking that can occur
        with multi-line regex patterns on large email bodies.

        Args:
            text: Input text.

        Returns:
            Character offset of the header block start, or None if not found.
        """
        lines = text.split("\n")
        for i, line in enumerate(lines):
            line_stripped = line.strip()
            if not line_stripped.lower().startswith("from:"):
                continue
            # Found a From: line - check for subsequent header lines
            found_sent = False
            found_to = False
            found_subject = False
            for j in range(i + 1, min(i + 12, len(lines))):
                next_line = lines[j].strip().lower()
                if next_line.startswith("sent:"):
                    found_sent = True
                elif next_line.startswith("to:"):
                    found_to = True
                elif next_line.startswith("subject:"):
                    found_subject = True
                elif next_line.startswith("cc:"):
                    continue
                elif next_line == "":
                    continue
                else:
                    # Non-header line breaks the block
                    break
            if found_sent or found_to or found_subject:
                # Found a valid email header block
                # Return the character offset of this line in the original text
                return text.find(line_stripped)
        return None

    def _remove_html_blockquotes(self, text: str) -> str:
        """
        Remove HTML <blockquote> sections which typically contain quoted content.

        Args:
            text: Input HTML text.

        Returns:
            Text with blockquote sections removed.
        """
        # Remove entire blockquote elements and their content
        text = re.sub(
            r"<blockquote[^>]*>.*?</blockquote>",
            "",
            text,
            flags=re.DOTALL | re.IGNORECASE,
        )
        return text

    def _remove_quoted_content(self, text: str) -> tuple[str, str]:
        """
        Remove forwarded/replied/quoted content from email body.

        Detection order:
        1. Explicit forward markers (-----Original Message-----)
        2. Separator lines before email headers (e.g., "----")
        3. Email header blocks (From/Sent/To/Subject together)
        4. "On <date>, <person> wrote:" patterns
        5. Lines starting with > (quoted text)

        Args:
            text: Input text.

        Returns:
            Tuple of (cleaned text, removed content).
        """
        import time
        removed_parts = []
        _t0 = time.time()

        # Strategy 1: Explicit forward markers
        for marker in self.FORWARD_MARKERS:
            match = re.search(marker, text, re.IGNORECASE)
            if match:
                logger.debug(f"[DIAG][cleaner] Strategy 1 matched at {match.start()}")
                removed_parts.append(text[match.start():])
                text = text[: match.start()]
                break

        # Strategy 2: Separator line before email headers
        # Detect lines like "----", "----Original", etc. followed by From:/Sent:/Subject:
        logger.debug("[DIAG][cleaner] Strategy 2: separator+headers")
        _t1 = time.time()
        separator_pattern = re.compile(
            r"\n[-_]{3,}\s*\n\s*From:\s*.+\n\s*Sent:\s*.+",
            re.IGNORECASE | re.DOTALL,
        )
        match = separator_pattern.search(text)
        if match:
            logger.debug(f"[DIAG][cleaner] Strategy 2 matched at {match.start()}")
            removed_parts.append(text[match.start():])
            text = text[: match.start()]
        _t2 = time.time()

        # Strategy 3: Email header block detection (LINE-BASED to avoid catastrophic backtracking)
        # Look for a block containing From: followed by Sent:, To:, Subject: lines
        logger.debug("[DIAG][cleaner] Strategy 3: header block")
        _t3 = time.time()
        header_start = self._find_email_header_block(text)
        if header_start is not None:
            logger.debug(f"[DIAG][cleaner] Strategy 3 matched at {header_start}")
            removed_parts.append(text[header_start:])
            text = text[:header_start]
        _t4 = time.time()

        # Strategy 4: "On <date>, <person> wrote:" pattern
        logger.debug("[DIAG][cleaner] Strategy 4: on-wrote")
        _t5 = time.time()
        on_wrote_pattern = re.compile(
            r"\n\s*On\s+[\w\s,]+,\s*[\w\s]+wrote:\s*\n",
            re.IGNORECASE,
        )
        match = on_wrote_pattern.search(text)
        if match:
            logger.debug(f"[DIAG][cleaner] Strategy 4 matched at {match.start()}")
            removed_parts.append(text[match.start():])
            text = text[: match.start()]
        _t6 = time.time()

        # Strategy 5: Lines starting with > (quoted text)
        # Only remove if there's a significant block of quoted lines
        logger.debug("[DIAG][cleaner] Strategy 5: quoted lines")
        _t7 = time.time()
        lines = text.split("\n")
        quoted_start = None
        for i, line in enumerate(lines):
            if line.strip().startswith(">"):
                if quoted_start is None:
                    quoted_start = i
            elif quoted_start is not None and line.strip():
                # Non-empty, non-quoted line breaks the quoted block
                if not line.strip().startswith(">"):
                    # Check if this is just whitespace
                    if line.strip():
                        quoted_start = None
        
        if quoted_start is not None:
            removed_quoted = "\n".join(lines[quoted_start:])
            removed_parts.append(removed_quoted)
            text = "\n".join(lines[:quoted_start])
        _t8 = time.time()

        _t_total = _t8 - _t0
        logger.debug(f"[DIAG][cleaner] _remove_quoted_content timings: S1={_t1-_t0:.3f}s S2={_t2-_t1:.3f}s S3={_t4-_t3:.3f}s S4={_t6-_t5:.3f}s S5={_t8-_t7:.3f}s total={_t_total:.3f}s")

        removed_content = "\n".join(removed_parts) if removed_parts else ""
        return text, removed_content

    def _remove_signatures_and_disclaimers(self, text: str) -> str:
        """
        Remove signature blocks and disclaimer text.

        Stops at the first occurrence of:
        - Regards, Best Regards, Thanks, Thank you, Sincerely
        - Company signatures: Robi Axiata, Customer Experience, Market Operation, Service Provider
        - DISCLAIMER keyword
        - Mobile:/Phone:/Contact: lines

        Args:
            text: Input text.

        Returns:
            Text with signatures and disclaimers removed.
        """
        signature_pattern = re.compile(
            r"^\s*(?:Regards|Best\s+Regards|Thanks|Thank\s+you|Sincerely)\b",
            re.IGNORECASE,
        )
        disclaimer_pattern = re.compile(r"\bDISCLAIMER\b", re.IGNORECASE)
        company_signatures = [
            "Robi Axiata",
            "Customer Experience",
            "Market Operation",
            "Service Provider",
        ]

        lines = text.split("\n")
        result_lines = []

        for line in lines:
            line_stripped = line.strip()

            # Stop at disclaimer
            if disclaimer_pattern.search(line_stripped):
                break

            # Stop at signature keywords
            if signature_pattern.search(line_stripped):
                break

            # Stop at company signatures
            for sig in company_signatures:
                if sig.lower() in line_stripped.lower():
                    break
            else:
                # Not a company signature line
                result_lines.append(line)
                continue

            # If we get here, it's a signature line - stop
            break

        # Join the result lines first (this removes disclaimer/signature content)
        text = "\n".join(result_lines)

        # Also remove lines that are contact info (Mobile:/Phone:/Contact:/etc.)
        # These patterns match lines that START with a contact label followed by a phone number.
        # The contact label is REQUIRED - bare numbers without a contact label are NOT removed.
        contact_line_pattern = re.compile(
            r"^\s*(?:Mobile|Mobile\s+no|Mobile\s+Number|Phone|Contact|Contact\s+Number|Hotline|Cell|Tel|Telephone|Direct|Extension|Ext|Group\s+Email|E-mail|Email)\s*[:\-\s]*\+?\d{5,}",
            re.IGNORECASE | re.MULTILINE,
        )
        # Remove lines matching the contact pattern
        text = re.sub(contact_line_pattern, "", text)
        
        # Remove lines that start with contact labels (broader match for labels without numbers)
        contact_prefix_pattern = re.compile(
            r"^(?:\s*(?:Mobile|Mobile\s+no|Mobile\s+Number|Phone|Contact|Contact\s+Number|Hotline|Cell|Tel|Telephone|Direct|Extension|Ext|Group\s+Email|E-mail|Email)\s*[:\-\s]*).*$",
            re.IGNORECASE | re.MULTILINE,
        )
        text = re.sub(contact_prefix_pattern, "", text)
        
        return text

    def is_roaming_unbilled_exclusion(self, text: str) -> bool:
        """
        Check if email matches the roaming/unbilled-usage hard exclusion pattern.

        Exclusion criteria (ALL must be present):
        - "roaming" (case-insensitive)
        - "unbilled usage" (case-insensitive)
        - "cards declined" OR "cards have been declined" OR "cards has been declined" (case-insensitive)

        Applies to both individual and corporate roaming emails.

        Args:
            text: Cleaned email body text.

        Returns:
            True if email matches exclusion pattern, False otherwise.
        """
        if not text:
            return False

        text_lower = text.lower()

        has_roaming = "roaming" in text_lower
        has_unbilled_usage = "unbilled usage" in text_lower
        has_declined_cards = (
            "cards declined" in text_lower
            or "cards have been declined" in text_lower
            or "cards has been declined" in text_lower
        )

        return has_roaming and has_unbilled_usage and has_declined_cards

    def is_enhancement_report_exclusion(self, text: str) -> bool:
        """
        Check if email is a credit-limit enhancement report.

        Exclusion criteria:
        - "credit_limit_enhancement_report" (case-insensitive)

        These are automated reports about existing enhancements, not new requests.

        Args:
            text: Cleaned email body text.

        Returns:
            True if email is an enhancement report, False otherwise.
        """
        if not text:
            return False
        return "credit_limit_enhancement_report" in text.lower()

    def is_credit_note_waiver_exclusion(self, text: str, subject: str = "") -> bool:
        """
        Check if email is a Workflow Credit Note Waiver / Complaint Management adjustment email.

        These adjustment/waiver approval notifications must not have MSISDNs extracted.
        """
        combined = f"{subject or ''} {text or ''}".lower()
        if not combined.strip():
            return False
        if "credit note waiver" in combined or "workflow credit note" in combined:
            return True
        if "complaint management team" in combined and (
            "waiver" in combined or "credit note" in combined
        ):
            return True
        return False

    def is_credit_limit_inbox_email(self, text: str, subject: str = "") -> bool:
        """
        Determine whether an email found directly in Outlook Inbox is a Credit Limit request.
        """
        if self.is_roaming_unbilled_exclusion(text):
            return False
        if self.is_enhancement_report_exclusion(text):
            return False
        if self.is_credit_note_waiver_exclusion(text, subject):
            return False

        combined = f"{subject or ''} {text or ''}".lower()
        for old, new in (
            ("creadit", "credit"),
            ("requst", "request"),
            ("adjsut", "adjust"),
            ("recude", "reduce"),
        ):
            combined = combined.replace(old, new)

        credit_limit_keywords = (
            "credit limit",
            "credit_limit",
            "credit limits",
            "zero credit",
            "zero limit",
            "initial credit",
            "initial limit",
            "limit set zero",
            "limit zero",
            "remove credit",
            "adjust credit",
            "reduce credit",
            "recredit",
            "cl zero",
            "cl-0",
            "cl 0",
            "new credit limit",
            "credit limit amount",
        )
        if any(kw in combined for kw in credit_limit_keywords):
            return True

        if re.search(r"(?<!\$)\b200\s*(?:tk|taka|bdt)\b|\b(?:tk|taka|bdt)\.?\s*200\b", combined):
            if any(w in combined for w in ("limit", "credit", "add", "adjust", "roaming")):
                return True

        return False

    def get_last_cleaning_parts(self) -> tuple[str, str]:
        """
        Get the current message and removed content from the last clean() call.

        Only available when debug=True.

        Returns:
            Tuple of (current_message, removed_content).
        """
        return self._last_current_message, self._last_removed_content

