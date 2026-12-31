"""
Master Payment Database & Format Template Manager.

Handles:
- Uploading, parsing, and caching the Master Payment Database (Excel/CSV)
- Column discovery: CHQ Amount, Payment Type (Cash, Card, FTR, CHQ), Company Name, Bank, CHQ No
- Searching by Amount (CHQ Amount) and Company Name
- Managing operation format templates (Cash, Card, FTR, CHQ)
"""

import json
import logging
import re
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
import pandas as pd

from core.config import DATA_DIR
from core.storage import atomic_write_json
from processes.payment.collection_processor import normalize_amount, normalize_msisdn

logger = logging.getLogger(__name__)

PAYMENT_DIR = DATA_DIR / "payment"
PAYMENT_DB_DIR = PAYMENT_DIR / "database"
PAYMENT_TEMPLATES_DIR = PAYMENT_DIR / "templates"
PAYMENT_PROCESSED_DIR = PAYMENT_DIR / "processed"

for d in (PAYMENT_DIR, PAYMENT_DB_DIR, PAYMENT_TEMPLATES_DIR, PAYMENT_PROCESSED_DIR):
    d.mkdir(parents=True, exist_ok=True)


OPERATION_TYPES = ["FTR", "CHQ", "Cash", "Card"]

STANDARD_OUTPUT_COLUMNS = [
    "MSISDN", "Account Type", "Payment Method", "Payment Amount", "Remarks",
    "Reason Code", "Bank Name", "Bank Branch Name", "Card Holder Name",
    "Card Type", "Credit Card Number", "Check Number", "Check Date", "Account Holder Name"
]

DEFAULT_TEMPLATE_COLUMNS = {
    "FTR": STANDARD_OUTPUT_COLUMNS,
    "CHQ": STANDARD_OUTPUT_COLUMNS,
    "Cash": STANDARD_OUTPUT_COLUMNS,
    "Card": STANDARD_OUTPUT_COLUMNS,
}


class PaymentDatabaseManager:
    """Manages the Master Payment Database and search operations."""

    DB_FILE_PATH = PAYMENT_DB_DIR / "Payment_Database.xlsx"
    DB_META_FILE = PAYMENT_DB_DIR / "db_metadata.json"
    TEMPLATES_META_FILE = PAYMENT_TEMPLATES_DIR / "templates_meta.json"

    def __init__(self):
        self._ensure_default_templates()

    def _ensure_default_templates(self) -> None:
        """Create standard production Excel templates for CHQ, Cash, Card, FTR if not present."""
        PAYMENT_TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
        for op_type, columns in DEFAULT_TEMPLATE_COLUMNS.items():
            tmpl_file = PAYMENT_TEMPLATES_DIR / f"{op_type}_Format.xlsx"
            tmpl_file.parent.mkdir(parents=True, exist_ok=True)
            if not tmpl_file.exists():
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = f"{op_type} Format"
                ws.views.sheetView[0].showGridLines = True

                header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
                header_font = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
                data_font = Font(name="Calibri", size=9)
                align_center = Alignment(horizontal="center", vertical="center")
                thin_border = Border(
                    left=Side(style="thin", color="CBD5E1"),
                    right=Side(style="thin", color="CBD5E1"),
                    top=Side(style="thin", color="CBD5E1"),
                    bottom=Side(style="thin", color="CBD5E1"),
                )

                ws.append(columns)
                ws.row_dimensions[1].height = 24

                for col_idx in range(1, len(columns) + 1):
                    cell = ws.cell(row=1, column=col_idx)
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.alignment = align_center
                    cell.border = thin_border
                    col_letter = openpyxl.utils.get_column_letter(col_idx)
                    ws.column_dimensions[col_letter].width = max(len(columns[col_idx - 1]) + 6, 14)

                wb.save(str(tmpl_file))

    def save_database_file(self, file_obj) -> Dict[str, Any]:
        """Save and analyze uploaded Master Payment Database."""
        filename = getattr(file_obj, "filename", "Payment_Database.xlsx")
        ext = Path(filename).suffix.lower()
        if ext not in (".xlsx", ".xls", ".csv"):
            raise ValueError("Unsupported database format. Please upload .xlsx, .xls, or .csv.")

        target_file = PAYMENT_DB_DIR / f"Payment_Database{ext}"
        target_file.parent.mkdir(parents=True, exist_ok=True)
        if hasattr(file_obj, "save"):
            file_obj.save(str(target_file))
        else:
            with open(target_file, "wb") as f:
                f.write(file_obj.read() if hasattr(file_obj, "read") else file_obj)

        # Standardize to Payment_Database.xlsx
        if ext == ".csv":
            df = pd.read_csv(target_file)
            df.to_excel(self.DB_FILE_PATH, index=False)
        elif ext == ".xls":
            df = pd.read_excel(target_file)
            df.to_excel(self.DB_FILE_PATH, index=False)
        else:
            if target_file != self.DB_FILE_PATH:
                import shutil
                shutil.copy2(target_file, self.DB_FILE_PATH)

        return self.analyze_database()

    def append_raw_rows(self, raw_text: str) -> Dict[str, Any]:
        """
        Append pasted spreadsheet rows (tab-separated or comma-separated) directly into Master Payment Database.
        """
        if not self.DB_FILE_PATH.exists():
            raise FileNotFoundError("Master payment database file does not exist.")

        wb = openpyxl.load_workbook(self.DB_FILE_PATH)
        ws = wb.active

        headers = [c.value for c in next(ws.iter_rows(max_row=1))]
        num_cols = len(headers)

        lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]
        appended_count = 0

        for line in lines:
            if "\t" in line:
                tokens = line.split("\t")
            else:
                tokens = line.split(",")

            tokens = [t.strip() for t in tokens]
            if not tokens or not any(tokens):
                continue

            first_val = tokens[0].lower()
            if "date" in first_val or "company" in first_val or "receiving" in first_val or "a.c" in first_val:
                continue

            row_vals = []
            for i in range(num_cols):
                if i < len(tokens):
                    val = tokens[i]
                    if headers[i] and any(k in str(headers[i]).lower() for k in ["amount", "chq", "paid", "update"]):
                        try:
                            clean_num = val.replace(",", "").replace("BDT", "").strip()
                            if clean_num:
                                val = float(clean_num)
                        except ValueError:
                            pass
                    row_vals.append(val if val != "" else None)
                else:
                    row_vals.append(None)

            ws.append(row_vals)
            appended_count += 1

        wb.save(self.DB_FILE_PATH)
        meta = self.analyze_database()
        meta["appended_count"] = appended_count
        return meta

    def get_database_df(self) -> Optional[pd.DataFrame]:
        """Load Master Payment DataFrame, unifying multiple sheets (CHQ, CASH & CARD, eCRM, PAY ADVICE, etc.) if present."""
        if not self.DB_FILE_PATH.exists():
            return None
        try:
            xls = pd.ExcelFile(self.DB_FILE_PATH)
            sheet_names = xls.sheet_names

            # Exclude known non-voucher/error-log sheets
            excluded_sheets = {'failed data', 'summary', 'sheet_log', 'sheet log', 'failed_data', 'logs'}

            # Discover eligible payment sheets
            payment_sheets = []
            for s in sheet_names:
                if s.lower().strip() in excluded_sheets:
                    continue
                # If known voucher sheet, include immediately
                if any(k in s.upper() for k in ['CHQ', 'CASH', 'CARD', 'ECRM', 'PAY ADVICE', 'FTR', 'PAYMENT']):
                    payment_sheets.append(s)
                else:
                    # Check if sheet contains amount column
                    try:
                        header_df = pd.read_excel(xls, sheet_name=s, nrows=2)
                        cols_lower = [str(c).lower().strip() for c in header_df.columns]
                        if any(a in cols_lower for a in ['chq amount', 'cash / card amount', 'amount’s', 'amount', 'paid amount', 'bdt', 'total payable amount', 'payment amount']):
                            payment_sheets.append(s)
                    except Exception:
                        pass

            if not payment_sheets:
                payment_sheets = [sheet_names[0]]

            # If only 1 sheet and not one of the custom formatted multi-sheets
            if len(payment_sheets) == 1 and not any(k in payment_sheets[0].upper() for k in ['CHQ', 'CASH', 'CARD', 'ECRM', 'PAY ADVICE']):
                return pd.read_excel(xls, sheet_name=payment_sheets[0])

            unified_rows = []
            for s in payment_sheets:
                df_s = pd.read_excel(xls, sheet_name=s)
                cols_map = {str(c).lower().strip(): c for c in df_s.columns}

                comp_col = next((cols_map[a] for a in ['company name', 'company', "company's name", 'customer name', 'subscriber name'] if a in cols_map), None)
                amt_col = next((cols_map[a] for a in ['chq amount', 'cash / card amount', 'amount’s', 'amount', 'paid amount', 'bdt', 'payment amount'] if a in cols_map), None)
                acc_col = next((cols_map[a] for a in ['a.c no', 'master account no/', 'account no', 'account', 'master account'] if a in cols_map), None)
                chq_col = next((cols_map[a] for a in ['chq no', 'author code', 'chq no/purchase order no', 'chq', 'instrument no', 'instrument #'] if a in cols_map), None)
                type_col = next((cols_map[a] for a in ['payment type', 'payment method', 'type', 'operation'] if a in cols_map), None)
                issue_bank_col = next((cols_map[a] for a in ['issue bank', 'issue bank ', 'bank'] if a in cols_map), None)
                dep_bank_col = next((cols_map[a] for a in ['deposited bank', 'deposit bank', 'deposit bank  '] if a in cols_map), None)
                recv_date_col = next((cols_map[a] for a in ['receiving date', 'receiving date ', 'date'] if a in cols_map), None)
                cq_date_col = next((cols_map[a] for a in ['cq/ date', 'cq/ date ', 'payment date', 'check date'] if a in cols_map), None)
                status_col = next((cols_map[a] for a in ['posting status', 'status'] if a in cols_map), None)
                wic_col = next((cols_map[a] for a in ['source/wic', 'wic name', 'source', 'wic'] if a in cols_map), None)

                default_op = 'CASH' if 'CASH' in s.upper() else ('CARD' if 'CARD' in s.upper() else 'Robi AIR TIME')

                for idx, r in df_s.iterrows():
                    amt_raw = r.get(amt_col) if amt_col else 0
                    amt_val = normalize_amount(amt_raw)
                    if amt_val <= 0:
                        continue
                    comp_val = str(r.get(comp_col) or '').strip()
                    if not comp_val or comp_val.lower() == 'nan':
                        continue

                    acc_str = str(r.get(acc_col) or '').strip()
                    if acc_str.endswith('.0'):
                        acc_str = acc_str[:-2]
                    chq_str = str(r.get(chq_col) or '').strip()
                    if chq_str.endswith('.0'):
                        chq_str = chq_str[:-2]

                    row_dict = {
                        'COMPANY NAME': comp_val,
                        'CHQ Amount': amt_val,
                        'A.C NO': acc_str if acc_str and acc_str != 'nan' else '',
                        'CHQ NO': chq_str if chq_str and chq_str != 'nan' else ('CASH' if 'CASH' in s else ''),
                        'PAYMENT TYPE': str(r.get(type_col) or default_op).strip(),
                        'ISSUE BANK': str(r.get(issue_bank_col) or '').strip(),
                        'DEPOSITED BANK': str(r.get(dep_bank_col) or '').strip(),
                        'RECEIVING DATE': str(r.get(recv_date_col) or '').split()[0] if pd.notna(r.get(recv_date_col)) else '',
                        'CQ/ DATE': str(r.get(cq_date_col) or '').split()[0] if pd.notna(r.get(cq_date_col)) else '',
                        'POSTING STATUS': str(r.get(status_col) or 'PENDING').strip(),
                        'SOURCE/WIC': str(r.get(wic_col) or '').strip(),
                        '_SOURCE_SHEET': s
                    }
                    unified_rows.append(row_dict)

            return pd.DataFrame(unified_rows)
        except Exception as e:
            logger.error(f"Error loading payment database: {e}")
            return None

    def get_database_headers(self) -> List[str]:
        """Return deduplicated raw headers from Master Database sheets."""
        if not self.DB_FILE_PATH.exists():
            return []
        try:
            workbook = pd.ExcelFile(self.DB_FILE_PATH)
            headers = []
            seen = set()
            for sheet_name in workbook.sheet_names:
                if sheet_name.lower().strip() in {"failed data", "failed_data", "summary", "sheet_log", "sheet log", "logs"}:
                    continue
                frame = pd.read_excel(workbook, sheet_name=sheet_name, nrows=0)
                for raw_header in frame.columns:
                    header = str(raw_header).strip()
                    if not header or header.lower().startswith("unnamed:"):
                        continue
                    key = header.lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    headers.append(header)
            return headers
        except Exception as e:
            logger.error(f"Error reading Master Database headers: {e}")
            return []

    def analyze_database(self) -> Dict[str, Any]:
        """Discover key columns and compile metadata summary across all database sheets."""
        if not self.DB_FILE_PATH.exists():
            return {
                "exists": False,
                "total_records": 0,
                "total_sheets": 0,
                "sheets_summary": [],
                "columns": [],
                "chq_amount_col": None,
                "payment_type_col": None,
                "company_col": None,
                "type_breakdown": {},
                "total_chq_amount": 0.0,
            }

        df = self.get_database_df()
        if df is None or df.empty:
            return {
                "exists": False,
                "total_records": 0,
                "total_sheets": 0,
                "sheets_summary": [],
                "columns": [],
                "chq_amount_col": None,
                "payment_type_col": None,
                "company_col": None,
                "type_breakdown": {},
                "total_chq_amount": 0.0,
            }

        cols = list(df.columns)
        cols_lower = {str(c).lower().strip(): c for c in cols}

        # Find CHQ Amount column
        chq_amount_col = None
        for alias in ["chq amount", "chq_amount", "cheque amount", "payment amount", "paid amount", "amount"]:
            if alias in cols_lower:
                chq_amount_col = cols_lower[alias]
                break

        # Find Payment Type / Operation column
        payment_type_col = None
        for alias in ["payment type", "payment_type", "type", "operation", "channel", "mode", "payment mode"]:
            if alias in cols_lower:
                payment_type_col = cols_lower[alias]
                break

        # Find Company Name column
        company_col = None
        for alias in ["company name", "company", "company/owner name", "customer name", "subscriber name", "account name"]:
            if alias in cols_lower:
                company_col = cols_lower[alias]
                break

        # Breakdown by payment type
        type_breakdown: Dict[str, int] = {}
        if payment_type_col and payment_type_col in df.columns:
            val_counts = df[payment_type_col].fillna("Unknown").astype(str).value_counts().to_dict()
            for k, v in val_counts.items():
                type_breakdown[k.strip()] = int(v)

        # Sum of CHQ Amount
        total_chq = 0.0
        if chq_amount_col and chq_amount_col in df.columns:
            total_chq = float(df[chq_amount_col].apply(normalize_amount).sum())

        # Compile per-sheet statistics if multi-sheet
        sheets_summary = []
        try:
            xls = pd.ExcelFile(self.DB_FILE_PATH)
            for s in xls.sheet_names:
                if '_SOURCE_SHEET' in df.columns:
                    sheet_slice = df[df['_SOURCE_SHEET'] == s]
                    if not sheet_slice.empty:
                        s_amt = float(sheet_slice[chq_amount_col].apply(normalize_amount).sum()) if chq_amount_col else 0.0
                        sheets_summary.append({
                            "name": s,
                            "records": len(sheet_slice),
                            "total_amount": round(s_amt, 2)
                        })
        except Exception as e:
            logger.warning(f"Could not compute sheet summary: {e}")

        meta = {
            "exists": True,
            "total_records": len(df),
            "total_sheets": len(sheets_summary) if sheets_summary else 1,
            "sheets_summary": sheets_summary,
            "columns": cols,
            "chq_amount_col": chq_amount_col,
            "payment_type_col": payment_type_col,
            "company_col": company_col,
            "type_breakdown": type_breakdown,
            "total_chq_amount": round(total_chq, 2),
            "analyzed_at": pd.Timestamp.now().isoformat(),
        }

        atomic_write_json(self.DB_META_FILE, meta, indent=2)
        return meta

    def get_metadata(self) -> Dict[str, Any]:
        """Retrieve stored database metadata."""
        if self.DB_META_FILE.exists():
            try:
                with open(self.DB_META_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return self.analyze_database()

    def verify_voucher(self, payment_info: Dict[str, Any]) -> Tuple[bool, str]:
        """Verify the selected voucher against the current master database."""
        df = self.get_database_df()
        if df is None or df.empty:
            return False, "Master Payment Database is unavailable; upload it before generating an export."

        record_id = payment_info.get("record_id")
        if isinstance(record_id, bool):
            return False, "Select a voucher from the Master Payment Database before generating an export."
        if isinstance(record_id, int):
            pass
        elif isinstance(record_id, str) and re.fullmatch(r"\d+", record_id.strip()):
            record_id = int(record_id.strip())
        else:
            return False, "Select a voucher from the Master Payment Database before generating an export."
        if record_id < 0:
            return False, "Select a voucher from the Master Payment Database before generating an export."

        if record_id not in df.index:
            return False, "The selected voucher no longer exists in the Master Payment Database. Search and select it again."

        row = df.loc[record_id]
        if isinstance(row, pd.DataFrame):
            return False, "The selected voucher reference is ambiguous. Search and select it again."

        amount_col = next((c for c in df.columns if str(c).strip().lower() in {
            "chq amount", "chq_amount", "cheque amount", "payment amount", "paid amount", "amount"
        }), None)
        if amount_col is None:
            return False, "The Master Payment Database has no recognizable voucher amount column."
        try:
            selected_amount = normalize_amount(payment_info.get("amount"))
            database_amount = normalize_amount(row.get(amount_col))
        except (TypeError, ValueError):
            return False, "The selected voucher amount is invalid. Search and select it again."
        if round(selected_amount * 100) != round(database_amount * 100):
            return False, "The selected voucher amount does not match the Master Payment Database. Search and select it again."

        def clean(value: Any) -> str:
            if value is None:
                return ""
            try:
                if pd.isna(value):
                    return ""
            except (TypeError, ValueError):
                pass
            text = str(value).strip()
            return "" if text.lower() in {"nan", "none", "null"} else text.casefold()

        company_col = next((c for c in df.columns if str(c).strip().lower() in {
            "company name", "company", "company/owner name", "customer name", "subscriber name", "account name"
        }), None)
        selected_company = clean(payment_info.get("company_name"))
        if company_col and selected_company and clean(row.get(company_col)) != selected_company:
            return False, "The selected voucher company does not match the Master Payment Database. Search and select it again."

        instrument_col = next((c for c in df.columns if any(alias in str(c).strip().lower() for alias in (
            "chq no", "chq_no", "cheque no", "instrument no", "ref no", "author code"
        ))), None)
        selected_instrument = clean(payment_info.get("chq_no"))
        if instrument_col and selected_instrument not in {"", "n/a", "na", "none"} and clean(row.get(instrument_col)) != selected_instrument:
            return False, "The selected voucher reference does not match the Master Payment Database. Search and select it again."

        return True, "Voucher verified against the Master Payment Database."

    def search_payments(self, query: str, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Fast search across Master Payment Database by CHQ Amount or Company Name.
        """
        df = self.get_database_df()
        if df is None or df.empty:
            return []

        meta = self.get_metadata()
        chq_amt_col = meta.get("chq_amount_col")
        type_col = meta.get("payment_type_col")
        comp_col = meta.get("company_col")

        q_clean = str(query or "").strip()
        if not q_clean:
            # Return top rows
            sample = df.head(limit).fillna("")
            return self._format_search_results(sample, chq_amt_col, type_col, comp_col)

        # 1. Check if query is numeric (search by CHQ Amount)
        q_num = normalize_amount(q_clean)
        mask = pd.Series([False] * len(df), index=df.index)

        if q_num > 0 and chq_amt_col and chq_amt_col in df.columns:
            amounts = df[chq_amt_col].apply(normalize_amount)
            # Exact or close numeric match
            mask = mask | (amounts.between(q_num - 0.05, q_num + 0.05))

        # 2. String search across Company Name, Reference, Bank, etc.
        for c in df.columns:
            col_str = df[c].fillna("").astype(str)
            mask = mask | col_str.str.contains(q_clean, case=False, na=False)

        matched = df[mask].head(limit).fillna("")
        return self._format_search_results(matched, chq_amt_col, type_col, comp_col)

    def _format_search_results(
        self,
        df_subset: pd.DataFrame,
        amt_col: Optional[str],
        type_col: Optional[str],
        comp_col: Optional[str],
    ) -> List[Dict[str, Any]]:
        results = []
        for idx, row in df_subset.iterrows():
            amt = normalize_amount(row[amt_col]) if amt_col and amt_col in row else 0.0
            comp = str(row[comp_col]).strip() if comp_col and comp_col in row and str(row[comp_col]).strip() else "Company"

            # Discover CHQ / Instrument number
            chq_no = ""
            for c in df_subset.columns:
                if amt_col and c == amt_col:
                    continue
                cl = c.lower()
                if any(k in cl for k in ["chq no", "chq_no", "cheque no", "instrument no", "ref no", "author code", "chq", "cheque"]):
                    val = str(row[c]).strip()
                    if val and val != "nan":
                        chq_no = val
                        break

            # Discover Issue Bank and Deposit Bank
            issue_bank = ""
            deposit_bank = ""
            general_bank = ""
            for c in df_subset.columns:
                cl = c.lower()
                val = str(row[c]).strip()
                if not val or val == "nan":
                    continue
                if "issue" in cl and "bank" in cl:
                    issue_bank = val
                elif ("deposit" in cl or "depo" in cl) and "bank" in cl:
                    deposit_bank = val
                elif "bank" in cl and not general_bank:
                    general_bank = val

            if not issue_bank:
                issue_bank = general_bank or deposit_bank
            if not deposit_bank:
                deposit_bank = issue_bank

            # Discover Account Number
            acc_no = ""
            for c in df_subset.columns:
                cl = c.lower()
                if "account" in cl or "a.c" in cl or "acct" in cl:
                    val = str(row[c]).strip()
                    if val and val != "nan":
                        acc_no = val
                        break

            # Discover Source / WIC
            wic = ""
            for c in df_subset.columns:
                cl = c.lower()
                if "wic" in cl or "source" in cl:
                    val = str(row[c]).strip()
                    if val and val != "nan":
                        wic = val
                        break

            # Discover CQ / Receiving Date
            cq_date = ""
            for c in df_subset.columns:
                cl = c.lower()
                if "cq" in cl and "date" in cl:
                    cq_date = str(row[c]).strip()
                    break
                elif "date" in cl and not cq_date:
                    val = str(row[c]).strip()
                    if val and val != "nan":
                        cq_date = val

            # Detect Operation Type (FTR, CHQ, Cash, Card)
            row_str = " ".join(str(v).upper() for v in row.values)
            ptype = "CHQ"
            if chq_no.upper() == "FTR" or "FTR" in chq_no.upper() or "FTR" in str(row.get("PAYMENT TYPE", "")).upper():
                ptype = "FTR"
            elif "CARD" in row_str or "CARD" in chq_no.upper():
                ptype = "Card"
            elif "CASH" in row_str or chq_no.upper() == "CASH" or not chq_no or chq_no == "nan":
                ptype = "Cash"
            elif chq_no and any(d.isdigit() for d in chq_no):
                ptype = "CHQ"
            elif type_col and type_col in row and str(row[type_col]).strip():
                raw_type = str(row[type_col]).strip().upper()
                if "FTR" in raw_type:
                    ptype = "FTR"
                elif "CARD" in raw_type:
                    ptype = "Card"
                elif "CASH" in raw_type:
                    ptype = "Cash"
                else:
                    ptype = "CHQ"

            results.append({
                "record_id": int(idx),
                "company_name": comp,
                "payment_type": ptype,
                "amount": amt,
                "amount_formatted": f"BDT {amt:,.2f}",
                "chq_no": chq_no or ("FTR" if ptype == "FTR" else "N/A"),
                "bank": issue_bank or "N/A",
                "issue_bank": issue_bank or "N/A",
                "deposit_bank": deposit_bank or "N/A",
                "account_no": acc_no or "N/A",
                "source_wic": wic or "N/A",
                "cq_date": cq_date or "N/A",
                "raw_record": {k: (str(v) if pd.notna(v) else "") for k, v in row.items()},
            })
        return results

    # ========================================================================
    # TEMPLATE FORMATS MANAGEMENT
    # ========================================================================
    def get_template_formats(self) -> List[Dict[str, Any]]:
        """Return list of configured operation templates (Cash, Card, FTR, CHQ)."""
        formats = []
        for op in OPERATION_TYPES:
            fpath = PAYMENT_TEMPLATES_DIR / f"{op}_Format.xlsx"
            is_custom = fpath.exists()
            cols = DEFAULT_TEMPLATE_COLUMNS.get(op, [])
            if fpath.exists():
                try:
                    wb = openpyxl.load_workbook(str(fpath), read_only=True)
                    ws = wb.active
                    row1 = [cell.value for cell in next(ws.iter_rows(max_row=1))]
                    if row1 and any(row1):
                        cols = [str(c).strip() for c in row1 if c]
                except Exception:
                    pass

            formats.append({
                "operation_type": op,
                "filename": f"{op}_Format.xlsx",
                "file_path": str(fpath),
                "exists": fpath.exists(),
                "columns": cols,
                "column_count": len(cols),
            })
        return formats

    def upload_custom_template(self, op_type: str, file_obj) -> Dict[str, Any]:
        """Save a user-uploaded custom Excel template format for an operation."""
        op_type = op_type.strip()
        if op_type not in OPERATION_TYPES:
            raise ValueError(f"Invalid operation type: {op_type}. Allowed: {OPERATION_TYPES}")

        filename = getattr(file_obj, "filename", f"{op_type}_Format.xlsx")
        ext = Path(filename).suffix.lower()
        if ext not in (".xlsx", ".xls"):
            raise ValueError("Only .xlsx or .xls Excel format templates are allowed.")

        target = PAYMENT_TEMPLATES_DIR / f"{op_type}_Format.xlsx"
        if hasattr(file_obj, "save"):
            file_obj.save(str(target))
        else:
            with open(target, "wb") as f:
                f.write(file_obj.read() if hasattr(file_obj, "read") else file_obj)

        return {
            "operation_type": op_type,
            "filename": target.name,
            "status": "Saved custom template",
        }
