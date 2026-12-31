"""
Source Files Repository Manager.

Manages operational incoming files (ZIP, Excel, CSV) for:
1. Prebar Skytech
2. Prebar
3. Credit Limit Enhancement
4. Welcome Call Report
5. Current Balance (Individual, Corporate, Others)
6. Dunning Class (Individual, Corporate, Others)
7. Ageing (Corporate, Non-Corporate)

Supports single-file upload, multi-file bulk upload with smart auto-mapping,
and local directory folder ingestion.
"""

import os
import json
import shutil
import uuid
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from werkzeug.utils import secure_filename

from core.config import DATA_DIR

logger = logging.getLogger(__name__)

SOURCE_FILES_DIR = DATA_DIR / "source_files"
MANIFEST_FILE = SOURCE_FILES_DIR / "manifest.json"
LOCAL_IMPORT_DIR = DATA_DIR / "local_import"
LOCAL_IMPORT_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv", ".zip"}

CUSTOM_SLOTS_FILE = DATA_DIR / "custom_source_slots.json"

# Definitions of all 12 default input slots across 7 report categories
DEFAULT_SOURCE_SLOTS = [
    {
        "key": "prebar_skytech",
        "name": "Prebar Skytech",
        "category": "Prebar",
        "description": "Prebar Skytech source report (ZIP / Excel)",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-file-zipper",
    },
    {
        "key": "prebar",
        "name": "Prebar",
        "category": "Prebar",
        "description": "Standard Prebar extract (ZIP / Excel / CSV)",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-file-lines",
    },
    {
        "key": "credit_limit_enhancement",
        "name": "Credit Limit Enhancement",
        "category": "Enhancement",
        "description": "Credit limit enhancement requests and corporate limits",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-file-invoice-dollar",
    },
    {
        "key": "welcome_call",
        "name": "Welcome Call Report",
        "category": "Customer Operations",
        "description": "Welcome call verification and activation log",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-headset",
    },
    {
        "key": "current_balance_individual",
        "name": "Current Balance — Individual",
        "category": "Current Balance",
        "sub_category": "Individual",
        "description": "Current balance report for individual subscribers",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-user",
    },
    {
        "key": "current_balance_corporate",
        "name": "Current Balance — Corporate",
        "category": "Current Balance",
        "sub_category": "Corporate",
        "description": "Current balance report for corporate accounts",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-building",
    },
    {
        "key": "current_balance_others",
        "name": "Current Balance — Others",
        "category": "Current Balance",
        "sub_category": "Others",
        "description": "Current balance report for other account classes",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-users-rectangle",
    },
    {
        "key": "dunning_class_individual",
        "name": "Dunning Class — Individual",
        "category": "Dunning Class",
        "sub_category": "Individual",
        "description": "Dunning stage classification for individual lines",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-clipboard-user",
    },
    {
        "key": "dunning_class_corporate",
        "name": "Dunning Class — Corporate",
        "category": "Dunning Class",
        "sub_category": "Corporate",
        "description": "Dunning stage classification for corporate lines",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-briefcase",
    },
    {
        "key": "dunning_class_others",
        "name": "Dunning Class — Others",
        "category": "Dunning Class",
        "sub_category": "Others",
        "description": "Dunning classification for other subscriber groups",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-layer-group",
    },
    {
        "key": "ageing_corporate",
        "name": "Ageing — Corporate",
        "category": "Ageing",
        "sub_category": "Corporate",
        "description": "Accounts receivable ageing breakdown for corporate",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-chart-pie",
    },
    {
        "key": "ageing_non_corporate",
        "name": "Ageing — Non-Corporate",
        "category": "Ageing",
        "sub_category": "Non-Corporate",
        "description": "Accounts receivable ageing breakdown for retail / non-corporate",
        "allowed_types": "ZIP, Excel, CSV",
        "icon": "fa-chart-simple",
    },
]


def load_custom_slots() -> List[dict]:
    """Load user-defined custom source slots from JSON storage."""
    if not CUSTOM_SLOTS_FILE.exists():
        return []
    try:
        with open(CUSTOM_SLOTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                for s in data:
                    s["is_custom"] = True
                return data
            return []
    except (json.JSONDecodeError, IOError) as e:
        logger.error(f"Failed to load custom slots: {e}")
        return []


def save_custom_slots(slots: List[dict]) -> None:
    """Save user-defined custom source slots to JSON storage and refresh active list."""
    CUSTOM_SLOTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = CUSTOM_SLOTS_FILE.with_suffix(".tmp")
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(slots, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_file, CUSTOM_SLOTS_FILE)
    _refresh_source_slots()


def get_all_source_slots() -> List[dict]:
    """Return all source slots (built-in defaults + user-created custom slots)."""
    custom = load_custom_slots()
    all_slots = [dict(s) for s in DEFAULT_SOURCE_SLOTS]
    for cs in custom:
        cs_copy = dict(cs)
        cs_copy["is_custom"] = True
        all_slots.append(cs_copy)
    return all_slots


# Active SOURCE_SLOTS list dynamically refreshed
SOURCE_SLOTS: List[dict] = list(DEFAULT_SOURCE_SLOTS)


def _refresh_source_slots() -> None:
    SOURCE_SLOTS.clear()
    SOURCE_SLOTS.extend(get_all_source_slots())


# Initial load of custom slots
_refresh_source_slots()


def create_custom_slot(
    name: str,
    category: str = "Custom",
    description: str = "",
    allowed_types: str = "ZIP, Excel, CSV",
    icon: str = "fa-file-lines",
    keywords: Optional[List[str]] = None,
    slot_key: Optional[str] = None
) -> dict:
    """Create a new custom source file slot and save it permanently."""
    import re
    name = (name or "").strip()
    if not name:
        raise ValueError("Slot name is required.")

    if not slot_key:
        base_key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        if not base_key:
            base_key = "custom_slot"
        slot_key = base_key
        existing_keys = {s["key"] for s in get_all_source_slots()}
        counter = 1
        while slot_key in existing_keys:
            slot_key = f"{base_key}_{counter}"
            counter += 1
    else:
        slot_key = slot_key.strip().lower()
        existing_keys = {s["key"] for s in get_all_source_slots()}
        if slot_key in existing_keys:
            raise ValueError(f"Slot key '{slot_key}' already exists.")

    new_slot = {
        "key": slot_key,
        "name": name,
        "category": (category or "Custom").strip(),
        "description": (description or f"Custom source file slot: {name}").strip(),
        "allowed_types": allowed_types or "ZIP, Excel, CSV",
        "icon": icon or "fa-file-lines",
        "keywords": [k.strip().lower() for k in (keywords or []) if k.strip()],
        "is_custom": True,
        "created_at": datetime.now().isoformat(),
    }

    custom_slots = load_custom_slots()
    custom_slots.append(new_slot)
    save_custom_slots(custom_slots)
    logger.info(f"Created custom source slot: {slot_key} ({name})")
    return new_slot


def delete_custom_slot(slot_key: str) -> bool:
    """Delete a custom source slot and clean up associated storage files."""
    custom_slots = load_custom_slots()
    target = next((s for s in custom_slots if s["key"] == slot_key), None)
    if not target:
        return False
    custom_slots = [s for s in custom_slots if s["key"] != slot_key]
    save_custom_slots(custom_slots)

    # Clean up storage files if any
    try:
        mgr = SourceFileManager()
        manifest = mgr._load_manifest()
        if slot_key in manifest:
            del manifest[slot_key]
            mgr._save_manifest(manifest)
        slot_dir = mgr.storage_dir / slot_key
        if slot_dir.exists():
            shutil.rmtree(slot_dir, ignore_errors=True)
    except Exception as e:
        logger.warning(f"Could not clean up slot storage for {slot_key}: {e}")

    logger.info(f"Deleted custom source slot: {slot_key}")
    return True


def _format_size(size_bytes: int) -> str:
    """Format file size in human readable string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"


def match_filename_to_slot(filename: str) -> Optional[str]:
    """
    Intelligently map a file name to an operational slot.
    First checks user-defined custom slots (by keywords, name, or key),
    then falls back to built-in telecom standard abbreviations.
    """
    name = Path(filename).stem.lower().replace("-", "_").replace(" ", "_")

    # Check custom slots first
    for slot in load_custom_slots():
        for kw in slot.get("keywords", []):
            if kw and kw in name:
                return slot["key"]
        slug_name = slot["name"].lower().replace("-", "_").replace(" ", "_")
        if slug_name and (slug_name in name or slot["key"] in name):
            return slot["key"]

    # 1. Prebar Skytech
    if "skytech" in name:
        return "prebar_skytech"

    # 2. Prebar
    if "prebar" in name or "pre_bar" in name:
        return "prebar"

    # 3. Credit Limit Enhancement
    if "enhancement" in name or "credit_limit" in name or "creditlimit" in name:
        return "credit_limit_enhancement"

    # 4. Welcome Call
    if "welcome" in name:
        return "welcome_call"

    # 5. Dunning Class (check subcategories)
    if "dunning" in name:
        if "corp" in name:
            return "dunning_class_corporate"
        elif "other" in name:
            return "dunning_class_others"
        else:
            return "dunning_class_individual"

    # 6. Current Balance
    if "current_balance" in name or "balance" in name or "cur_bal" in name:
        if "corp" in name:
            return "current_balance_corporate"
        elif "other" in name:
            return "current_balance_others"
        else:
            return "current_balance_individual"

    # 7. Ageing
    if "ageing" in name or "aging" in name:
        if "non" in name or "retail" in name or "ind" in name:
            return "ageing_non_corporate"
        elif "corp" in name:
            return "ageing_corporate"
        else:
            return "ageing_corporate"

    return None


class SourceFileManager:
    """Manages storage and status of operational source files."""

    def __init__(self, storage_dir: Optional[Path] = None):
        self.storage_dir = Path(storage_dir) if storage_dir else SOURCE_FILES_DIR
        self.manifest_file = self.storage_dir / "manifest.json"
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        if not self.manifest_file.exists():
            self._save_manifest({})

    def _load_manifest(self) -> Dict[str, dict]:
        if not self.manifest_file.exists():
            return {}
        try:
            with open(self.manifest_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {}

    def _save_manifest(self, data: Dict[str, dict]) -> None:
        tmp_file = self.manifest_file.with_suffix(".tmp")
        try:
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_file, self.manifest_file)
        except OSError as e:
            logger.error(f"Failed to write manifest: {e}")

    def _normalize_slot_entries(self, slot_meta: Any) -> List[dict]:
        """
        Normalize manifest slot value into a list of valid on-disk file metadata dicts.
        Supports both legacy single-file dict format and new multi-file 'files' list format.
        """
        if not slot_meta or not isinstance(slot_meta, dict):
            return []

        raw_files = slot_meta.get("files")
        if isinstance(raw_files, list) and raw_files:
            candidates = raw_files
        elif slot_meta.get("stored_filename"):
            candidates = [slot_meta]
        else:
            return []

        valid_entries: List[dict] = []
        seen_stored = set()
        for entry in candidates:
            if not isinstance(entry, dict):
                continue
            stored = entry.get("stored_filename", "")
            if not stored or stored in seen_stored:
                continue
            full_path = self.storage_dir / stored
            if full_path.exists():
                seen_stored.add(stored)
                item = dict(entry)
                item.setdefault("file_id", Path(stored).stem)
                item.setdefault("extension", Path(stored).suffix.lower())
                if "size_bytes" not in item:
                    try:
                        sb = full_path.stat().st_size
                        item["size_bytes"] = sb
                        item["size_formatted"] = _format_size(sb)
                    except OSError:
                        pass
                valid_entries.append(item)
        return valid_entries

    def _build_slot_manifest_record(self, slot_key: str, entries: List[dict]) -> dict:
        """Build backward-compatible manifest record from 1 or more slot file entries."""
        primary = entries[0]
        total_bytes = sum(int(e.get("size_bytes") or 0) for e in entries)
        return {
            "slot_key": slot_key,
            "original_filename": primary.get("original_filename", ""),
            "stored_filename": primary.get("stored_filename", ""),
            "size_bytes": total_bytes,
            "size_formatted": _format_size(total_bytes),
            "uploaded_at": entries[-1].get("uploaded_at", ""),
            "files": entries,
        }

    def get_slots(self) -> List[dict]:
        """Return list of all 12 slots merged with their single/multi-file upload state."""
        manifest = self._load_manifest()
        slots_data = []

        for slot in SOURCE_SLOTS:
            key = slot["key"]
            item = dict(slot)
            entries = self._normalize_slot_entries(manifest.get(key))

            if entries:
                primary = entries[0]
                total_bytes = sum(int(e.get("size_bytes") or 0) for e in entries)
                item["is_uploaded"] = True
                item["file_count"] = len(entries)
                item["files"] = entries
                item["original_filename"] = primary.get("original_filename")
                item["stored_filename"] = primary.get("stored_filename")
                item["uploaded_at"] = entries[-1].get("uploaded_at")
                item["size_formatted"] = _format_size(total_bytes)
                item["extension"] = Path(primary.get("stored_filename", "")).suffix.lower()
            else:
                item["is_uploaded"] = False
                item["file_count"] = 0
                item["files"] = []

            slots_data.append(item)

        return slots_data

    def get_stats(self) -> dict:
        """Return counts of uploaded vs total slots."""
        slots = self.get_slots()
        uploaded = sum(1 for s in slots if s.get("is_uploaded"))
        return {
            "total_slots": len(slots),
            "uploaded_count": uploaded,
            "missing_count": len(slots) - uploaded,
        }

    def save_file(self, slot_key: str, uploaded_file, append: bool = True) -> dict:
        """
        Validate and save an uploaded file for the given slot.
        When append=True (default), preserves existing files in the slot so one report
        can combine multiple source files; when append=False, replaces existing files.
        """
        valid_keys = {s["key"] for s in SOURCE_SLOTS}
        if slot_key not in valid_keys:
            raise ValueError(f"Unknown report slot: {slot_key}")

        filename = uploaded_file.filename or ""
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file format '{ext}'. Allowed: .xlsx, .xls, .csv, .zip")

        safe_orig_name = secure_filename(filename) or f"{slot_key}{ext}"
        manifest = self._load_manifest()
        existing_entries = self._normalize_slot_entries(manifest.get(slot_key))

        if not append and existing_entries:
            for prev in existing_entries:
                prev_file = self.storage_dir / prev.get("stored_filename", "")
                if prev_file.exists():
                    try:
                        prev_file.unlink()
                    except OSError:
                        pass
            existing_entries = []

        if not existing_entries:
            file_id = slot_key
            stored_name = f"{slot_key}{ext}"
        else:
            file_id = f"f_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
            stored_name = f"{slot_key}__{file_id}{ext}"

        target_path = self.storage_dir / stored_name
        uploaded_file.save(str(target_path))
        file_size = target_path.stat().st_size

        new_entry = {
            "file_id": file_id,
            "slot_key": slot_key,
            "original_filename": safe_orig_name,
            "stored_filename": stored_name,
            "size_bytes": file_size,
            "size_formatted": _format_size(file_size),
            "uploaded_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
            "extension": ext,
        }

        all_entries = existing_entries + [new_entry]
        manifest[slot_key] = self._build_slot_manifest_record(slot_key, all_entries)
        self._save_manifest(manifest)
        try:
            from core.report_generators import clear_dataframe_cache
            clear_dataframe_cache()
        except Exception:
            pass
        logger.info(
            f"Saved source file for slot '{slot_key}': {safe_orig_name} "
            f"({new_entry['size_formatted']}, total files in slot: {len(all_entries)})"
        )
        return new_entry

    def save_files(self, slot_key: str, uploaded_files: List[Any], append: bool = True) -> List[dict]:
        """Save one or multiple uploaded files into a slot cleanly."""
        saved: List[dict] = []
        for idx, f_obj in enumerate(uploaded_files):
            should_append = append if idx == 0 else True
            saved.append(self.save_file(slot_key, f_obj, append=should_append))
        return saved

    def save_file_from_path(self, slot_key: str, file_path: Path, append: bool = True) -> dict:
        """Copy a file from local disk path directly into slot storage."""
        valid_keys = {s["key"] for s in SOURCE_SLOTS}
        if slot_key not in valid_keys:
            raise ValueError(f"Unknown report slot: {slot_key}")

        ext = file_path.suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported format '{ext}'. Allowed: .xlsx, .xls, .csv, .zip")

        manifest = self._load_manifest()
        existing_entries = self._normalize_slot_entries(manifest.get(slot_key))

        if not append and existing_entries:
            for prev in existing_entries:
                prev_file = self.storage_dir / prev.get("stored_filename", "")
                if prev_file.exists():
                    try:
                        prev_file.unlink()
                    except OSError:
                        pass
            existing_entries = []

        if not existing_entries:
            file_id = slot_key
            stored_name = f"{slot_key}{ext}"
        else:
            file_id = f"f_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
            stored_name = f"{slot_key}__{file_id}{ext}"

        target_path = self.storage_dir / stored_name
        shutil.copy2(str(file_path), str(target_path))
        file_size = target_path.stat().st_size

        new_entry = {
            "file_id": file_id,
            "slot_key": slot_key,
            "original_filename": file_path.name,
            "stored_filename": stored_name,
            "size_bytes": file_size,
            "size_formatted": _format_size(file_size),
            "uploaded_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
            "extension": ext,
        }

        all_entries = existing_entries + [new_entry]
        manifest[slot_key] = self._build_slot_manifest_record(slot_key, all_entries)
        self._save_manifest(manifest)
        try:
            from core.report_generators import clear_dataframe_cache
            clear_dataframe_cache()
        except Exception:
            pass
        return new_entry

    def scan_and_ingest_local_folder(self, folder_path: Path = LOCAL_IMPORT_DIR) -> Dict[str, Any]:
        """
        Scan a local folder on disk, auto-match files to slots, and import them.
        Returns mapped and unmapped files report.
        """
        folder_path.mkdir(parents=True, exist_ok=True)
        mapped = []
        unmapped = []

        for p in folder_path.glob("*.*"):
            if p.suffix.lower() not in ALLOWED_EXTENSIONS:
                continue

            slot = match_filename_to_slot(p.name)
            if slot:
                meta = self.save_file_from_path(slot, p)
                mapped.append({"file": p.name, "slot": slot, "size": meta["size_formatted"]})
            else:
                unmapped.append(p.name)

        return {
            "folder": str(folder_path),
            "mapped": mapped,
            "unmapped": unmapped,
            "total_imported": len(mapped),
        }

    def get_file_paths(self, slot_key: str) -> List[Path]:
        """Return all existing file paths uploaded under the given slot in upload order."""
        manifest = self._load_manifest()
        entries = self._normalize_slot_entries(manifest.get(slot_key))
        return [self.storage_dir / e["stored_filename"] for e in entries]

    def get_file_meta(self, slot_key: str, file_id: Optional[str] = None) -> Optional[dict]:
        """Return metadata for a specific file_id in the slot, or the primary file."""
        manifest = self._load_manifest()
        entries = self._normalize_slot_entries(manifest.get(slot_key))
        if not entries:
            return None
        if file_id:
            return next((e for e in entries if e.get("file_id") == file_id), None)
        return entries[0]

    def get_file_path(self, slot_key: str, file_id: Optional[str] = None) -> Optional[Path]:
        """Get absolute Path for slot file (or specific file_id) if it exists."""
        meta = self.get_file_meta(slot_key, file_id=file_id)
        if not meta:
            return None
        file_path = self.storage_dir / meta.get("stored_filename", "")
        return file_path if file_path.exists() else None

    def delete_file(self, slot_key: str, file_id: Optional[str] = None) -> bool:
        """Delete a single file (if file_id provided) or all uploaded files for a slot."""
        manifest = self._load_manifest()
        entries = self._normalize_slot_entries(manifest.get(slot_key))
        deleted_any = False

        if file_id:
            remaining: List[dict] = []
            for entry in entries:
                if entry.get("file_id") == file_id:
                    file_path = self.storage_dir / entry.get("stored_filename", "")
                    if file_path.exists():
                        try:
                            file_path.unlink()
                        except OSError as e:
                            logger.error(f"Failed to delete {file_path}: {e}")
                            return False
                    deleted_any = True
                else:
                    remaining.append(entry)

            if deleted_any:
                if remaining:
                    manifest[slot_key] = self._build_slot_manifest_record(slot_key, remaining)
                else:
                    manifest.pop(slot_key, None)
        else:
            for entry in entries:
                file_path = self.storage_dir / entry.get("stored_filename", "")
                if file_path.exists():
                    try:
                        file_path.unlink()
                        deleted_any = True
                    except OSError as e:
                        logger.error(f"Failed to delete {file_path}: {e}")
                        return False
            if slot_key in manifest:
                del manifest[slot_key]
                deleted_any = True

            # Also clean up any matching primary or multi-file candidates on disk
            for p in self.storage_dir.glob(f"{slot_key}*"):
                if p.name == self.manifest_file.name or p.suffix.lower() not in ALLOWED_EXTENSIONS:
                    continue
                if p.stem == slot_key or p.stem.startswith(f"{slot_key}__"):
                    try:
                        p.unlink()
                        deleted_any = True
                    except OSError as e:
                        logger.error(f"Failed to delete stray file {p}: {e}")

        if deleted_any:
            self._save_manifest(manifest)
            try:
                from core.report_generators import clear_dataframe_cache
                clear_dataframe_cache()
            except Exception:
                pass
            logger.info(f"Deleted source file(s) for slot '{slot_key}' (file_id={file_id or 'ALL'})")
        return deleted_any

    def delete_all_files(self) -> int:
        """Delete all uploaded source files across all slots."""
        manifest = self._load_manifest()
        count = len(manifest)

        # Delete files tracked in manifest
        for meta in manifest.values():
            file_path = self.storage_dir / meta.get("stored_filename", "")
            if file_path.exists():
                try:
                    file_path.unlink()
                except OSError as e:
                    logger.error(f"Failed to delete {file_path}: {e}")

        # Delete any remaining uploaded slot files in storage_dir
        for p in self.storage_dir.glob("*.*"):
            if p.name == self.manifest_file.name:
                continue
            if p.suffix.lower() in ALLOWED_EXTENSIONS:
                try:
                    p.unlink()
                except OSError as e:
                    logger.error(f"Failed to delete {p}: {e}")

        self._save_manifest({})
        try:
            from core.report_generators import clear_dataframe_cache
            clear_dataframe_cache()
        except Exception:
            pass
        logger.info(f"Deleted all source files ({count} slots cleared)")
        return count
