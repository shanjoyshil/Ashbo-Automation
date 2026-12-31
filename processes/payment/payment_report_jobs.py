"""Thread-safe in-process status store for Payment Report jobs."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any

_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_JOB_TTL_SECONDS = 24 * 60 * 60


def create_payment_report_job() -> dict[str, Any]:
    now = time.time()
    job_id = str(uuid.uuid4())
    job = {
        "job_id": job_id,
        "status": "queued",
        "stage": "queued",
        "message": "Waiting to connect to Outlook Desktop…",
        "progress": 0,
        "created_at": now,
        "updated_at": now,
        "email_count": 0,
        "attachment_count": 0,
        "report_rows": 0,
        "filename": "",
        "error": "",
    }
    with _jobs_lock:
        for old_id, old_job in list(_jobs.items()):
            if now - old_job.get("updated_at", now) > _JOB_TTL_SECONDS:
                _jobs.pop(old_id, None)
        _jobs[job_id] = job
    return dict(job)


def update_payment_report_job(job_id: str, **updates) -> dict[str, Any] | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        job.update(updates)
        job["updated_at"] = time.time()
        return dict(job)


def get_payment_report_job(job_id: str) -> dict[str, Any] | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None
