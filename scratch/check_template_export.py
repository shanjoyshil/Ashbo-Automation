import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
import openpyxl

from processes.ir_status import service as svc_mod
from processes.ir_status.service import IRStatusService

tmp = Path(tempfile.mkdtemp(prefix="ir_status_tpl_"))
svc_mod.IR_STATUS_DIR = tmp / "ir_status"
svc = IRStatusService()
print("template info:", {k: v for k, v in svc.get_template_info().items() if k in ("original_filename", "is_default", "columns", "header_row", "sheet_name")})
print("output cols:", [c["label"] for c in svc.get_output_columns()])

item = {
    "msisdn": "8801844221919",
    "company_name": "SQUARE PHARMACEUTICALS LTD",
    "ir_service_status": "Active",
    "hlr_status": "Active",
    "cbs_status": "Bar",
    "ir_data_plan": "Roam_Data_400 MB_1Day_tk139_CP",
    "current_balance": "1507.0575",
    "ir_unbilled": "200.5",
    "credit_exposure": "1707.5575",
    "write_off_amount": "N/A",
    "initial_credit_limit": "1999.843",
    "deposit_amount": "5000.157",
    "total_credit_limit": "7000",
    "card_no_display": "**** 3208",
    "card_no": "4706910000113208",
    "expiry": "05--29",
    "bank": "SCB",
    "open_invoices": "1",
    "barring_reason": "N/A",
    "card_status": "Active",
}
bio, name = svc.export_template_workbook([item, dict(item, msisdn="8801777796811")])
print("filename:", name)
wb = openpyxl.load_workbook(bio)
ws = wb.active
print("sheet:", ws.title, "dims:", ws.dimensions, "max_row:", ws.max_row, "max_col:", ws.max_column)
for r in ws.iter_rows(min_row=1, max_row=ws.max_row):
    print([c.value for c in r])
print("header style:", ws["A1"].fill.fgColor.rgb, ws["A1"].font.bold, ws["A1"].border.left.style, ws["A1"].alignment.horizontal)
print("row2 style:", ws["A2"].border.left.style, ws["A2"].alignment.horizontal, ws["G2"].number_format, ws["I2"].number_format)
print("widths:", {k: ws.column_dimensions[k].width for k in list(ws.column_dimensions.keys())[:25]})

# Disable the three extra fields and export again
svc.save_config({"fields": [{"key": k, "enabled": False} for k in ("ir_service_status", "barring_reason", "card_status")]})
bio2, _ = svc.export_template_workbook([item])
wb2 = openpyxl.load_workbook(bio2)
ws2 = wb2.active
print("after disable headers:", [c.value for c in ws2[1]])
print("after disable cols:", ws2.max_column)
print("row2:", [c.value for c in ws2[2]])
