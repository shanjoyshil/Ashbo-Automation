"""
Infrastructure Outlook Models.

Data models for Outlook COM integration.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class Email:
    """
    Represents an Outlook email message.
    """
    entry_id: str
    subject: str
    sender: str
    sender_email: str
    received_time: datetime
    body: str
    html_body: Optional[str] = None

    @property
    def is_mail_item(self) -> bool:
        """All items in this model are mail items."""
        return True
