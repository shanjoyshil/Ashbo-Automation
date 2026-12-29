"""
Outlook Reader Module for Credit Limit Processing System V1.

Connects to Outlook COM, discovers the 'Credit Limit Requests' folder,
and retrieves emails with Python-side date filtering.
"""

import logging
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

if sys.platform == "win32":
    import pythoncom
    import win32com.client
else:
    from types import SimpleNamespace

    pythoncom = SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None)
    win32com = None

from core.config import (
    OUTLOOK_FOLDER_TARGET,
    OUTLOOK_INBOX_NAME,
    OUTLOOK_MAIL_ITEM_CLASS,
    RETRY_BACKOFF_FACTOR,
    RETRY_DELAY_SECONDS,
    MAX_RETRIES,
)
from core.exceptions import EmailReadError, FolderNotFoundError, OutlookConnectionError
from core.models import Email
from core.logging import get_logger

logger = get_logger(__name__)

# Thread-safe lock for Outlook COM access.
# Outlook COM is single-threaded apartment (STA) and is NOT safe for concurrent access.
# This lock ensures that only one thread in this process can use Outlook COM at a time.
# It does NOT affect Outlook Desktop itself or other processes using Outlook.
_outlook_lock = threading.Lock()


DHAKA_TZ = ZoneInfo("Asia/Dhaka")


def _received_to_dhaka_naive(received_time: datetime) -> datetime:
    """
    Convert an Outlook ReceivedTime to a naive datetime in Asia/Dhaka.

    Args:
        received_time: Outlook ReceivedTime (may be timezone-aware or naive).

    Returns:
        Naive datetime representing the same instant in Asia/Dhaka.
    """
    if received_time.tzinfo is not None:
        return received_time.astimezone(DHAKA_TZ).replace(tzinfo=None)
    return received_time


class OutlookReader:
    """Handles reading emails from Outlook Desktop application."""

    def __init__(self) -> None:
        """Initialize the Outlook reader."""
        self.outlook = None
        self.last_account = ""

    def connect(self) -> bool:
        """
        Connect to Outlook COM application.

        Returns:
            True if connection successful.

        Raises:
            OutlookConnectionError: If connection fails after retries.
        """
        import time

        if win32com is None:
            raise OutlookConnectionError(
                "Outlook Desktop integration requires a Windows host with Outlook installed."
            )

        last_error = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                self.outlook = win32com.client.Dispatch("Outlook.Application")
                logger.info("Connected to Outlook successfully")
                return True
            except Exception as e:
                last_error = e
                logger.warning(
                    f"Outlook connection attempt {attempt}/{MAX_RETRIES} failed: {e}"
                )
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_DELAY_SECONDS * (RETRY_BACKOFF_FACTOR ** (attempt - 1)))

        raise OutlookConnectionError(
            f"Failed to connect to Outlook after {MAX_RETRIES} attempts",
            details={"last_error": str(last_error)},
        )

    def list_mail_folders(self) -> List[dict]:
        """Return accessible Outlook mail folders without exposing COM objects."""
        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")

                namespace = self.outlook.GetNamespace("MAPI")
                self.last_account = self._get_account_label(namespace)
                folders = []
                seen_ids = set()

                def walk(parent, store_name: str, path_parts: List[str]) -> None:
                    try:
                        children = parent.Folders
                        for index in range(1, children.Count + 1):
                            folder = children(index)
                            name = str(getattr(folder, "Name", "") or "").strip()
                            if not name:
                                continue
                            folder_path = path_parts + [name]
                            try:
                                default_item_type = int(getattr(folder, "DefaultItemType", -1))
                            except (TypeError, ValueError):
                                default_item_type = -1
                            entry_id = str(getattr(folder, "EntryID", "") or "")
                            # Mail folders commonly report OlItemType 43 (mail),
                            # 0 (object/default), or -1 in different Outlook builds.
                            # Include those values; exclude clearly non-mail folder types.
                            is_mail_folder = default_item_type in (0, 43, -1)
                            if is_mail_folder and entry_id and entry_id not in seen_ids:
                                seen_ids.add(entry_id)
                                folders.append({
                                    "entry_id": entry_id,
                                    "name": name,
                                    "path": " -> ".join([store_name] + folder_path),
                                    "store_name": store_name,
                                    "item_count": 0,
                                })
                            # Traverse mail folders and unknown folders; this reaches
                            # nested Inbox subfolders without enumerating calendar/task trees.
                            if is_mail_folder:
                                walk(folder, store_name, folder_path)
                    except Exception as exc:
                        logger.debug(f"Could not enumerate Outlook folders: {exc}")

                stores = namespace.Stores
                for index in range(1, stores.Count + 1):
                    try:
                        store = stores(index)
                        store_name = str(getattr(store, "DisplayName", "") or f"Store {index}")
                        root = store.GetRootFolder()
                        walk(root, store_name, [])
                    except Exception as exc:
                        logger.warning(f"Could not enumerate store '{store_name if 'store_name' in locals() else index}': {exc}")

                folders.sort(key=lambda item: (item["store_name"].lower(), item["path"].lower()))
                return folders
            finally:
                pythoncom.CoUninitialize()

    def read_selected_folders(
        self,
        date_from: str,
        date_to: str,
        selected_folder_ids: List[str],
    ) -> List[Email]:
        """Read emails only from Outlook folders identified by EntryID."""
        selected_ids = {str(value) for value in (selected_folder_ids or []) if value}
        if not selected_ids:
            return []

        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")

                namespace = self.outlook.GetNamespace("MAPI")
                combined = []
                seen_ids = set()

                def walk(parent, path_parts: List[str]) -> None:
                    try:
                        children = parent.Folders
                        for index in range(1, children.Count + 1):
                            folder = children(index)
                            entry_id = str(getattr(folder, "EntryID", "") or "")
                            if entry_id in selected_ids:
                                folder_name = str(getattr(folder, "Name", "") or OUTLOOK_INBOX_NAME)
                                emails = self._read_folder_emails(
                                    folder,
                                    date_from,
                                    date_to,
                                    folder_name=" -> ".join(path_parts + [folder_name]),
                                )
                                for email in emails:
                                    key = email.entry_id or f"{email.subject}|{email.received_time}|{email.sender_email}"
                                    if key not in seen_ids:
                                        seen_ids.add(key)
                                        combined.append(email)
                            walk(folder, path_parts + [str(getattr(folder, "Name", "") or "")])
                    except Exception as exc:
                        logger.debug(f"Could not traverse selected Outlook folders: {exc}")

                stores = namespace.Stores
                for index in range(1, stores.Count + 1):
                    try:
                        store = stores(index)
                        walk(store.GetRootFolder(), [])
                    except Exception as exc:
                        logger.warning(f"Could not read selected folders from store {index}: {exc}")

                combined.sort(
                    key=lambda email: _received_to_dhaka_naive(email.received_time) if email.received_time else datetime.min,
                    reverse=True,
                )
                return combined
            finally:
                pythoncom.CoUninitialize()

    def _find_credit_limit_folders(self) -> List[dict]:
        """
        Find all folders named 'Credit Limit Requests' under Inbox across all stores.

        Returns:
            List of dicts with 'store_name', 'folder_path', 'folder', 'item_count'.
        """
        found_folders = []

        try:
            namespace = self.outlook.GetNamespace("MAPI")
            stores = namespace.Stores

            logger.info(f"Searching {stores.Count} stores for '{OUTLOOK_FOLDER_TARGET}' folder")

            for i in range(1, stores.Count + 1):
                try:
                    store = stores(i)
                    store_name = store.DisplayName

                    inbox = store.GetDefaultFolder(6)  # 6 = olFolderInbox
                    if not inbox:
                        continue

                    logger.debug(f"Checking store '{store_name}', inbox: {inbox.Name}")

                    # Recursively search subfolders
                    self._search_folders(inbox, store_name, found_folders)

                except Exception as e:
                    logger.warning(f"Error accessing store {i}: {e}")
                    continue

        except Exception as e:
            logger.error(f"Error searching for folders: {e}")

        logger.info(f"Found {len(found_folders)} '{OUTLOOK_FOLDER_TARGET}' folder(s)")
        return found_folders

    def _search_folders(self, parent_folder, store_name: str, found_folders: List[dict]) -> None:
        """
        Recursively search for target folder.

        Args:
            parent_folder: Outlook folder object to search within.
            store_name: Name of the Outlook store.
            found_folders: List to append found folders to.
        """
        try:
            for folder in parent_folder.Folders:
                try:
                    if folder.Name.lower() == OUTLOOK_FOLDER_TARGET.lower():
                        item_count = folder.Items.Count
                        folder_path = f"{store_name} -> {OUTLOOK_INBOX_NAME}"

                        # Build full path
                        parent = folder.Parent
                        while parent and parent.Name != OUTLOOK_INBOX_NAME:
                            folder_path = f"{store_name} -> {OUTLOOK_INBOX_NAME} -> {parent.Name}"
                            parent = getattr(parent, "Parent", None)

                        found_folders.append({
                            "store_name": store_name,
                            "folder_path": folder_path,
                            "folder": folder,
                            "item_count": item_count,
                        })
                        logger.info(f"Found '{OUTLOOK_FOLDER_TARGET}': {folder_path} ({item_count} items)")

                    # Recurse into subfolders
                    self._search_folders(folder, store_name, found_folders)

                except Exception as e:
                    logger.debug(f"Error searching folder {folder.Name}: {e}")
                    continue

        except Exception as e:
            logger.debug(f"Error enumerating folders: {e}")

    def _select_best_folder(self, folders: List[dict]) -> Optional[dict]:
        """
        Select the folder with the most items.

        Args:
            folders: List of found folders.

        Returns:
            Best folder dict or None if no folders found.
        """
        if not folders:
            return None

        best = max(folders, key=lambda f: f["item_count"])
        logger.info(f"Selected folder: {best['folder_path']} ({best['item_count']} items)")
        return best

    def _parse_datetime(self, date_str: str) -> Optional[datetime]:
        """
        Parse datetime from string.

        Supports formats:
        - DD-MM-YYYY HH:MM
        - YYYY-MM-DD HH:MM
        - ISO format

        Args:
            date_str: Date string to parse.

        Returns:
            Parsed datetime or None if parsing fails.
        """
        formats = [
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%d-%m-%Y %H:%M:%S",
            "%d-%m-%Y %H:%M",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%d-%b-%Y %I:%M %p",
            "%d-%b-%Y %I:%M%p",
            "%d %b %Y %I:%M %p",
            "%d %b %Y %I:%M%p",
            "%d-%B-%Y %I:%M %p",
            "%d %B %Y %I:%M %p",
            "%b %d, %Y %I:%M %p",
            "%B %d, %Y %I:%M %p",
            "%d-%b-%Y %H:%M",
            "%d %b %Y %H:%M",
            "%Y-%m-%d %I:%M %p",
            "%d-%m-%Y %I:%M %p",
            "%Y-%m-%d",
            "%d-%m-%Y",
            "%d/%m/%Y",
            "%d.%m.%Y",
            "%d-%b-%Y",
            "%d %b %Y",
            "%d %B %Y",
            "%Y%m%d",
        ]

        cleaned = str(date_str).strip()
        for fmt in formats:
            try:
                result = datetime.strptime(cleaned, fmt)
                return result
            except ValueError:
                continue

        # Try with T replaced by space
        cleaned_no_t = cleaned.replace("T", " ")
        for fmt in formats:
            try:
                result = datetime.strptime(cleaned_no_t, fmt)
                return result
            except ValueError:
                continue

        # Try pandas fallback
        try:
            import pandas as pd
            pdt = pd.to_datetime(cleaned, errors="coerce", dayfirst=True)
            if pd.notna(pdt):
                return pdt.to_pydatetime()
        except Exception:
            pass

        logger.warning(f"Could not parse datetime: {date_str}")
        return None

    def _extract_sender_email(self, mail_item) -> str:
        """
        Extract sender email address from mail item.

        Args:
            mail_item: Outlook MailItem object.

        Returns:
            Sender email address or empty string.
        """
        try:
            sender = getattr(mail_item, "Sender", None)
            if sender:
                return getattr(sender, "Address", "") or ""
            return ""
        except Exception:
            return ""

    def _mail_item_to_email(self, mail_item, folder_name: str = "") -> Optional[Email]:
        """
        Convert Outlook MailItem to Email dataclass.

        Args:
            mail_item: Outlook MailItem object.

        Returns:
            Email instance or None if conversion fails.
        """
        try:
            entry_id = getattr(mail_item, "EntryID", "") or ""
            subject = getattr(mail_item, "Subject", "") or ""
            body = getattr(mail_item, "Body", "") or ""
            html_body = getattr(mail_item, "HTMLBody", "") or ""
            sender_email = self._extract_sender_email(mail_item)
            received_time = getattr(mail_item, "ReceivedTime", None)
            attachment_count = 0
            try:
                attachment_count = getattr(mail_item, "Attachments", None) and getattr(mail_item.Attachments, "Count", 0) or 0
            except Exception:
                attachment_count = 0

            return Email(
                entry_id=entry_id,
                subject=subject,
                body=body,
                html_body=html_body,
                sender_email=sender_email,
                received_time=received_time,
                attachment_count=attachment_count,
                folder_name=folder_name,
            )

        except Exception as e:
            logger.error(f"Failed to convert mail item to Email: {e}")
            return None

    def read_emails(
        self,
        date_from: str,
        date_to: str,
        include_inbox: bool = True,
    ) -> List[Email]:
        """
        Read emails from 'Credit Limit Requests' folder and default Inbox within date range.
        """
        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")

                combined: List[Email] = []
                seen_ids = set()
                read_any_folder = False

                found_folders = self._find_credit_limit_folders()
                if found_folders:
                    seen_cl_folder_ids = set()
                    # Put best folder first, then any other matching folders
                    best_folder = self._select_best_folder(found_folders)
                    ordered_folders = ([best_folder] if best_folder else []) + [
                        f for f in found_folders if f is not best_folder
                    ]
                    for f_info in ordered_folders:
                        folder_obj = f_info["folder"]
                        f_id = getattr(folder_obj, "EntryID", "") or f_info.get("path", "")
                        if f_id in seen_cl_folder_ids:
                            continue
                        seen_cl_folder_ids.add(f_id)
                        read_any_folder = True
                        cl_emails = self._read_folder_emails(
                            folder_obj,
                            date_from,
                            date_to,
                            folder_name=f_info.get("name") or OUTLOOK_FOLDER_TARGET,
                        )
                        for email in cl_emails:
                            key = email.entry_id or f"{email.subject}|{email.received_time}|{email.sender_email}"
                            if key not in seen_ids:
                                seen_ids.add(key)
                                combined.append(email)

                if include_inbox:
                    try:
                        namespace = self.outlook.GetNamespace("MAPI")
                        inbox_folders = []
                        seen_inbox_ids = set()

                        default_inbox = namespace.GetDefaultFolder(6)  # 6 = olFolderInbox
                        if default_inbox is not None:
                            inbox_id = getattr(default_inbox, "EntryID", "") or "default"
                            seen_inbox_ids.add(inbox_id)
                            inbox_folders.append(default_inbox)

                        try:
                            stores = namespace.Stores
                            for i in range(1, stores.Count + 1):
                                try:
                                    store_inbox = stores(i).GetDefaultFolder(6)
                                    if store_inbox is None:
                                        continue
                                    sid = getattr(store_inbox, "EntryID", "") or f"store-{i}"
                                    if sid not in seen_inbox_ids:
                                        seen_inbox_ids.add(sid)
                                        inbox_folders.append(store_inbox)
                                except Exception:
                                    continue
                        except Exception:
                            pass

                        for inbox in inbox_folders:
                            read_any_folder = True
                            inbox_emails = self._read_folder_emails(
                                inbox,
                                date_from,
                                date_to,
                                folder_name=OUTLOOK_INBOX_NAME,
                            )
                            for email in inbox_emails:
                                key = email.entry_id or f"{email.subject}|{email.received_time}|{email.sender_email}"
                                if key not in seen_ids:
                                    seen_ids.add(key)
                                    combined.append(email)
                    except Exception as exc:
                        logger.warning(f"Could not read Inbox emails: {exc}")

                if not read_any_folder:
                    raise FolderNotFoundError(
                        f"Neither '{OUTLOOK_FOLDER_TARGET}' nor '{OUTLOOK_INBOX_NAME}' folder could be accessed"
                    )

                combined.sort(
                    key=lambda e: _received_to_dhaka_naive(e.received_time) if e.received_time else datetime.min,
                    reverse=True,
                )
                return combined
            finally:
                pythoncom.CoUninitialize()

    def read_inbox_emails(self, date_from: str, date_to: str) -> List[Email]:
        """
        Read emails from the default Inbox within date range.

        Args:
            date_from: Start date/time string (DD-MM-YYYY HH:MM or YYYY-MM-DD HH:MM).
            date_to: End date/time string (DD-MM-YYYY HH:MM or YYYY-MM-DD HH:MM).

        Returns:
            List of Email objects within the specified date range.

        Raises:
            OutlookConnectionError: If Outlook connection fails.
            FolderNotFoundError: If Inbox is not found.
        """
        import time

        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")

                namespace = self.outlook.GetNamespace("MAPI")
                inbox = namespace.GetDefaultFolder(6)  # 6 = olFolderInbox
                if not inbox:
                    raise FolderNotFoundError("Default Inbox not found")

                return self._read_folder_emails(inbox, date_from, date_to)
            finally:
                pythoncom.CoUninitialize()

    def _collect_subfolders(self, folder, include_deleted: bool = False) -> list:
        """Recursively collect non-trash mail subfolders under an Outlook folder."""
        folders = []
        try:
            subfolders = folder.Folders
            for sub in subfolders:
                name = str(getattr(sub, "Name", "") or "").lower()
                if not include_deleted and name in {"deleted items", "junk email", "drafts", "outbox", "rss feeds", "sync issues"}:
                    continue
                folders.append(sub)
                folders.extend(self._collect_subfolders(sub, include_deleted=include_deleted))
        except Exception:
            pass
        return folders

    def _get_account_label(self, namespace) -> str:
        """Best-effort connected Outlook account/profile label."""
        try:
            accounts = namespace.Accounts
            if accounts and getattr(accounts, "Count", 0) >= 1:
                acc = accounts.Item(1)
                smtp = getattr(acc, "SmtpAddress", None) or getattr(acc, "DisplayName", None)
                if smtp:
                    return str(smtp)
        except Exception:
            pass
        try:
            cu = getattr(namespace, "CurrentUser", None)
            if cu:
                return str(getattr(cu, "Name", "") or "Connected Profile")
        except Exception:
            pass
        return "Connected Outlook Profile"

    def get_connection_info(self) -> dict:
        """Check live Outlook COM connection and return account + Inbox/Sent total counts."""
        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")
                namespace = self.outlook.GetNamespace("MAPI")
                inbox = namespace.GetDefaultFolder(6)
                sent = namespace.GetDefaultFolder(5)
                return {
                    "connected": True,
                    "account": self._get_account_label(namespace),
                    "inbox_total": int(getattr(inbox.Items, "Count", 0)) if inbox else 0,
                    "sent_total": int(getattr(sent.Items, "Count", 0)) if sent else 0,
                }
            finally:
                pythoncom.CoUninitialize()

    def read_date_scope_with_stats(
        self,
        date_from: str,
        date_to: str,
        scope: str = "inbox_sent",
        progress_callback=None,
    ) -> dict:
        """
        Read emails across Inbox (+ subfolders) and optionally Sent Items for a date range,
        returning both deduplicated Email objects and live connection/folder scan statistics.
        """
        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")

                namespace = self.outlook.GetNamespace("MAPI")
                account_label = self._get_account_label(namespace)
                inbox = namespace.GetDefaultFolder(6)  # 6 = olFolderInbox
                if not inbox:
                    raise FolderNotFoundError("Default Inbox not found")

                folders = [inbox]
                if scope in ("inbox_subfolders", "all_subfolders"):
                    folders.extend(self._collect_subfolders(inbox))

                if scope in ("inbox_sent", "all_subfolders"):
                    try:
                        sent = namespace.GetDefaultFolder(5)  # 5 = olFolderSentMail
                        if sent is not None:
                            folders.append(sent)
                            if scope == "all_subfolders":
                                folders.extend(self._collect_subfolders(sent))
                    except Exception as exc:
                        logger.warning(f"Could not access Sent Items folder: {exc}")

                seen_ids = set()
                all_emails: List[Email] = []
                folder_stats = []
                total_folders = len(folders)
                if progress_callback:
                    progress_callback({"stage": "connected", "account": account_label, "total_folders": total_folders, "folders_done": 0, "folder_stats": []})
                for idx, folder in enumerate(folders, start=1):
                    folder_name = str(getattr(folder, "Name", "Unknown") or "Unknown")
                    if progress_callback:
                        progress_callback({"stage": "scanning", "account": account_label, "current_folder": folder_name, "folders_done": idx - 1, "total_folders": total_folders, "emails_read": len(all_emails), "folder_stats": list(folder_stats)})
                    try:
                        folder_emails = self._read_folder_emails(folder, date_from, date_to)
                    except Exception as exc:
                        logger.warning(f"Skipping folder {folder_name}: {exc}")
                        folder_stats.append({"folder": folder_name, "matched_date": 0, "error": str(exc)})
                        continue
                    folder_stats.append({"folder": folder_name, "matched_date": len(folder_emails)})
                    for email in folder_emails:
                        key = email.entry_id or f"{email.subject}|{email.received_time}|{email.sender_email}"
                        if key in seen_ids:
                            continue
                        seen_ids.add(key)
                        all_emails.append(email)

                all_emails.sort(
                    key=lambda e: e.received_time or datetime.min,
                    reverse=True,
                )
                return {
                    "connected": True,
                    "account": account_label,
                    "folder_stats": folder_stats,
                    "folders_count": len(folders),
                    "emails": all_emails,
                }
            finally:
                pythoncom.CoUninitialize()

    def read_date_scope_emails(
        self,
        date_from: str,
        date_to: str,
        scope: str = "inbox_sent",
    ) -> List[Email]:
        """Read emails across Inbox (+ subfolders) and optionally Sent Items for a date range."""
        return self.read_date_scope_with_stats(date_from, date_to, scope=scope)["emails"]

    def _read_folder_emails(
        self, folder, date_from: str, date_to: str, folder_name: str = ""
    ) -> List[Email]:
        """
        Read emails from an Outlook folder within date range.

        Uses Python-side date filtering instead of Outlook Items.Restrict
        to avoid locale-dependent date interpretation bugs.

        Date filtering uses explicit Asia/Dhaka timezone conversion:
        - Selected dates are interpreted as Bangladesh local time
        - Outlook ReceivedTime is converted to UTC
        - Comparison is done in UTC to avoid timezone mismatches

        Args:
            folder: Outlook folder object.
            date_from: Start date/time string (DD-MM-YYYY HH:MM or YYYY-MM-DD HH:MM).
            date_to: End date/time string (DD-MM-YYYY HH:MM or YYYY-MM-DD HH:MM).

        Returns:
            List of Email objects within the specified date range.
        """
        import time

        parsed_from = self._parse_datetime(date_from)
        parsed_to = self._parse_datetime(date_to)

        if not parsed_from or not parsed_to:
            logger.warning("Invalid date format, using defaults (last 7 days)")
            parsed_to = datetime.now()
            parsed_from = parsed_to - timedelta(days=7)

        # Ensure from <= to
        if parsed_from > parsed_to:
            parsed_from, parsed_to = parsed_to, parsed_from

        # Convert to timezone-aware datetimes in Asia/Dhaka, then to UTC
        parsed_from_dhaka = parsed_from.replace(tzinfo=DHAKA_TZ)
        parsed_to_dhaka = parsed_to.replace(tzinfo=DHAKA_TZ)
        start_utc = parsed_from_dhaka.astimezone(timezone.utc)
        end_utc = parsed_to_dhaka.astimezone(timezone.utc)

        logger.info(f"Date range (Dhaka): {parsed_from} to {parsed_to}")
        logger.info(f"Date range (UTC): {start_utc} to {end_utc}")

        try:
            items = folder.Items
            if not items:
                logger.warning("Folder has no items")
                return []

            # Sort by received time descending (newest first)
            items.Sort("[ReceivedTime]", True)

            emails = []
            processed = 0
            skipped_newer = 0
            skipped_older = 0
            in_range = 0

            logger.info(f"[DIAG][outlook] Starting folder item iteration (total items: {items.Count})")
            logger.info(f"[DIAG][outlook] Selected date range (UTC): {start_utc} to {end_utc}")
            iter_start = time.time()
            for item in items:
                processed += 1
                if processed % 50 == 0:
                    logger.info(f"[DIAG][outlook] Processed {processed} items so far...")

                # Only process MailItem (class 43)
                if getattr(item, "Class", None) != OUTLOOK_MAIL_ITEM_CLASS:
                    continue

                try:
                    received_time = getattr(item, "ReceivedTime", None) or getattr(item, "SentOn", None)
                except Exception:
                    continue

                if not received_time:
                    continue

                # Convert to UTC for comparison
                if received_time.tzinfo is not None:
                    received_utc = received_time.astimezone(timezone.utc)
                else:
                    # Naive datetime: assume it's already in Dhaka
                    received_utc = received_time.replace(tzinfo=DHAKA_TZ).astimezone(timezone.utc)

                # Compare in UTC
                if received_utc > end_utc:
                    skipped_newer += 1
                    continue

                if received_utc < start_utc:
                    skipped_older += 1
                    # Early break: items are sorted descending, so all remaining items are older
                    break

                in_range += 1
                email = self._mail_item_to_email(item, folder_name=folder_name)
                if email:
                    emails.append(email)

                # Safety limit
                if processed >= 10000:
                    logger.warning("Reached iteration limit of 10000 items")
                    break

            iter_end = time.time()
            logger.info(
                f"[DIAG][outlook] Folder iteration finished in {iter_end - iter_start:.2f}s: "
                f"{in_range} in range, {skipped_newer} newer, {skipped_older} older"
            )
            if skipped_older > 0:
                logger.info("Stopped early because items are sorted and reached older-than-start date")

            return emails

        except Exception as e:
            logger.error(f"Error reading emails from folder: {e}")
            raise EmailReadError(f"Failed to read emails: {e}") from e

    def list_mail_folders(self, max_folders: int = 3000) -> List[dict]:
        """List selectable folders across configured Outlook stores."""
        if win32com is None:
            raise OutlookConnectionError(
                "Outlook Desktop integration requires a Windows host with Outlook installed."
            )

        folders: List[dict] = []
        excluded_names = {"deleted items", "junk email", "drafts", "outbox", "rss feeds", "sync issues", "search folders"}
        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")
                namespace = self.outlook.GetNamespace("MAPI")
                stores = namespace.Stores
                for store_index in range(1, stores.Count + 1):
                    try:
                        store = stores.Item(store_index)
                        store_name = str(getattr(store, "DisplayName", "Outlook Store") or "Outlook Store")
                        store_id = str(getattr(store, "StoreID", "") or "")
                        root = store.GetRootFolder()
                    except Exception as exc:
                        logger.debug("Skipping inaccessible Outlook store: %s", exc)
                        continue

                    def visit(parent_folder, parent_path: str, depth: int) -> None:
                        if depth > 12 or len(folders) >= max_folders:
                            return
                        try:
                            children = parent_folder.Folders
                            for child_index in range(1, children.Count + 1):
                                if len(folders) >= max_folders:
                                    return
                                try:
                                    child = children.Item(child_index)
                                    name = str(getattr(child, "Name", "") or "").strip()
                                    if not name or name.casefold() in excluded_names:
                                        continue
                                    path = f"{parent_path} / {name}"
                                    entry_id = str(getattr(child, "EntryID", "") or "")
                                    if entry_id:
                                        folders.append({
                                            "entry_id": entry_id,
                                            "store_id": store_id,
                                            "path": path,
                                            "name": name,
                                        })
                                    visit(child, path, depth + 1)
                                except Exception as exc:
                                    logger.debug("Skipping inaccessible Outlook folder: %s", exc)
                        except Exception as exc:
                            logger.debug("Could not enumerate Outlook subfolders: %s", exc)

                    visit(root, store_name, 0)
            finally:
                pythoncom.CoUninitialize()
        return folders

    def read_selected_folder(
        self,
        folder_entry_id: str,
        store_id: str,
        date_from: str,
        date_to: str,
        email_filter=None,
        max_emails: int = 10000,
        max_attachment_size: int = 25 * 1024 * 1024,
        max_total_attachment_size: int = 100 * 1024 * 1024,
    ) -> List[dict]:
        """Read matching messages and safe spreadsheet attachments from one selected folder."""
        if win32com is None:
            raise OutlookConnectionError(
                "Outlook Desktop integration requires a Windows host with Outlook installed."
            )
        if not folder_entry_id or len(folder_entry_id) > 4096 or len(store_id) > 4096:
            raise ValueError("Select a valid Outlook folder.")

        parsed_from = self._parse_datetime(date_from)
        parsed_to = self._parse_datetime(date_to)
        if not parsed_from or not parsed_to:
            raise ValueError("Enter a valid From and To date/time.")
        if parsed_to < parsed_from:
            raise ValueError("To date/time must be after From date/time.")
        start_utc = (
            parsed_from.replace(tzinfo=DHAKA_TZ).astimezone(timezone.utc)
            if parsed_from.tzinfo is None
            else parsed_from.astimezone(timezone.utc)
        )
        end_utc = (
            parsed_to.replace(tzinfo=DHAKA_TZ).astimezone(timezone.utc)
            if parsed_to.tzinfo is None
            else parsed_to.astimezone(timezone.utc)
        )

        import tempfile

        records: List[dict] = []
        total_saved_bytes = 0
        scanned_items = 0
        with _outlook_lock:
            pythoncom.CoInitialize()
            try:
                if not self.connect():
                    raise OutlookConnectionError("Failed to connect to Outlook")
                namespace = self.outlook.GetNamespace("MAPI")
                try:
                    folder = namespace.GetFolderFromID(folder_entry_id, store_id) if store_id else namespace.GetFolderFromID(folder_entry_id)
                except Exception as exc:
                    raise FolderNotFoundError("The selected Outlook folder is no longer available. Refresh folders and try again.") from exc

                items = folder.Items
                items.Sort("[ReceivedTime]", True)
                folder_name = str(getattr(folder, "Name", "Selected folder") or "Selected folder")
                with tempfile.TemporaryDirectory(prefix="payment-report-") as temp_dir:
                    for item in items:
                        if len(records) >= max_emails:
                            break
                        if getattr(item, "Class", None) != OUTLOOK_MAIL_ITEM_CLASS:
                            continue
                        scanned_items += 1
                        if scanned_items > 100000:
                            logger.warning("Payment Report stopped after reaching the Outlook scan safety limit")
                            break
                        try:
                            received_time = getattr(item, "ReceivedTime", None)
                        except Exception:
                            continue
                        if not received_time:
                            continue
                        received_utc = (
                            received_time.astimezone(timezone.utc)
                            if received_time.tzinfo is not None
                            else received_time.replace(tzinfo=DHAKA_TZ).astimezone(timezone.utc)
                        )
                        if received_utc > end_utc:
                            continue
                        if received_utc < start_utc:
                            break

                        email_message = self._mail_item_to_email(item, folder_name=folder_name)
                        if not email_message or (email_filter and not email_filter(email_message)):
                            continue

                        attachments = []
                        try:
                            collection = item.Attachments
                            for attachment_index in range(1, collection.Count + 1):
                                attachment = collection.Item(attachment_index)
                                filename = str(getattr(attachment, "FileName", "") or "")
                                suffix = Path(filename).suffix.casefold()
                                if suffix not in {".xlsx", ".csv"}:
                                    continue
                                try:
                                    size = int(getattr(attachment, "Size", 0) or 0)
                                except Exception:
                                    size = 0
                                if size > max_attachment_size or total_saved_bytes + size > max_total_attachment_size:
                                    continue
                                temp_path = Path(temp_dir) / f"attachment-{len(records)}-{attachment_index}{suffix}"
                                try:
                                    attachment.SaveAsFile(str(temp_path))
                                    content = temp_path.read_bytes()
                                except Exception as exc:
                                    logger.info("Could not read a Payment Report attachment (%s): %s", suffix, exc)
                                    continue
                                if len(content) > max_attachment_size or total_saved_bytes + len(content) > max_total_attachment_size:
                                    continue
                                total_saved_bytes += len(content)
                                attachments.append({"filename": filename, "content": content})
                        except Exception as exc:
                            logger.info("Could not enumerate Payment Report attachments: %s", exc)

                        records.append({"email": email_message, "attachments": attachments})
            finally:
                pythoncom.CoUninitialize()
        return records


def read_credit_limit_emails(date_from: str, date_to: str) -> List[Email]:
    """
    Convenience function to read Credit Limit request emails.

    Args:
        date_from: Start date/time string.
        date_to: End date/time string.

    Returns:
        List of Email objects.
    """
    reader = OutlookReader()
    return reader.read_emails(date_from, date_to)


def list_credit_limit_mail_folders() -> List[dict]:
    """Return accessible Outlook mail folders for the Credit Limit folder picker."""
    reader = OutlookReader()
    return reader.list_mail_folders()


def read_selected_credit_limit_emails(
    date_from: str,
    date_to: str,
    selected_folder_ids: List[str],
) -> List[Email]:
    """Read Credit Limit emails only from explicitly selected Outlook folders."""
    reader = OutlookReader()
    return reader.read_selected_folders(date_from, date_to, selected_folder_ids)


def read_inbox_emails(date_from: str, date_to: str) -> List[Email]:
    """
    Convenience function to read emails from the default Inbox.

    Args:
        date_from: Start date/time string.
        date_to: End date/time string.

    Returns:
        List of Email objects.
    """
    reader = OutlookReader()
    return reader.read_inbox_emails(date_from, date_to)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Read Credit Limit emails from Outlook")
    parser.add_argument("--from", dest="date_from", required=True, help="Start date (DD-MM-YYYY HH:MM)")
    parser.add_argument("--to", dest="date_to", required=True, help="End date (DD-MM-YYYY HH:MM)")

    args = parser.parse_args()

    try:
        emails = read_credit_limit_emails(args.date_from, args.date_to)
        print(f"\nTotal emails found: {len(emails)}")
        for i, email in enumerate(emails[:5], 1):
            print(f"\n{i}. Subject: {email.subject}")
            print(f"   From: {email.sender_email}")
            print(f"   Received: {email.received_time}")
            print(f"   Body preview: {email.body[:100]}...")
    except Exception as e:
        print(f"Error: {e}")

