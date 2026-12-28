"""
SQLite (WAL Mode) Persistent Job & Cache Store.

Ensures background job progress and report run caches survive server restarts
while supporting safe concurrent reads/writes across Waitress worker threads.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from core.config import DATA_DIR

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = DATA_DIR / "portal_state.db"
DEFAULT_TTL_SECONDS = 48 * 3600  # 48 hours

_WRITE_LOCK = threading.Lock()
_INITIALIZED_PATHS: set[str] = set()


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def _ensure_schema(db_path: Path) -> None:
    key = str(db_path.resolve())
    if key in _INITIALIZED_PATHS:
        return
    with _WRITE_LOCK:
        if key in _INITIALIZED_PATHS:
            return
        with _connect(db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT NOT NULL,
                    job_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (job_type, job_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cached_runs (
                    namespace TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (namespace, run_id)
                )
                """
            )
            conn.commit()
        _INITIALIZED_PATHS.add(key)


def save_job(
    job_type: str,
    job_id: str,
    payload: Dict[str, Any],
    *,
    status: Optional[str] = None,
    db_path: Path = DEFAULT_DB_PATH,
) -> None:
    """Insert or update a background job state in SQLite."""
    _ensure_schema(db_path)
    now = time.time()
    effective_status = str(status or payload.get("status") or "running")
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    with _WRITE_LOCK:
        with _connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO jobs (job_id, job_type, status, payload_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_type, job_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (job_id, job_type, effective_status, serialized, now, now),
            )
            conn.commit()


def load_job(
    job_type: str,
    job_id: str,
    *,
    db_path: Path = DEFAULT_DB_PATH,
) -> Optional[Dict[str, Any]]:
    """Load a persisted job payload from SQLite."""
    _ensure_schema(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload_json FROM jobs WHERE job_type = ? AND job_id = ?",
            (job_type, job_id),
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None


def delete_job(
    job_type: str,
    job_id: str,
    *,
    db_path: Path = DEFAULT_DB_PATH,
) -> None:
    """Remove a job from SQLite."""
    _ensure_schema(db_path)
    with _WRITE_LOCK:
        with _connect(db_path) as conn:
            conn.execute(
                "DELETE FROM jobs WHERE job_type = ? AND job_id = ?",
                (job_type, job_id),
            )
            conn.commit()


def save_cached_run(
    namespace: str,
    run_id: str,
    payload: Dict[str, Any],
    *,
    db_path: Path = DEFAULT_DB_PATH,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> None:
    """Persist a completed run payload in SQLite and prune expired rows."""
    _ensure_schema(db_path)
    now = time.time()
    cutoff = now - ttl_seconds
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    with _WRITE_LOCK:
        with _connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO cached_runs (namespace, run_id, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(namespace, run_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at
                """,
                (namespace, run_id, serialized, now),
            )
            conn.execute("DELETE FROM cached_runs WHERE created_at < ?", (cutoff,))
            conn.execute("DELETE FROM jobs WHERE updated_at < ?", (cutoff,))
            conn.commit()


def load_cached_run(
    namespace: str,
    run_id: str,
    *,
    db_path: Path = DEFAULT_DB_PATH,
) -> Optional[Dict[str, Any]]:
    """Load a cached run payload from SQLite."""
    _ensure_schema(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload_json FROM cached_runs WHERE namespace = ? AND run_id = ?",
            (namespace, run_id),
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None
