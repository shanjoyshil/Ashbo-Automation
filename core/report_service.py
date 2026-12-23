"""
Report Engine Service Helpers.

Encapsulates source-slot file resolution and Rules Studio authentication/rate-limiting
so web/routes/reports_engine.py remains focused on HTTP routing.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from werkzeug.security import generate_password_hash

from core.config import DATA_DIR
from core.rule_engine import get_rule_source_slots
from core.source_files import SourceFileManager
from core.storage import atomic_write_json

ADMIN_CONFIG_FILE = DATA_DIR / "admin_config.json"
DEFAULT_ADMIN_PWD = os.environ.get("RULES_STUDIO_DEFAULT_PASSWORD", "admin123")

_LOGIN_RATE_LOCK = threading.Lock()
_FAILED_LOGINS: Dict[str, List[float]] = {}
_MAX_FAILED_LOGINS = 5
_LOGIN_WINDOW_SECONDS = 300


def resolve_slot_files(source_manager: SourceFileManager, slot_key: str) -> List[Path]:
    """Resolve all uploaded file paths for slot, allowing interchangeability for prebar / skytech."""
    paths = source_manager.get_file_paths(slot_key)
    if not paths:
        if slot_key == "prebar":
            paths = source_manager.get_file_paths("prebar_skytech")
        elif slot_key == "prebar_skytech":
            paths = source_manager.get_file_paths("prebar")
    return [f for f in paths if f and f.exists()]


def resolve_rule_files(source_manager: SourceFileManager, rule_or_slots) -> List[Path]:
    """Resolve deduplicated uploaded file paths across all configured source slots of a rule."""
    if isinstance(rule_or_slots, dict):
        slots = get_rule_source_slots(rule_or_slots)
    elif isinstance(rule_or_slots, (list, tuple)):
        slots = get_rule_source_slots({"source_slots": list(rule_or_slots)})
    else:
        slots = get_rule_source_slots({"source_slot": str(rule_or_slots or "")})

    resolved: List[Path] = []
    seen = set()
    for sk in slots:
        for p in resolve_slot_files(source_manager, sk):
            key = str(p.resolve()) if p.exists() else str(p)
            if key not in seen:
                seen.add(key)
                resolved.append(p)
    return resolved


def resolve_rule_files_by_slot(source_manager: SourceFileManager, rule_or_slots) -> Dict[str, List[Path]]:
    """Resolve uploaded file paths grouped by source slot key."""
    if isinstance(rule_or_slots, dict):
        slots = get_rule_source_slots(rule_or_slots)
    elif isinstance(rule_or_slots, (list, tuple)):
        slots = get_rule_source_slots({"source_slots": list(rule_or_slots)})
    else:
        slots = get_rule_source_slots({"source_slot": str(rule_or_slots or "")})

    return {sk: resolve_slot_files(source_manager, sk) for sk in slots}


def is_rate_limited(client_ip: str) -> bool:
    now = time.monotonic()
    with _LOGIN_RATE_LOCK:
        attempts = [t for t in _FAILED_LOGINS.get(client_ip, []) if now - t < _LOGIN_WINDOW_SECONDS]
        _FAILED_LOGINS[client_ip] = attempts
        return len(attempts) >= _MAX_FAILED_LOGINS


def record_failed_login(client_ip: str) -> None:
    now = time.monotonic()
    with _LOGIN_RATE_LOCK:
        attempts = [t for t in _FAILED_LOGINS.get(client_ip, []) if now - t < _LOGIN_WINDOW_SECONDS]
        attempts.append(now)
        _FAILED_LOGINS[client_ip] = attempts


def clear_failed_logins(client_ip: str) -> None:
    with _LOGIN_RATE_LOCK:
        _FAILED_LOGINS.pop(client_ip, None)


def get_admin_password_hash() -> str:
    """Retrieve administrator password hash for Rules Studio access."""
    if ADMIN_CONFIG_FILE.exists():
        try:
            with open(ADMIN_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return str(data.get("rules_studio_password_hash") or data.get("rules_studio_password") or "")
        except Exception:
            pass
    return ""


def set_admin_password(new_pwd: str) -> None:
    """Update administrator password with secure PBKDF2/scrypt salted hash."""
    ADMIN_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    pwd_hash = generate_password_hash(new_pwd)
    atomic_write_json(ADMIN_CONFIG_FILE, {"rules_studio_password_hash": pwd_hash}, indent=2)
