"""
Immutable Audit Trail Module.

Records security- and operations-critical actions (rule changes, database uploads,
payment batch exports, admin logins) to both:
  1. Append-only JSON Lines log (`logs/audit.jsonl`)
  2. SQLite WAL table (`audit_log` in `data/portal_state.db`)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import DATA_DIR, LOGS_DIR
from core.security import SensitiveDataFilter

logger = logging.getLogger(__name__)

DEFAULT_AUDIT_JSONL = LOGS_DIR / "audit.jsonl"
DEFAULT_AUDIT_DB = DATA_DIR / "portal_state.db"

_AUDIT_LOCK = threading.Lock()
_SCHEMA_READY: set[str] = set()


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def _ensure_table(db_path: Path) -> None:
    key = str(db_path.resolve())
    if key in _SCHEMA_READY:
        return
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                actor_ip TEXT NOT NULL,
                category TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                status TEXT NOT NULL,
                details_json TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(id DESC)")
        conn.commit()
    _SCHEMA_READY.add(key)


def _resolve_actor_ip(explicit_ip: Optional[str] = None) -> str:
    if explicit_ip:
        return str(explicit_ip)
    try:
        from flask import has_request_context, request
        if has_request_context():
            return str(request.remote_addr or "unknown")
    except Exception:
        pass
    return "system"


def record_audit_event(
    action: str,
    category: str,
    target: str = "",
    status: str = "success",
    details: Optional[Dict[str, Any]] = None,
    *,
    actor_ip: Optional[str] = None,
    jsonl_path: Path = DEFAULT_AUDIT_JSONL,
    db_path: Path = DEFAULT_AUDIT_DB,
) -> Dict[str, Any]:
    """Append an immutable audit record to both audit.jsonl and SQLite audit_log."""
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    safe_target = SensitiveDataFilter.sanitize_string(str(target or ""))
    safe_details_str = SensitiveDataFilter.sanitize_string(
        json.dumps(details or {}, ensure_ascii=False, default=str)
    )
    entry = {
        "timestamp": ts,
        "actor_ip": _resolve_actor_ip(actor_ip),
        "category": str(category or "general"),
        "action": str(action or "unknown"),
        "target": safe_target,
        "status": str(status or "success"),
        "details": json.loads(safe_details_str),
    }

    with _AUDIT_LOCK:
        try:
            jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with open(jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as exc:
            logger.warning(f"Failed to append audit JSONL: {exc}")

        try:
            _ensure_table(db_path)
            with _connect(db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO audit_log (timestamp, actor_ip, category, action, target, status, details_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry["timestamp"],
                        entry["actor_ip"],
                        entry["category"],
                        entry["action"],
                        entry["target"],
                        entry["status"],
                        safe_details_str,
                    ),
                )
                conn.commit()
        except Exception as exc:
            logger.warning(f"Failed to insert SQLite audit_log: {exc}")

    return entry


def get_recent_audit_logs(
    limit: int = 100,
    category: Optional[str] = None,
    *,
    db_path: Path = DEFAULT_AUDIT_DB,
) -> List[Dict[str, Any]]:
    """Query recent audit events (newest first)."""
    capped = max(1, min(int(limit or 100), 500))
    with _AUDIT_LOCK:
        _ensure_table(db_path)
        with _connect(db_path) as conn:
            if category:
                rows = conn.execute(
                    """
                    SELECT id, timestamp, actor_ip, category, action, target, status, details_json
                    FROM audit_log
                    WHERE category = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (category, capped),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, timestamp, actor_ip, category, action, target, status, details_json
                    FROM audit_log
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (capped,),
                ).fetchall()

    results: List[Dict[str, Any]] = []
    for row in rows:
        try:
            details_obj = json.loads(row[7]) if row[7] else {}
        except Exception:
            details_obj = {}
        results.append(
            {
                "id": row[0],
                "timestamp": row[1],
                "actor_ip": row[2],
                "category": row[3],
                "action": row[4],
                "target": row[5],
                "status": row[6],
                "details": details_obj,
            }
        )
    return results
