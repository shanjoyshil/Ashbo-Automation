"""Outlook attachment summarization and workbook generation for Payment Report."""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import logging
import re
import zipfile
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from openpyxl import Workbook, load_workbook
from werkzeug.utils import secure_filename

from core.config import DATA_DIR
from core.models import Email
from infrastructure.outlook.reader import OutlookReader
from processes.payment.payment_report_rules import current_message_text, matches_payment_report_email

logger = logging.getLogger(__name__)
DHAKA_TZ = ZoneInfo("Asia/Dhaka")
PAYMENT_REPORT_TEMPLATE = Path(__file__).with_name("payment_report_template.xlsx")
PAYMENT_REPORT_OUTPUT_DIR = DATA_DIR / "payment" / "reports" / "outlook"
MAX_ATTACHMENT_SIZE = 25 * 1024 * 1024
MAX_EMAILS_PER_RUN = 10000
REQUIRED_HEADERS = {"MSISDN", "PAYMENT AMOUNT"}
REPORT_HEADER_ROW = 5
REPORT_FIRST_DATA_ROW = 6


def parse_report_range(date_from: str, date_to: str) -> tuple[datetime, datetime]:
    try:
        start = datetime.fromisoformat(str(date_from))
        end = datetime.fromisoformat(str(date_to))
    except (TypeError, ValueError) as exc:
        raise ValueError("Enter a valid From and To date/time.") from exc
    if start.tzinfo is None:
        start = start.replace(tzinfo=DHAKA_TZ)
    else:
        start = start.astimezone(DHAKA_TZ)
    if end.tzinfo is None:
        end = end.replace(tzinfo=DHAKA_TZ)
    else:
        end = end.astimezone(DHAKA_TZ)
    if end < start:
        raise ValueError("To date/time must be after From date/time.")
    if end - start > timedelta(days=366):
        raise ValueError("Payment Report date ranges cannot exceed 366 days.")
    return start, end


def _normalize_header(value: Any) -> str:
    return " ".join(str(value or "").replace("\n", " ").split()).upper()


def _rows_from_xlsx(content: bytes) -> list[dict[str, Any]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > 2000 or sum(member.file_size for member in members) > 100 * 1024 * 1024:
                raise ValueError("Excel attachment expands beyond the supported size limit.")
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("Excel attachment is not a valid workbook.") from exc
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        for worksheet in workbook.worksheets:
            header_row = None
            headers = []
            for row_index, row in enumerate(worksheet.iter_rows(min_row=1, max_row=min(worksheet.max_row, 20), values_only=True), start=1):
                candidate = [_normalize_header(value) for value in row]
                if REQUIRED_HEADERS.issubset(set(candidate)):
                    header_row = row_index
                    headers = candidate
                    break
            if header_row is None:
                continue
            parsed = []
            for values in worksheet.iter_rows(min_row=header_row + 1, values_only=True):
                if not any(value is not None for value in values):
                    continue
                parsed.append({headers[index]: value for index, value in enumerate(values[:len(headers)]) if headers[index]})
            return parsed
        raise ValueError("No worksheet contains MSISDN and Payment Amount columns.")
    finally:
        workbook.close()


def _rows_from_csv(content: bytes) -> list[dict[str, Any]]:
    decoded = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            decoded = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        raise ValueError("CSV attachment encoding is not supported.")
    reader = csv.DictReader(io.StringIO(decoded))
    if not reader.fieldnames:
        raise ValueError("CSV attachment has no header row.")
    headers = [_normalize_header(value) for value in reader.fieldnames]
    if not REQUIRED_HEADERS.issubset(set(headers)):
        raise ValueError("CSV must include MSISDN and Payment Amount columns.")
    rows = []
    for source_row in reader:
        rows.append({headers[index]: value for index, value in enumerate(source_row.values()) if index < len(headers) and headers[index]})
    return rows


def _decimal_value(value: Any) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError("Payment Amount is missing or invalid.")
    text = str(value).strip().replace(",", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    text = re.sub(r"[^0-9.\-]", "", text)
    try:
        result = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Payment Amount is missing or invalid.") from exc
    if not result.is_finite():
        raise ValueError("Payment Amount is missing or invalid.")
    return result


def _text_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _date_value(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return datetime.combine(value.date(), time.min)
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = _text_value(value)
    if text.isdigit() and len(text) == 8:
        try:
            return datetime.strptime(text, "%Y%m%d")
        except ValueError:
            return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%m-%y", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[:10], fmt)
        except ValueError:
            continue
    return None


def _mode(values: list[str]) -> str:
    cleaned = [value for value in values if value]
    return Counter(cleaned).most_common(1)[0][0] if cleaned else ""


def _summary_sheet_rows(content: bytes) -> list[dict[str, Any]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > 2000 or sum(member.file_size for member in members) > 100 * 1024 * 1024:
                raise ValueError("Excel attachment expands beyond the supported size limit.")
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("Excel attachment is not a valid workbook.") from exc
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        for worksheet in workbook.worksheets:
            headers = None
            header_row = 0
            for row_index, row in enumerate(worksheet.iter_rows(min_row=1, max_row=min(worksheet.max_row, 30), values_only=True), start=1):
                candidate = [_normalize_header(value) for value in row]
                if {"BANK FILE NAME", "RECORDS", "AMOUNT (BDT)"}.issubset(set(candidate)):
                    headers = candidate
                    header_row = row_index
                    break
            if headers is None:
                continue

            parsed = []
            for values in worksheet.iter_rows(min_row=header_row + 1, values_only=True):
                row = {headers[index]: value for index, value in enumerate(values[:len(headers)]) if headers[index]}
                bank_file = _text_value(row.get("BANK FILE NAME"))
                if not bank_file or bank_file.casefold() == "total":
                    continue
                try:
                    records = int(_decimal_value(row.get("RECORDS")))
                    amount = _decimal_value(row.get("AMOUNT (BDT)"))
                except (ValueError, TypeError, InvalidOperation):
                    continue
                if records < 0:
                    continue
                parsed.append({"filename": bank_file, "records": records, "amount": amount})
            if parsed:
                return parsed
        return []
    finally:
        workbook.close()


def _email_body_detail(email_message) -> dict[str, Any]:
    """Parse the current email's yellow detail row into report-template fields."""
    plain = current_message_text(email_message)
    markup = str(getattr(email_message, "html_body", "") or "")
    markup = re.split(r"(?is)<blockquote\b|<div\b[^>]*(?:gmail_quote|divrplyfwdmsg)", markup, maxsplit=1)[0]
    source_rows = []
    for row_match in re.finditer(r"(?is)<tr\b[^>]*>(.*?)</tr>", markup):
        cells = [
            html.unescape(re.sub(r"(?is)<[^>]*>", " ", cell)).strip()
            for cell in re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", row_match.group(1))
        ]
        if len(cells) >= 12:
            source_rows.append(cells)
    if not source_rows:
        for line in plain.splitlines():
            cells = [part.strip() for part in line.split("\t")]
            if len(cells) < 12:
                cells = [part.strip() for part in re.split(r"\s{2,}|\s*\|\s*", line) if part.strip()]
            if len(cells) >= 12:
                source_rows.append(cells)

    for cells in source_rows:
        if not re.fullmatch(r"\d{1,2}-\d{1,2}-\d{2,4}", cells[0]):
            continue
        try:
            amount = _decimal_value(cells[4])
        except ValueError:
            continue
        return {
            "payment_location": cells[1],
            "account_no": cells[2],
            "filename": cells[3],
            "amount": amount,
            "updated_amount": amount,
            "payment_type": cells[5],
            "instrument": cells[6],
            "cq_date": _date_value(cells[7]),
            "issuing_bank": cells[8],
            "bank_clearance_date": _date_value(cells[9]),
            "deposit_bank": cells[10],
            "rbm_update_date": _date_value(cells[11]),
        }
    return {}


def summarize_payment_attachment(filename: str, content: bytes) -> dict[str, Any]:
    extension = Path(filename).suffix.casefold()
    if extension == ".xlsx":
        summary_rows = _summary_sheet_rows(content)
        if summary_rows:
            return {
                "signature": hashlib.sha256(json.dumps(
                    [{"filename": row["filename"], "records": row["records"], "amount": str(row["amount"])} for row in summary_rows],
                    sort_keys=True,
                ).encode("utf-8")).hexdigest(),
                "summary_sheet": True,
                "summary_rows": summary_rows,
            }
        source_rows = _rows_from_xlsx(content)
    elif extension == ".csv":
        source_rows = _rows_from_csv(content)
    else:
        raise ValueError("Only .xlsx and .csv payment attachments are supported.")

    valid_rows = []
    for source_row in source_rows:
        msisdn = _text_value(source_row.get("MSISDN"))
        if not msisdn:
            continue
        amount = _decimal_value(source_row.get("PAYMENT AMOUNT"))
        valid_rows.append({
            "msisdn": msisdn,
            "amount": amount,
            "payment_method": _text_value(source_row.get("PAYMENT METHOD")),
            "bank_name": _text_value(source_row.get("BANK NAME")),
            "bank_branch": _text_value(source_row.get("BANK BRANCH NAME")),
            "card_type": _text_value(source_row.get("CARD TYPE")),
            "check_number": _text_value(source_row.get("CHECK NUMBER")),
            "check_date": _date_value(source_row.get("CHECK DATE")),
            "remarks": _text_value(source_row.get("REMARKS")),
        })
    if not valid_rows:
        raise ValueError("Payment attachment contains no rows with an MSISDN.")

    signature_rows = [
        {
            "msisdn": row["msisdn"],
            "amount": str(row["amount"]),
            "payment_method": row["payment_method"],
            "bank_name": row["bank_name"],
            "card_type": row["card_type"],
            "check_number": row["check_number"],
            "check_date": row["check_date"].isoformat() if row["check_date"] else "",
        }
        for row in valid_rows
    ]
    signature = hashlib.sha256(json.dumps(sorted(signature_rows, key=lambda row: json.dumps(row, sort_keys=True)), sort_keys=True).encode("utf-8")).hexdigest()

    payment_methods = [row["payment_method"] for row in valid_rows]
    payment_method = _mode(payment_methods)
    payment_type = "Robi AIR TIME" if payment_method == "2001" else (payment_method or "Robi AIR TIME")
    card_type = _mode([row["card_type"] for row in valid_rows]).casefold()
    if "credit card" in card_type or card_type == "card":
        instrument = "CrCARD"
    elif "cash" in card_type or any("cash" in method.casefold() for method in payment_methods):
        instrument = "Cash"
    else:
        instrument = _mode([row["check_number"] for row in valid_rows]) or _mode(payment_methods)

    check_dates = [row["check_date"].date().isoformat() for row in valid_rows if row["check_date"]]
    check_date = datetime.fromisoformat(_mode(check_dates)) if check_dates else None
    banks = [row["bank_name"] for row in valid_rows]
    bank = _mode(banks)
    is_card = instrument == "CrCARD"
    return {
        "signature": signature,
        "filename": Path(filename).stem,
        "account_no": "IR",
        "total_msisdn": len({row["msisdn"] for row in valid_rows}),
        "payment_location": "IR TEAM",
        "payment_type": payment_type,
        "instrument": instrument,
        "cq_date": check_date,
        "amount": sum((row["amount"] for row in valid_rows), Decimal("0")),
        "updated_amount": sum((row["amount"] for row in valid_rows), Decimal("0")),
        "rejected_amount": None,
        "crc_remarks_amount": None,
        "issuing_bank": "" if is_card else bank,
        "deposit_bank": bank if is_card else "",
        "bank_clearance_date": None,
        "rbm_update_date": None,
    }


def _as_report_date(value: datetime | None) -> datetime | None:
    if not value:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(DHAKA_TZ)
    return datetime.combine(value.date(), time.min)


def _excel_safe_value(value: Any) -> Any:
    if isinstance(value, str):
        value = value[:32767]
        if value.startswith(("=", "+", "-", "@")):
            return f"'{value}"
    return value


def _format_range_label(start: datetime, end: datetime) -> str:
    if start.date() == end.date():
        return f"Dated_{start:%d/%m/%Y}"
    return f"Dated_{start:%d/%m/%Y %H:%M} - {end:%d/%m/%Y %H:%M}"


def write_payment_report(rows: list[dict[str, Any]], date_from: str, date_to: str, output_path: Path) -> Path:
    start, end = parse_report_range(date_from, date_to)
    summary_reports = [row for row in rows if row.get("summary_sheet")]
    detail_rows = [row for row in rows if not row.get("summary_sheet")]
    if summary_reports:
        if detail_rows and not PAYMENT_REPORT_TEMPLATE.is_file():
            raise FileNotFoundError("Payment Report workbook template is missing.")
        workbook = load_workbook(PAYMENT_REPORT_TEMPLATE) if detail_rows else Workbook()
        worksheet = workbook.create_sheet("Summary Sheet", 0) if detail_rows else workbook.active
        worksheet.title = "Summary Sheet"
        worksheet.append(["Summary Sheet"])
        worksheet.append([f"For the date of {start:%b %d, %Y}"])
        worksheet.append([])
        worksheet.append(["Sl", "Bank File Name", "Records", "Amount (BDT)"])
        for index, report_row in enumerate(summary_reports, start=1):
            for summary in report_row["summary_rows"]:
                worksheet.append([index, _excel_safe_value(summary["filename"]), summary["records"], float(summary["amount"])])
                index += 1
        last_data_row = worksheet.max_row
        worksheet.append(["", "Total", f"=SUM(C5:C{last_data_row})", f"=SUM(D5:D{last_data_row})"])
        worksheet.column_dimensions["A"].width = 8
        worksheet.column_dimensions["B"].width = 42
        worksheet.column_dimensions["C"].width = 14
        worksheet.column_dimensions["D"].width = 20
        for row_index in range(5, worksheet.max_row + 1):
            worksheet.cell(row_index, 4).number_format = "#,##0.00"
        worksheet.freeze_panes = "A5"
        if not detail_rows:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            workbook.save(output_path)
            return output_path
        worksheet = workbook[workbook.sheetnames[-1]]
        rows = detail_rows
    else:
        if not PAYMENT_REPORT_TEMPLATE.is_file():
            raise FileNotFoundError("Payment Report workbook template is missing.")
        workbook = load_workbook(PAYMENT_REPORT_TEMPLATE)
        worksheet = workbook[workbook.sheetnames[0]]

    for row_index in range(REPORT_FIRST_DATA_ROW, worksheet.max_row + 1):
        for cell in worksheet[row_index]:
            cell.value = None

    worksheet.cell(3, 5).value = _format_range_label(start, end)
    for row_index, report_row in enumerate(rows, start=REPORT_FIRST_DATA_ROW):
        if row_index > REPORT_FIRST_DATA_ROW:
            for column_index in range(1, worksheet.max_column + 1):
                source = worksheet.cell(REPORT_FIRST_DATA_ROW, column_index)
                target = worksheet.cell(row_index, column_index)
                if source.has_style:
                    target._style = source._style
                if source.number_format:
                    target.number_format = source.number_format
                if source.alignment:
                    target.alignment = source.alignment
            if worksheet.row_dimensions[REPORT_FIRST_DATA_ROW].height:
                worksheet.row_dimensions[row_index].height = worksheet.row_dimensions[REPORT_FIRST_DATA_ROW].height
        received_date = _as_report_date(report_row.get("received_time"))
        values = [
            row_index - REPORT_FIRST_DATA_ROW + 1,
            report_row["filename"],
            report_row["account_no"],
            report_row["total_msisdn"],
            report_row["payment_location"],
            report_row["payment_type"],
            report_row["instrument"],
            report_row.get("cq_date"),
            float(report_row["amount"]),
            float(report_row["updated_amount"]),
            report_row["rejected_amount"],
            report_row["crc_remarks_amount"],
            report_row["issuing_bank"],
            report_row["deposit_bank"],
            report_row.get("bank_clearance_date") or received_date,
            report_row.get("rbm_update_date") or received_date,
            report_row["payment_ref"],
        ]
        for column_index, value in enumerate(values, start=1):
            worksheet.cell(row_index, column_index).value = _excel_safe_value(value)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path


class PaymentReportProcess:
    """Read matching Outlook messages and summarize supported payment attachments."""

    def __init__(self, output_dir: Path | None = None, reader: OutlookReader | None = None):
        self.output_dir = Path(output_dir) if output_dir else PAYMENT_REPORT_OUTPUT_DIR
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.reader = reader or OutlookReader()

    def list_folders(self) -> list[dict[str, str]]:
        return self.reader.list_mail_folders()

    def generate(
        self,
        folder_entry_id: str,
        store_id: str,
        date_from: str,
        date_to: str,
        output_filename: str,
        rules: dict[str, list[str]],
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        max_emails: int = MAX_EMAILS_PER_RUN,
    ) -> dict[str, Any]:
        parse_report_range(date_from, date_to)
        if not isinstance(max_emails, int) or isinstance(max_emails, bool) or not 1 <= max_emails <= MAX_EMAILS_PER_RUN:
            raise ValueError(f"Maximum emails must be between 1 and {MAX_EMAILS_PER_RUN}.")
        if progress_callback:
            progress_callback({"stage": "reading", "message": "Reading messages from the selected Outlook folder…", "progress": 10})
        messages = self.reader.read_selected_folder(
            folder_entry_id,
            store_id,
            date_from,
            date_to,
            email_filter=lambda message: matches_payment_report_email(message, rules),
            max_emails=max_emails,
        )

        report_rows = []
        seen_signatures = set()
        skipped_attachments = 0
        attachment_count = 0
        total_messages = len(messages)
        for message_index, record in enumerate(messages, start=1):
            email_message: Email = record["email"]
            body_detail = _email_body_detail(email_message)
            for attachment in record.get("attachments", []):
                attachment_count += 1
                filename = str(attachment.get("filename") or "")
                if Path(filename).suffix.casefold() not in {".xlsx", ".csv"}:
                    continue
                try:
                    summary = summarize_payment_attachment(filename, attachment["content"])
                except (ValueError, OSError, KeyError) as exc:
                    logger.info("Skipping unsupported Payment Report attachment (%s): %s", Path(filename).suffix, exc)
                    skipped_attachments += 1
                    continue
                signature = summary["signature"]
                if signature in seen_signatures:
                    continue
                seen_signatures.add(signature)
                if summary.get("summary_sheet"):
                    summary["received_time"] = email_message.received_time
                    summary["payment_ref"] = (email_message.sender_email.split("@", 1)[0].split(".", 1)[0] or "").upper()
                    summary["body_detail"] = body_detail
                    report_rows.append(summary)
                    continue
                summary["received_time"] = email_message.received_time
                summary["payment_ref"] = (email_message.sender_email.split("@", 1)[0].split(".", 1)[0] or "").upper()
                if body_detail:
                    summary.update({key: value for key, value in body_detail.items() if value not in (None, "")})
                report_rows.append(summary)
            if progress_callback:
                progress_callback({
                    "stage": "processing",
                    "message": f"Checking matching email attachments ({message_index}/{total_messages})…",
                    "progress": min(85, 15 + int(70 * message_index / max(total_messages, 1))),
                })

        if not report_rows:
            return {
                "email_count": total_messages,
                "attachment_count": attachment_count,
                "report_rows": 0,
                "skipped_attachments": skipped_attachments,
                "filename": "",
                "output_path": "",
                "message": "No matching email attachments contained supported MSISDN and Payment Amount data.",
            }

        body_report_rows = []
        for summary_report in report_rows:
            details = summary_report.get("body_detail") or {}
            if not summary_report.get("summary_sheet") or not details:
                continue
            for summary_row in summary_report.get("summary_rows", []):
                body_report_rows.append({
                    **details,
                    "total_msisdn": summary_row["records"],
                    "rejected_amount": None,
                    "crc_remarks_amount": None,
                    "received_time": summary_report.get("received_time"),
                    "payment_ref": summary_report.get("payment_ref", ""),
                })
        report_rows.extend(body_report_rows)

        filename = secure_filename(Path(output_filename or "payment_report.xlsx").name)
        if not filename:
            filename = "payment_report.xlsx"
        if not filename.casefold().endswith(".xlsx"):
            filename = f"{filename}.xlsx"
        output_path = self.output_dir / filename
        if output_path.exists():
            output_path = self.output_dir / f"{output_path.stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

        if progress_callback:
            progress_callback({"stage": "exporting", "message": "Writing the workbook in the supplied report layout…", "progress": 92})
        write_payment_report(report_rows, date_from, date_to, output_path)
        return {
            "email_count": total_messages,
            "attachment_count": attachment_count,
            "report_rows": len(report_rows),
            "skipped_attachments": skipped_attachments,
            "filename": output_path.name,
            "output_path": str(output_path.resolve()),
            "message": "Payment Report is ready to download.",
        }
