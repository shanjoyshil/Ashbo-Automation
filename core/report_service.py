"""
Report Engine Service Helpers.

Encapsulates source-slot file resolution so web/routes/reports_engine.py stays
focused on HTTP routing. Rules Studio no longer uses a separate password
system; access is controlled centrally by the local-only + same-origin guards
in web/app.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from core.rule_engine import get_rule_source_slots
from core.source_files import SourceFileManager


def resolve_slot_files(source_manager: SourceFileManager, slot_key: str) -> List[Path]:
    """Resolve all uploaded file paths for slot, allowing interchangeability for prebar / skytec."""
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
