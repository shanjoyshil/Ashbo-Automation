"""Service layer for IR Report (Evening): Outlook reading, caching, and Excel export."""

from __future__ import annotations

import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import pandas as pd
from openpyxl.utils import get_column_letter

from core.config import DATA_DIR
from core.job_store import load_cached_run, load_job, save_cached_run, save_job
from core.report_generators import (
    _EXCEL_BORDER,
    _EXCEL_DATA_FONT,
    _EXCEL_HEADER_ALIGN,
    _EXCEL_HEADER_FILL,
    _EXCEL_HEADER_FONT,
    _EXCEL_NUM_ALIGN,
    _EXCEL_TEXT_ALIGN,
    format_display_value,
    prepare_numeric_dataframe,
)
from infrastructure.outlook.reader import OutlookReader
from processes.ir_evening.parser import parse_evening_emails

logger = logging.getLogger(__name__)

# In-memory cache of evening runs keyed by run_id (bounded to recent runs)
_EVENING_RUN_CACHE: Dict[str, Dict[str, Any]] = {}
_EVENING_JOBS: Dict[str, Dict[str, Any]] = {}
_JOB_LOCK = threading.Lock()
_MAX_CACHED_RUNS = 20


def _parse_window_datetime(raw: Any) -> Optional[datetime]:
    """Parse report date_from/date_to strings into naive datetimes."""
    val = str(raw or "").strip()
    if not val:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        "%d-%b-%Y %I:%M %p",
        "%d-%b-%Y %H:%M",
        "%d-%b-%Y",
        "%d-%m-%Y %H:%M",
    ):
        try:
            return datetime.strptime(val, fmt)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(val)
        return parsed.replace(tzinfo=None)
    except ValueError:
        return None


def _filter_emails_for_report_window(emails: List[Any], date_from: Any, date_to: Any) -> List[Any]:
    """Keep only emails whose received timestamp falls inside the report window.

    Outlook timestamps are stored as UTC-aware instants; compare them in UTC
    against the requested date_from/date_to window so boundary mails do not leak
    into the report under the previous/next business date.
    """
    start = _parse_window_datetime(date_from)
    end = _parse_window_datetime(date_to)
    if not start or not end:
        return emails

    filtered: List[Any] = []
    for email in emails:
        received = getattr(email, "received_time", None)
        if received is None:
            filtered.append(email)
            continue
        if getattr(received, "tzinfo", None) is not None:
            received_cmp = received.astimezone(timezone.utc).replace(tzinfo=None)
        else:
            received_cmp = received
        if start <= received_cmp <= end:
            filtered.append(email)
    return filtered


def _style_worksheet(ws, df: pd.DataFrame) -> None:
    """Apply consistent bordered table formatting and Number Mode on an openpyxl worksheet."""
    col_count = len(df.columns)
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = _EXCEL_HEADER_FONT
        cell.fill = _EXCEL_HEADER_FILL
        cell.alignment = _EXCEL_HEADER_ALIGN
        cell.border = _EXCEL_BORDER

    max_row = ws.max_row or 1
    for row in ws.iter_rows(min_row=2, max_row=max_row, min_col=1, max_col=col_count):
        for cell in row:
            cell.border = _EXCEL_BORDER
            cell.font = _EXCEL_DATA_FONT
            val = cell.value
            if isinstance(val, int) and not isinstance(val, bool):
                cell.number_format = "0"
                cell.alignment = _EXCEL_NUM_ALIGN
            elif isinstance(val, float):
                cell.number_format = "General"
                cell.alignment = _EXCEL_NUM_ALIGN
            else:
                cell.number_format = "@"
                cell.alignment = _EXCEL_TEXT_ALIGN

    sample_df = df.head(500)
    for col_idx, col_name in enumerate(df.columns, start=1):
        s = sample_df[col_name].dropna().map(lambda v: format_display_value(v)[0])
        max_val_len = int(s.str.len().max()) if not s.empty else 0
        col_width = min(max(max(max_val_len, len(str(col_name))) + 4, 12), 55)
        ws.column_dimensions[get_column_letter(col_idx)].width = col_width


def export_evening_excel(report_data: Dict[str, Any], output_path: Path) -> Path:
    """
    Export the 3 IR Report (Evening) sections into a styled, bordered 3-sheet Excel workbook.
    All MSISDNs and serial numbers are stored as native integers with '0' number format;
    16-digit card numbers stay exact without losing precision.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    prepaid_cols = ["SL", "MSISDN", "Regards Name", "Subject", "Time"]
    prepaid_records = [
        {
            "SL": r.get("sl"),
            "MSISDN": r.get("msisdn"),
            "Regards Name": r.get("regards_name", ""),
            "Subject": r.get("subject", ""),
            "Time": r.get("received_time", ""),
        }
        for r in report_data.get("prepaid_rows", [])
    ]

    postpaid_cols = ["SL", "MSISDN", "Bank Name", "Regards Name", "Subject", "Time"]
    postpaid_records = [
        {
            "SL": r.get("sl"),
            "MSISDN": r.get("msisdn"),
            "Bank Name": r.get("bank_name", ""),
            "Regards Name": r.get("regards_name", ""),
            "Subject": r.get("subject", ""),
            "Time": r.get("received_time", ""),
        }
        for r in report_data.get("postpaid_rows", [])
    ]

    combined_cols = [
        "SL",
        "Type",
        "MSISDN",
        "Card Number",
        "Expiry Date (MM--YY)",
        "Bank Name",
        "Time",
    ]
    combined_records = [
        {
            "SL": r.get("sl"),
            "Type": r.get("source_type", ""),
            "MSISDN": r.get("msisdn"),
            "Card Number": r.get("card_number", ""),
            "Expiry Date (MM--YY)": r.get("expiry_date", ""),
            "Bank Name": r.get("bank_name", ""),
            "Time": r.get("received_time", ""),
        }
        for r in report_data.get("postpaid_and_card_rows", [])
    ]

    sheets = [
        ("Prepaid Activation", prepare_numeric_dataframe(pd.DataFrame(prepaid_records, columns=prepaid_cols))),
        ("Postpaid Activation", prepare_numeric_dataframe(pd.DataFrame(postpaid_records, columns=postpaid_cols))),
        ("Postpaid & Card Update", prepare_numeric_dataframe(pd.DataFrame(combined_records, columns=combined_cols))),
    ]

    with pd.ExcelWriter(str(output_path), engine="openpyxl") as writer:
        for sheet_name, df in sheets:
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]
            _style_worksheet(ws, df)

    return output_path


class IREveningService:
    """Orchestrates reading Outlook emails for a date and generating IR Evening reports."""

    def __init__(self, reader_factory=OutlookReader):
        self._reader_factory = reader_factory

    def check_connection(self) -> Dict[str, Any]:
        """Check live Outlook desktop COM connection and return account + folder counts."""
        reader = self._reader_factory()
        return reader.get_connection_info()

    def run_report(
        self,
        report_date: str = "",
        scope: str = "inbox_sent",
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        start_time: str = "00:00",
        end_time: str = "23:59",
        rules: Optional[Dict[str, Any]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Scan Outlook emails for date range or report_date and classify into 3 sections."""
        clean_start_time = (start_time or "00:00").strip()
        clean_end_time = (end_time or "23:59").strip()
        if not date_from:
            date_from = f"{report_date} {clean_start_time}".strip()
        if not date_to:
            date_to = f"{report_date} {clean_end_time}".strip()

        reader = self._reader_factory()
        stats_meta: Dict[str, Any] = {
            "connected": True,
            "account": "Connected Outlook",
            "folder_stats": [],
            "folders_count": 0,
        }
        if hasattr(reader, "read_date_scope_with_stats"):
            read_res = reader.read_date_scope_with_stats(
                date_from,
                date_to,
                scope=scope,
                progress_callback=progress_callback,
            )
            if isinstance(read_res, dict) and "emails" in read_res:
                emails = read_res["emails"]
                stats_meta = {
                    "connected": bool(read_res.get("connected", True)),
                    "account": read_res.get("account", "Connected Outlook"),
                    "folder_stats": read_res.get("folder_stats", []),
                    "folders_count": read_res.get("folders_count", 0),
                }
            else:
                emails = read_res
        else:
            emails = reader.read_date_scope_emails(date_from, date_to, scope=scope)

        if progress_callback:
            progress_callback(
                {
                    "stage": "parsing",
                    "account": stats_meta["account"],
                    "emails_read": len(emails),
                    "folder_stats": stats_meta["folder_stats"],
                    "folders_count": stats_meta["folders_count"],
                }
            )

        emails = _filter_emails_for_report_window(emails, date_from, date_to)
        parsed = parse_evening_emails(emails, rules=rules)

        # Build clean report_date label if not passed
        display_date = report_date
        if not display_date:
            display_date = f"{date_from} to {date_to}"

        run_id = uuid.uuid4().hex[:12]
        result: Dict[str, Any] = {
            "run_id": run_id,
            "report_date": display_date,
            "date_from": date_from,
            "date_to": date_to,
            "start_time": clean_start_time,
            "end_time": clean_end_time,
            "scope": scope,
            "generated_at": datetime.now().strftime("%Y-%m-%d %I:%M:%S %p"),
            "outlook_connected": stats_meta["connected"],
            "outlook_account": stats_meta["account"],
            "folder_stats": stats_meta["folder_stats"],
            "folders_count": stats_meta["folders_count"],
            **parsed,
        }

        _EVENING_RUN_CACHE[run_id] = result
        while len(_EVENING_RUN_CACHE) > _MAX_CACHED_RUNS:
            oldest_key = next(iter(_EVENING_RUN_CACHE))
            _EVENING_RUN_CACHE.pop(oldest_key, None)
        try:
            save_cached_run("ir_evening", run_id, result)
        except Exception as exc:
            logger.warning(f"Failed to persist IR Evening run {run_id}: {exc}")

        return result

    def start_async_job(
        self,
        report_date: str = "",
        scope: str = "inbox_sent",
        start_time: str = "00:00",
        end_time: str = "23:59",
        rules: Optional[Dict[str, Any]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> str:
        """Start an async background Outlook scan job and return its job_id."""
        job_id = uuid.uuid4().hex[:12]
        with _JOB_LOCK:
            _EVENING_JOBS[job_id] = {
                "job_id": job_id,
                "status": "running",
                "stage": "connecting",
                "message": "Connecting to local Microsoft Outlook...",
                "report_date": report_date or f"{date_from} to {date_to}",
                "date_from": date_from,
                "date_to": date_to,
                "scope": scope,
                "account": "",
                "current_folder": "",
                "folders_done": 0,
                "total_folders": 0,
                "emails_read": 0,
                "folder_stats": [],
                "data": None,
                "error": None,
            }
            while len(_EVENING_JOBS) > _MAX_CACHED_RUNS:
                oldest = next(iter(_EVENING_JOBS))
                _EVENING_JOBS.pop(oldest, None)

        def _on_progress(info: Dict[str, Any]) -> None:
            with _JOB_LOCK:
                job = _EVENING_JOBS.get(job_id)
                if not job:
                    return
                stage = info.get("stage", "scanning")
                account = info.get("account", job["account"])
                cur = info.get("current_folder", "")
                done = info.get("folders_done", job["folders_done"])
                tot = info.get("total_folders", job["total_folders"])
                read_cnt = info.get("emails_read", job["emails_read"])
                if stage == "connected":
                    msg = f"Connected to {account}. Preparing {tot} folder(s)..."
                elif stage == "scanning":
                    msg = f"Reading '{cur}' ({done + 1}/{tot})... {read_cnt} mail(s) read so far"
                elif stage == "parsing":
                    msg = f"Read {read_cnt} mail(s). Classifying Prepaid, Postpaid & Card Updates..."
                else:
                    msg = "Processing Outlook mails..."
                job.update(
                    {
                        "stage": stage,
                        "message": msg,
                        "account": account,
                        "current_folder": cur,
                        "folders_done": done,
                        "total_folders": tot,
                        "emails_read": read_cnt,
                        "folder_stats": info.get("folder_stats", job["folder_stats"]),
                    }
                )

        def _worker() -> None:
            try:
                result = self.run_report(
                    report_date=report_date,
                    scope=scope,
                    progress_callback=_on_progress,
                    start_time=start_time,
                    end_time=end_time,
                    rules=rules,
                    date_from=date_from,
                    date_to=date_to,
                )
                with _JOB_LOCK:
                    job = _EVENING_JOBS.get(job_id)
                    if job:
                        job.update(
                            {
                                "status": "completed",
                                "stage": "completed",
                                "message": (
                                    f"Connected ({result.get('outlook_account', '')}) — Read "
                                    f"{result.get('total_scanned', 0)} mail(s), matched "
                                    f"{result.get('matched_emails', 0)}."
                                ),
                                "account": result.get("outlook_account", ""),
                                "folders_done": result.get("folders_count", 0),
                                "total_folders": result.get("folders_count", 0),
                                "emails_read": result.get("total_scanned", 0),
                                "folder_stats": result.get("folder_stats", []),
                                "data": result,
                            }
                        )
                        try:
                            save_job("ir_evening", job_id, dict(job), status="completed")
                        except Exception as persist_exc:
                            logger.warning(f"Failed to persist IR Evening job {job_id}: {persist_exc}")
            except Exception as exc:
                logger.exception("Async IR Evening Outlook job failed")
                with _JOB_LOCK:
                    job = _EVENING_JOBS.get(job_id)
                    if job:
                        job.update(
                            {
                                "status": "error",
                                "stage": "error",
                                "message": str(exc),
                                "error": str(exc),
                            }
                        )
                        try:
                            save_job("ir_evening", job_id, dict(job), status="error")
                        except Exception as persist_exc:
                            logger.warning(f"Failed to persist IR Evening error job {job_id}: {persist_exc}")

        threading.Thread(target=_worker, daemon=True).start()
        return job_id

    @staticmethod
    def get_job_status(job_id: str) -> Optional[Dict[str, Any]]:
        with _JOB_LOCK:
            job = _EVENING_JOBS.get(job_id)
            if job:
                return dict(job)
        try:
            persisted = load_job("ir_evening", job_id)
            if persisted:
                return persisted
        except Exception as exc:
            logger.warning(f"Failed to load persisted IR Evening job {job_id}: {exc}")
        return None

    @staticmethod
    def get_cached_run(run_id: str) -> Optional[Dict[str, Any]]:
        cached = _EVENING_RUN_CACHE.get(run_id)
        if cached is not None:
            return cached
        try:
            persisted = load_cached_run("ir_evening", run_id)
            if persisted:
                _EVENING_RUN_CACHE[run_id] = persisted
                return persisted
        except Exception as exc:
            logger.warning(f"Failed to load persisted IR Evening run {run_id}: {exc}")
        return None

    @staticmethod
    def get_output_path(report_date: str, run_id: str) -> Path:
        out_dir = Path(DATA_DIR) / "ir_evening_exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_date = re.sub(r"[^\w\-]+", "_", str(report_date or "report").strip())
        return out_dir / f"IR_Report_Evening_{safe_date}_{run_id[:6]}.xlsx"
