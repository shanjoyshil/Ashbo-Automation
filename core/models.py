"""
Data models for the Credit Limit Processing System.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class Email:
    """
    Represents a single Outlook email message.

    Attributes:
        entry_id: Unique Outlook EntryID for the email.
        subject: Email subject line.
        body: Plain text body content.
        html_body: HTML body content (if available).
        sender_email: Extracted sender email address.
        received_time: Timestamp when email was received.
    """

    entry_id: str
    subject: str
    body: str
    sender_email: str
    received_time: Optional[datetime] = None
    html_body: Optional[str] = None
    attachment_count: int = 0
    folder_name: str = ""

    @property
    def is_mail_item(self) -> bool:
        """Check if this is a MailItem (class 43)."""
        return True

    @property
    def has_body(self) -> bool:
        """Check if email has any body content."""
        return bool(self.body or self.html_body)

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "entry_id": self.entry_id,
            "subject": self.subject,
            "body": self.body,
            "html_body": self.html_body,
            "sender_email": self.sender_email,
            "received_time": self.received_time.isoformat() if self.received_time else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Email":
        """
        Create Email from dictionary.

        Args:
            data: Dictionary with email data.

        Returns:
            Email instance.
        """
        received_time = data.get("received_time")
        if isinstance(received_time, str):
            received_time = datetime.fromisoformat(received_time)

        return cls(
            entry_id=data.get("entry_id", ""),
            subject=data.get("subject", ""),
            body=data.get("body", ""),
            html_body=data.get("html_body"),
            sender_email=data.get("sender_email", ""),
            received_time=received_time,
        )


@dataclass
class MsisdnRow:
    """
    Represents one row in the Excel output.

    One email may produce multiple rows if it contains multiple MSISDNs.
    """

    entry_id: str
    msisdn: str
    received_time: Optional[datetime]
    sender: str
    subject: str

    def to_dict(self) -> dict:
        """Convert to dictionary for Excel export."""
        return {
            "EntryID": self.entry_id,
            "MSISDN": self.msisdn,
            "Received Time": self.received_time.isoformat() if self.received_time else None,
            "Sender": self.sender,
            "Subject": self.subject,
        }
