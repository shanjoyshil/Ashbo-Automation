"""
Payment Rules version history, import/export bundles, and diff preview helpers.

History snapshots are stored next to the active payment_rules.json file so that
test isolation (monkeypatching PAYMENT_RULES_FILE) automatically isolates the
history store as well.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.storage import atomic_write_json, read_json_safe

logger = logging.getLogger(__name__)

EXPORT_FORMAT = "payment-rules-bundle"
EXPORT_SCHEMA_VERSION = 1
HISTORY_LIMIT = 50
_VERSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,80}$")
_HISTORY_LOCK = threading.RLock()

KNOWN_RULE_SECTIONS: Tuple[str, ...] = (
    "column_mappings",
    "msisdn_rules",
    "date_rules",
    "format_rules",
    "processing_rules",
    "operation_rules",
    "vlookup_table",
    "conditional_rules",
)

SECTION_LABELS: Dict[str, str] = {
    "column_mappings": "Column aliases",
    "msisdn_rules": "MSISDN rules",
    "date_rules": "Date / generation rules",
    "format_rules": "Format rules",
    "processing_rules": "Processing rules",
    "operation_rules": "Operation rules",
    "vlookup_table": "VLOOKUP table",
    "conditional_rules": "Conditional rules",
}

FIELD_LABELS: Dict[str, str] = {
    "remarks_formula": "Remarks formula",
    "reason_code_formula": "Reason code formula",
    "check_number": "Check number",
    "card_type": "Card type",
    "column_field_map": "Column sources",
    "filters": "IF conditions",
    "filters_logic": "IF match logic",
    "operation_type": "Operation type",
    "is_active": "Active",
    "title": "Title",
    "description": "Description",
    "actions": "THEN formulas",
    "auto_prefix_880": "Auto prefix 880",
    "strip_decimal_floats": "Strip decimal floats",
    "target_length": "Target MSISDN length",
    "prefix": "MSISDN prefix",
    "date_source": "Date source",
    "date_format": "Date format",
    "payment_method_code": "Payment method code",
    "ftr_check_number": "FTR check number",
    "default_account_type": "Default account type",
    "skip_zero_amount": "Skip zero amount rows",
    "amount_decimal_places": "Amount decimal places",
    "require_valid_msisdn": "Require valid MSISDN",
    "omit_total_row": "Omit total row",
}


# ---------------------------------------------------------------------------
# Paths / JSON helpers
# ---------------------------------------------------------------------------

def get_rules_file() -> Path:
    """Return the currently active payment rules file (honours monkeypatches)."""
    from processes.payment import breakdown_processor

    return Path(breakdown_processor.PAYMENT_RULES_FILE)


def get_history_dir() -> Path:
    """Directory holding version index + snapshot JSON files."""
    return get_rules_file().parent / "payment_rules_history"


def _history_index_path() -> Path:
    return get_history_dir() / "index.json"


def _snapshot_path(version_id: str) -> Path:
    return get_history_dir() / f"{version_id}.json"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _json_clone(value: Any) -> Any:
    """Deep-copy through JSON so snapshots are detached and serializable."""
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def rules_fingerprint(rules: Any) -> str:
    """Stable SHA-256 fingerprint of a rules dictionary."""
    canonical = json.dumps(
        rules if rules is not None else {},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def summarize_rules(rules: Any) -> Dict[str, Any]:
    """Compact statistics used by history entries, export bundles, and the UI."""
    data = rules if isinstance(rules, dict) else {}
    op_rules = data.get("operation_rules")
    op_rules = op_rules if isinstance(op_rules, dict) else {}
    conditional = data.get("conditional_rules")
    conditional = conditional if isinstance(conditional, list) else []
    vlookup = data.get("vlookup_table")
    vlookup = vlookup if isinstance(vlookup, dict) else {}
    mapped_columns = 0
    for op_data in op_rules.values():
        if isinstance(op_data, dict) and isinstance(op_data.get("column_field_map"), dict):
            mapped_columns += len(op_data["column_field_map"])
    active_conditional = sum(
        1 for rule in conditional if isinstance(rule, dict) and rule.get("is_active", True) is not False
    )
    operation_types = sorted(str(key).upper() for key in op_rules.keys())
    return {
        "operations": len(op_rules),
        "operation_types": operation_types,
        "mapped_columns": mapped_columns,
        "conditional_rules": len(conditional),
        "active_conditional_rules": active_conditional,
        "vlookup_rows": len(vlookup),
    }


def _auto_summary(action: str, stats: Dict[str, Any]) -> str:
    verb = {
        "save": "Saved",
        "reset": "Reset to factory defaults",
        "import": "Imported rules bundle",
        "restore": "Restored version",
    }.get(str(action or "save").lower(), "Saved")
    return (
        f"{verb}: {stats.get('operations', 0)} operations, "
        f"{stats.get('conditional_rules', 0)} conditional rules, "
        f"{stats.get('mapped_columns', 0)} mapped columns"
    )


# ---------------------------------------------------------------------------
# Version history storage
# ---------------------------------------------------------------------------

def _read_index() -> List[Dict[str, Any]]:
    raw = read_json_safe(_history_index_path(), default=[])
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict) and item.get("id")]


def _write_index(index: List[Dict[str, Any]]) -> None:
    atomic_write_json(_history_index_path(), index, indent=2)


def _public_meta(entry: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "id",
        "created_at",
        "action",
        "source",
        "summary",
        "stats",
        "fingerprint",
        "rules_file",
    )
    meta = {key: copy.deepcopy(entry.get(key)) for key in keys if key in entry}
    meta["stats"] = meta.get("stats") if isinstance(meta.get("stats"), dict) else {}
    return meta


def record_rules_version(
    rules: Dict[str, Any],
    *,
    action: str = "save",
    summary: Optional[str] = None,
    source: str = "studio",
    created_at: Optional[str] = None,
    force: bool = False,
) -> Optional[Dict[str, Any]]:
    """Persist a snapshot of ``rules`` and return its metadata.

    Consecutive identical snapshots are de-duplicated unless ``force`` is True,
    so repeated saves without any changes do not bloat the history list.
    """
    if not isinstance(rules, dict):
        return None
    rules_copy = _json_clone(rules)
    fingerprint = rules_fingerprint(rules_copy)
    stats = summarize_rules(rules_copy)
    clean_action = str(action or "save").strip().lower() or "save"
    clean_source = str(source or "studio").strip() or "studio"

    with _HISTORY_LOCK:
        index = _read_index()
        if not force and index:
            latest = index[0]
            if latest.get("fingerprint") == fingerprint:
                existing = _public_meta(latest)
                existing["deduplicated"] = True
                return existing

        created = created_at or _utc_now_iso()
        stamp = re.sub(r"[^0-9A-Za-z]", "", created)[:18]
        version_id = f"v{stamp}_{uuid.uuid4().hex[:6]}"
        meta = {
            "id": version_id,
            "created_at": created,
            "action": clean_action,
            "source": clean_source,
            "summary": str(summary or "").strip() or _auto_summary(clean_action, stats),
            "stats": stats,
            "fingerprint": fingerprint,
            "rules_file": get_rules_file().name,
        }
        snapshot = dict(meta)
        snapshot["rules"] = rules_copy

        history_dir = get_history_dir()
        history_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(_snapshot_path(version_id), snapshot, indent=2)

        index = [meta] + index
        removed = index[HISTORY_LIMIT:]
        index = index[:HISTORY_LIMIT]
        for old in removed:
            old_id = str(old.get("id") or "")
            if old_id and _VERSION_ID_RE.match(old_id):
                try:
                    _snapshot_path(old_id).unlink(missing_ok=True)
                except OSError:
                    pass
        _write_index(index)
        return _public_meta(meta)


def list_rules_versions() -> List[Dict[str, Any]]:
    """Return version metadata newest-first."""
    with _HISTORY_LOCK:
        index = _read_index()
    return [_public_meta(item) for item in index]


def get_rules_version(version_id: str) -> Optional[Dict[str, Any]]:
    """Return full snapshot (metadata + ``rules``) for ``version_id``."""
    vid = str(version_id or "").strip()
    if not _VERSION_ID_RE.match(vid):
        return None
    with _HISTORY_LOCK:
        data = read_json_safe(_snapshot_path(vid), default=None)
    if not isinstance(data, dict):
        return None
    if str(data.get("id") or "") != vid:
        data["id"] = vid
    if not isinstance(data.get("rules"), dict):
        return None
    if not isinstance(data.get("stats"), dict):
        data["stats"] = summarize_rules(data.get("rules"))
    return data


def delete_rules_version(version_id: str) -> bool:
    """Remove one snapshot from history. Returns True when a version was removed."""
    vid = str(version_id or "").strip()
    if not _VERSION_ID_RE.match(vid):
        return False
    with _HISTORY_LOCK:
        index = _read_index()
        remaining = [item for item in index if item.get("id") != vid]
        if len(remaining) == len(index):
            return False
        _write_index(remaining)
        try:
            _snapshot_path(vid).unlink(missing_ok=True)
        except OSError:
            pass
        return True


# ---------------------------------------------------------------------------
# Export / import bundles
# ---------------------------------------------------------------------------

def build_export_bundle(rules: Dict[str, Any]) -> Dict[str, Any]:
    """Build a self-describing, portable export bundle."""
    rules_copy = _json_clone(rules if isinstance(rules, dict) else {})
    return {
        "format": EXPORT_FORMAT,
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": _utc_now_iso(),
        "source": "Payment Rules Studio",
        "fingerprint": rules_fingerprint(rules_copy),
        "summary": summarize_rules(rules_copy),
        "rules": rules_copy,
    }


def _looks_like_rules(value: Any) -> bool:
    return isinstance(value, dict) and any(key in value for key in KNOWN_RULE_SECTIONS)


def _normalise_import_rules(raw: Any) -> Dict[str, Any]:
    """Validate + lightly normalise a candidate rules dictionary."""
    from processes.payment.breakdown_processor import normalize_column_field_map

    if not isinstance(raw, dict) or not raw:
        raise ValueError("Import bundle is empty or is not a JSON object.")
    if not _looks_like_rules(raw):
        raise ValueError(
            "Import file does not contain Payment Rules sections "
            f"({', '.join(KNOWN_RULE_SECTIONS)})."
        )
    clean = _json_clone(raw)
    dict_sections = (
        "column_mappings",
        "msisdn_rules",
        "date_rules",
        "format_rules",
        "processing_rules",
        "operation_rules",
        "vlookup_table",
    )
    for key in dict_sections:
        if key in clean and not isinstance(clean[key], dict):
            raise ValueError(f"Invalid import: '{key}' must be a JSON object.")
    if "conditional_rules" in clean and not isinstance(clean["conditional_rules"], list):
        raise ValueError("Invalid import: 'conditional_rules' must be a JSON array.")
    for rule in clean.get("conditional_rules") or []:
        if not isinstance(rule, dict):
            raise ValueError("Invalid import: every conditional rule must be a JSON object.")
    op_rules = clean.get("operation_rules")
    if isinstance(op_rules, dict):
        for op_key, op_data in list(op_rules.items()):
            if not isinstance(op_data, dict):
                raise ValueError(f"Invalid import: operation '{op_key}' must be a JSON object.")
            if "column_field_map" in op_data:
                op_data["column_field_map"] = normalize_column_field_map(op_data.get("column_field_map"))
    mappings = clean.get("column_mappings")
    if isinstance(mappings, dict):
        for key, value in list(mappings.items()):
            if isinstance(value, list):
                mappings[key] = [str(item).strip() for item in value if str(item).strip()]
            elif value is not None:
                raise ValueError(f"Invalid import: column_mappings.{key} must be an array.")
    vlookup = clean.get("vlookup_table")
    if isinstance(vlookup, dict):
        clean["vlookup_table"] = {str(k).strip(): v for k, v in vlookup.items() if str(k).strip()}
    return clean


def extract_import_bundle(payload: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Extract rules from an export bundle or raw rules payload.

    Returns ``(rules, bundle_meta)``.
    """
    candidate = payload
    meta: Dict[str, Any] = {}
    if isinstance(candidate, dict):
        for nested_key in ("bundle", "payload", "export"):
            nested = candidate.get(nested_key)
            if isinstance(nested, dict) and ("rules" in nested or _looks_like_rules(nested)):
                candidate = nested
                break
        if isinstance(candidate, dict) and isinstance(candidate.get("rules"), dict) and (
            _looks_like_rules(candidate["rules"])
        ):
            meta = {
                "format": candidate.get("format") or "",
                "schema_version": candidate.get("schema_version"),
                "exported_at": candidate.get("exported_at") or "",
                "fingerprint": candidate.get("fingerprint") or "",
            }
            candidate = candidate["rules"]
    rules = _normalise_import_rules(candidate)
    if meta.get("format") and meta["format"] != EXPORT_FORMAT:
        logger.warning("Importing payment rules from unknown bundle format: %s", meta["format"])
    if meta.get("schema_version") not in (None, EXPORT_SCHEMA_VERSION):
        logger.warning("Importing payment rules from schema version: %s", meta.get("schema_version"))
    metadata = {
        "format": meta.get("format") or "raw-rules",
        "schema_version": meta.get("schema_version", EXPORT_SCHEMA_VERSION),
        "exported_at": meta.get("exported_at") or "",
        "fingerprint": rules_fingerprint(rules),
    }
    return rules, metadata


# ---------------------------------------------------------------------------
# Diff engine
# ---------------------------------------------------------------------------

def _humanize_key(key: str) -> str:
    text = str(key or "").replace("_", " ").strip()
    if not text:
        return ""
    return text[0].upper() + text[1:]


def _field_label(path_parts: Tuple[str, ...]) -> str:
    if not path_parts:
        return ""
    last = str(path_parts[-1])
    if last in FIELD_LABELS:
        return FIELD_LABELS[last]
    if len(path_parts) >= 2 and path_parts[-2] in FIELD_LABELS:
        return f"{FIELD_LABELS[path_parts[-2]]}: {last}"
    return _humanize_key(last)


def _flatten_for_diff(
    value: Any,
    path: Tuple[str, ...],
    section: str,
    out: Dict[str, Dict[str, Any]],
) -> None:
    """Flatten nested dictionaries (and id-keyed rule lists) into leaf paths."""
    if isinstance(value, dict):
        if not value:
            return
        is_root = not path
        for key, child in value.items():
            child_key = str(key)
            child_section = child_key if is_root else section
            _flatten_for_diff(child, path + (child_key,), child_section, out)
        return
    if isinstance(value, list) and path and path[-1] == "conditional_rules":
        # Conditional rules are diffed per rule id (falling back to index).
        for idx, item in enumerate(value):
            if isinstance(item, dict):
                rule_key = str(item.get("id") or item.get("title") or f"rule_{idx + 1}")
                _flatten_for_diff(item, path + (rule_key,), section, out)
            else:
                out[".".join(path + (str(idx),))] = {
                    "section": section,
                    "path_parts": path + (str(idx),),
                    "value": item,
                }
        return
    if path:
        key = ".".join(path)
        out[key] = {"section": section, "path_parts": path, "value": _json_clone(value)}


def _section_sort_key(section: str) -> Tuple[int, str]:
    try:
        return (KNOWN_RULE_SECTIONS.index(section), "")
    except ValueError:
        return (len(KNOWN_RULE_SECTIONS), section)


def diff_rules(left: Any, right: Any) -> Dict[str, Any]:
    """Return a deterministic, UI-friendly diff from ``left`` rules to ``right`` rules."""
    left_rules = left if isinstance(left, dict) else {}
    right_rules = right if isinstance(right, dict) else {}

    left_flat: Dict[str, Dict[str, Any]] = {}
    right_flat: Dict[str, Dict[str, Any]] = {}
    _flatten_for_diff(left_rules, (), "operation_rules", left_flat)
    _flatten_for_diff(right_rules, (), "operation_rules", right_flat)

    all_paths = list(right_flat.keys()) + [p for p in left_flat.keys() if p not in right_flat]
    all_paths.sort(key=lambda p: (_section_sort_key((right_flat.get(p) or left_flat.get(p))["section"]), p))

    changes: List[Dict[str, Any]] = []
    for path in all_paths:
        in_left = path in left_flat
        in_right = path in right_flat
        left_item = left_flat.get(path)
        right_item = right_flat.get(path)
        item = right_item or left_item or {}
        section = str(item.get("section") or (path.split(".", 1)[0] if path else ""))
        path_parts = tuple(item.get("path_parts") or path.split("."))
        old_value = left_item.get("value") if left_item else None
        new_value = right_item.get("value") if right_item else None
        if in_left and in_right:
            if rules_fingerprint({"v": old_value}) == rules_fingerprint({"v": new_value}):
                continue
            kind = "changed"
        elif in_right:
            kind = "added"
        else:
            kind = "removed"
        operation = ""
        if len(path_parts) >= 2 and path_parts[0] == "operation_rules":
            operation = str(path_parts[1])
        change = {
            "path": path,
            "section": section,
            "section_label": SECTION_LABELS.get(section, _humanize_key(section)),
            "kind": kind,
            "old": old_value,
            "new": new_value,
            "label": _field_label(path_parts),
        }
        if operation:
            change["operation"] = operation
        changes.append(change)

    groups_map: Dict[str, Dict[str, Any]] = {}
    for change in changes:
        key = change["section"]
        if key not in groups_map:
            groups_map[key] = {
                "key": key,
                "label": change["section_label"],
                "changes": [],
                "count": 0,
            }
        groups_map[key]["changes"].append(change)
        groups_map[key]["count"] += 1
    groups = sorted(groups_map.values(), key=lambda g: _section_sort_key(g["key"]))

    counts = {
        "added": sum(1 for c in changes if c["kind"] == "added"),
        "removed": sum(1 for c in changes if c["kind"] == "removed"),
        "changed": sum(1 for c in changes if c["kind"] == "changed"),
    }
    counts["total"] = len(changes)
    return {
        "has_changes": bool(changes),
        "summary": counts,
        "changes": changes,
        "groups": groups,
    }
