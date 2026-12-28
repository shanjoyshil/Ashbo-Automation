"""
Data models for Credit Limit module progress tracking.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class ProcessingStage(str, Enum):
    """Processing stages for Credit Limit jobs."""
    CONNECTING_OUTLOOK = "connecting_outlook"
    READING_EMAILS = "reading_emails"
    PROCESSING_EMAILS = "processing_emails"
    GENERATING_EXCEL = "generating_excel"
    COMPLETED = "completed"
    ERROR = "error"


class ProcessingStatus(str, Enum):
    """Overall processing status."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"


@dataclass
class ProgressState:
    """
    Tracks real-time progress of a Credit Limit processing job.
    """
    job_id: str
    status: ProcessingStatus = ProcessingStatus.PENDING
    stage: Optional[ProcessingStage] = None
    stage_message: Optional[str] = None
    total_emails: int = 0
    processed_emails: int = 0
    total_numbers: int = 0
    unique_numbers: int = 0
    output_path: Optional[str] = None
    filename: Optional[str] = None
    error: Optional[str] = None
    tk200_emails: List[dict] = field(default_factory=list)
    unmatched_emails: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "job_id": self.job_id,
            "status": self.status.value,
            "stage": self.stage.value if self.stage else None,
            "stage_message": self.stage_message,
            "total_emails": self.total_emails,
            "processed_emails": self.processed_emails,
            "total_numbers": self.total_numbers,
            "unique_numbers": self.unique_numbers,
            "output_path": self.output_path,
            "filename": self.filename,
            "error": self.error,
            "tk200_emails": self.tk200_emails,
            "unmatched_emails": self.unmatched_emails,
        }
