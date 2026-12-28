"""
Progress tracker for Credit Limit module.

Provides a simple in-memory progress store for tracking
Credit Limit processing jobs in real-time.
"""

import logging
import threading
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from core.job_store import delete_job as db_delete_job, load_job as db_load_job, save_job as db_save_job
from .models import ProgressState, ProcessingStage, ProcessingStatus

logger = logging.getLogger(__name__)

# Thread-safe in-memory progress store
_progress_store: Dict[str, ProgressState] = {}
_lock = threading.Lock()


def create_job(total_emails: int = 0) -> ProgressState:
    """
    Create a new Credit Limit processing job.

    Args:
        total_emails: Estimated or known total email count.

    Returns:
        New ProgressState with a unique job ID.
    """
    job_id = str(uuid.uuid4())
    state = ProgressState(
        job_id=job_id,
        status=ProcessingStatus.PENDING,
        stage=ProcessingStage.CONNECTING_OUTLOOK,
        stage_message="Connecting to Outlook...",
        total_emails=total_emails,
        processed_emails=0,
    )
    with _lock:
        _progress_store[job_id] = state
    try:
        db_save_job("credit_limit", job_id, state.to_dict(), status=state.status.value)
    except Exception as exc:
        logger.warning(f"[CL-Progress] Failed to persist job {job_id}: {exc}")
    logger.info(f"[CL-Progress] Created job {job_id}")
    return state


def _state_from_dict(data: dict) -> ProgressState:
    status_val = data.get("status", "pending")
    stage_val = data.get("stage")
    return ProgressState(
        job_id=data["job_id"],
        status=ProcessingStatus(status_val),
        stage=ProcessingStage(stage_val) if stage_val else None,
        stage_message=data.get("stage_message"),
        total_emails=int(data.get("total_emails") or 0),
        processed_emails=int(data.get("processed_emails") or 0),
        total_numbers=int(data.get("total_numbers") or 0),
        unique_numbers=int(data.get("unique_numbers") or 0),
        output_path=data.get("output_path"),
        filename=data.get("filename"),
        error=data.get("error"),
        tk200_emails=list(data.get("tk200_emails") or []),
        unmatched_emails=list(data.get("unmatched_emails") or []),
    )


def get_progress(job_id: str) -> Optional[ProgressState]:
    """
    Get the current progress state for a job.

    Args:
        job_id: Unique job identifier.

    Returns:
        ProgressState or None if job not found.
    """
    with _lock:
        state = _progress_store.get(job_id)
        if state is not None:
            return state
    try:
        persisted = db_load_job("credit_limit", job_id)
        if persisted:
            restored = _state_from_dict(persisted)
            with _lock:
                _progress_store[job_id] = restored
            return restored
    except Exception as exc:
        logger.warning(f"[CL-Progress] Failed to load persisted job {job_id}: {exc}")
    return None


def update_stage(job_id: str, stage: ProcessingStage, message: str) -> None:
    """
    Update the current processing stage.

    Args:
        job_id: Unique job identifier.
        stage: New processing stage.
        message: Human-readable stage message.
    """
    with _lock:
        state = _progress_store.get(job_id)
        if state:
            state.stage = stage
            state.stage_message = message
            state.status = ProcessingStatus.RUNNING
            logger.info(f"[CL-Progress] Job {job_id}: {stage.value} - {message}")


def mark_completed(
    job_id: str,
    output_path: str,
    filename: str,
    total_emails: int = 0,
    processed_emails: int = 0,
    total_numbers: int = 0,
    unique_numbers: int = 0,
    tk200_emails: Optional[List[dict]] = None,
    unmatched_emails: Optional[List[dict]] = None,
) -> None:
    """
    Mark a job as completed with output file info.

    Args:
        job_id: Unique job identifier.
        output_path: Full path to the generated Excel file.
        filename: Name of the generated Excel file.
        total_emails: Total emails found.
        processed_emails: Emails that were processed.
        total_numbers: Total MSISDN numbers found.
        unique_numbers: Unique MSISDN numbers after deduplication.
        tk200_emails: Emails requesting 200 TK credit limit add/adjustment.
    """
    with _lock:
        state = _progress_store.get(job_id)
        if state:
            state.status = ProcessingStatus.COMPLETED
            state.stage = ProcessingStage.COMPLETED
            state.stage_message = "Completed!"
            state.output_path = output_path
            state.filename = filename
            state.total_emails = total_emails
            state.processed_emails = processed_emails
            state.total_numbers = total_numbers
            state.unique_numbers = unique_numbers
            state.tk200_emails = list(tk200_emails or [])
            state.unmatched_emails = list(unmatched_emails or [])
            snapshot = state.to_dict()
            logger.info(
                f"[CL-Progress] Job {job_id} completed: "
                f"{unique_numbers} unique MSISDNs in {filename}"
            )
        else:
            snapshot = None
    if snapshot:
        try:
            db_save_job("credit_limit", job_id, snapshot, status=ProcessingStatus.COMPLETED.value)
        except Exception as exc:
            logger.warning(f"[CL-Progress] Failed to persist completion for {job_id}: {exc}")


def mark_error(job_id: str, error: str) -> None:
    """
    Mark a job as failed with an error message.

    Args:
        job_id: Unique job identifier.
        error: Error message.
    """
    with _lock:
        state = _progress_store.get(job_id)
        if state:
            state.status = ProcessingStatus.ERROR
            state.stage = ProcessingStage.ERROR
            state.stage_message = "Error occurred"
            state.error = error
            snapshot = state.to_dict()
            logger.error(f"[CL-Progress] Job {job_id} failed: {error}")
        else:
            snapshot = None
    if snapshot:
        try:
            db_save_job("credit_limit", job_id, snapshot, status=ProcessingStatus.ERROR.value)
        except Exception as exc:
            logger.warning(f"[CL-Progress] Failed to persist error for {job_id}: {exc}")


def cleanup_job(job_id: str) -> None:
    """
    Remove a job from the progress store.

    Args:
        job_id: Unique job identifier.
    """
    with _lock:
        _progress_store.pop(job_id, None)
    try:
        db_delete_job("credit_limit", job_id)
    except Exception:
        pass


def get_active_jobs() -> int:
    """
    Get the number of currently running jobs.

    Returns:
        Number of jobs with RUNNING status.
    """
    with _lock:
        return sum(
            1 for state in _progress_store.values()
            if state.status == ProcessingStatus.RUNNING
        )
