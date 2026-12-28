import io
import json
import uuid
import urllib.request
import urllib.error
from pathlib import Path

import openpyxl

BASE = "http://127.0.0.1:5000"
TEMPLATE_PATH = Path(r"D:\New folder\M_IR Status.xlsx")


class Resp:
    def __init__(self, status_code, content):
        self.status_code = status_code
        self.content = content

    @property
    def text(self):
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.content.decode("utf-8"))


def request(method, path, *, data=None, headers=None):
    hdrs = {"X-Requested-With": "XMLHttpRequest"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return Resp(resp.status, resp.read())
    except urllib.error.HTTPError as exc:
        return Resp(exc.code, exc.read())


def get(path):
    return request("GET", path)


def post_json(path, payload):
    data = json.dumps(payload).encode("utf-8")
    return request("POST", path, data=data, headers={"Content-Type": "application/json"})


def post_file(path, field_name, filename, content):
    boundary = "----IRStatusBoundary" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
        "Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return request("POST", path, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})


# 1) Main page
r = get("/ir-status")
assert r.status_code == 200, (r.status_code, r.text[:500])
html = r.text
for marker in ('id="btnIrStatusRules"', 'href="/ir-status/rules"', 'id="irSourceStrip"', 'id="dbConnectionStatus"', 'id="cbUploadStatus"', 'id="currentBalanceUploadForm"', 'id="irBulkModeContainer"', "Multiple MSISDN Status Generator"):
    assert marker in html, f"main page missing: {marker}"
for absent in ("irSingleModeContainer", "btnSubSingle", "switchIrSubMode", "irFieldMappingBody", "fieldMappingCard", "templateUploadForm"):
    assert absent not in html, f"main page should not contain: {absent}"
print("MAIN PAGE OK")

# Reset any previously uploaded template so the built-in default state is exercised first.
reset = post_json("/ir-status/template/delete", {})
assert reset.status_code == 200 and reset.json()["success"] is True

# 2) Rules page
r = get("/ir-status/rules")
assert r.status_code == 200, (r.status_code, r.text[:500])
rules_html = r.text
assert "IR Status Rules" in rules_html
assert rules_html.count("field-enabled-toggle") == 19
for marker in ('id="irFieldMappingCard"', 'id="irFieldMappingBody"', 'id="templateUploadForm"', 'id="btnDownloadTemplate"', "Built-in Default", "M_IR Status.xlsx"):
    assert marker in rules_html, f"rules page missing: {marker}"
print("RULES PAGE (BEFORE UPLOAD) OK")

# 3) Config before toggle
cfg = get("/ir-status/api/config").json()
assert cfg["success"] is True
assert len(cfg["fields"]) == 19 and all(f.get("enabled") for f in cfg["fields"])
print("CONFIG BEFORE:", len(cfg["fields"]), "fields, template:", cfg["template"].get("original_filename"), "is_default:", cfg["template"].get("is_default"))

# 4) Live one-click toggle off/on for Card/Deduction Status
res = post_json("/ir-status/api/fields/toggle", {"key": "card_status", "enabled": False})
assert res.status_code == 200, res.text
assert res.json()["success"] is True
cfg = get("/ir-status/api/config").json()
assert {f["key"]: f for f in cfg["fields"]}["card_status"]["enabled"] is False
assert all(c["key"] != "card_status" for c in cfg["output_columns"])

export = post_json(
    "/ir-status/api/ir-status/download-bulk-excel",
    {"items": [{"msisdn": "8801844221919", "company_name": "TEST", "card_status": "Active"}]},
)
assert export.status_code == 200
ws = openpyxl.load_workbook(io.BytesIO(export.content)).active
headers_off = [c.value for c in ws[1]]
assert "Card/Deduction Status" not in headers_off, headers_off
assert len(headers_off) == 18
print("TOGGLE OFF OK -> headers:", len(headers_off))

res = post_json("/ir-status/api/fields/toggle", {"key": "card_status", "enabled": True})
assert res.status_code == 200 and res.json()["success"] is True
cfg = get("/ir-status/api/config").json()
assert {f["key"]: f for f in cfg["fields"]}["card_status"]["enabled"] is True
assert any(c["key"] == "card_status" for c in cfg["output_columns"])
export = post_json(
    "/ir-status/api/ir-status/download-bulk-excel",
    {"items": [{"msisdn": "8801844221919", "company_name": "TEST", "card_status": "Active"}]},
)
ws = openpyxl.load_workbook(io.BytesIO(export.content)).active
headers_on = [c.value for c in ws[1]]
assert "Card/Deduction Status" in headers_on and len(headers_on) == 19
print("TOGGLE ON OK -> headers:", len(headers_on))

# 5) Upload attached M_IR Status.xlsx template through Rules endpoint
res = post_file("/ir-status/template/upload", "template", TEMPLATE_PATH.name, TEMPLATE_PATH.read_bytes())
assert res.status_code == 200, res.text
body = res.json()
assert body["success"] is True, body
assert body["meta"]["original_filename"] == "M_IR Status.xlsx"
assert len(body["meta"]["columns"]) == 16
assert body["template"]["is_default"] is False
print("TEMPLATE UPLOAD OK -> columns:", len(body["meta"]["columns"]))

# 6) Download template returns the stored upload
dl = get("/ir-status/template/download")
assert dl.status_code == 200
wb_dl = openpyxl.load_workbook(io.BytesIO(dl.content))
ws_dl = wb_dl.active
headers_dl = [str(c.value or "").strip() for c in ws_dl[1]]
assert ws_dl.title == "Sheet1"
assert headers_dl == ["MSISDN", "Name", "HLR Status", "CBS Status", "IR Pack", "IR CB", "IR UB", "Credit Exp.", "DEPOSIT", "IR LIMIT", "Total Credit Limit", "Write Off", "No. of Open Invoices", "Card No", "Expiry", "Bank"]
print("TEMPLATE DOWNLOAD OK ->", headers_dl)

# 7) Export with stored template
export = post_json(
    "/ir-status/api/ir-status/download-bulk-excel",
    {
        "items": [
            {
                "msisdn": "8801844221919",
                "company_name": "SQUARE PHARMACUETICALS LTD",
                "ir_service_status": "Bar",
                "hlr_status": "Active",
                "cbs_status": "Active",
                "ir_data_plan": "Roam_Data",
                "current_balance": "1507.0575",
                "ir_unbilled": "200.5",
                "credit_exposure": "1707.5575",
                "initial_credit_limit": "7000",
                "deposit_amount": "500",
                "total_credit_limit": "7500",
                "write_off_amount": "N/A",
                "open_invoices": "1",
                "card_no_display": "**** 3794",
                "expiry": "04--30",
                "bank": "CITY",
                "barring_reason": "N/A",
                "card_status": "Active",
            }
        ]
    },
)
assert export.status_code == 200
wb_out = openpyxl.load_workbook(io.BytesIO(export.content))
ws_out = wb_out.active
headers_out = [c.value for c in ws_out[1]]
assert ws_out.max_row == 2
assert headers_out[:16] == headers_dl
assert headers_out[16:] == ["IR Service Status", "Barring Reason", "Card/Deduction Status"]
row = [c.value for c in ws_out[2]]
assert row[headers_out.index("MSISDN")] == "8801844221919"
assert row[headers_out.index("Name")] == "SQUARE PHARMACUETICALS LTD"
assert row[headers_out.index("IR CB")] == 1507.0575
assert row[headers_out.index("IR UB")] == 200.5
assert row[headers_out.index("Credit Exp.")] == 1707.5575
assert row[headers_out.index("IR LIMIT")] == 7000
assert row[headers_out.index("DEPOSIT")] == 500
assert row[headers_out.index("Total Credit Limit")] == 7500
assert row[headers_out.index("Bank")] == "CITY"
assert row[headers_out.index("Card No")] == "**** 3794"
assert ws_out["A1"].fill.fgColor.rgb.endswith("A6A6A6")
assert ws_out["A1"].font.bold is True
assert ws_out["A1"].border.left.style == "thin"
assert ws_out["A2"].border.left.style == "thin"
print("TEMPLATE EXPORT OK -> max_row:", ws_out.max_row, "max_col:", ws_out.max_column)

# 8) Rules page reflects uploaded template
rules_after = get("/ir-status/rules").text
assert "Uploaded Template" in rules_after
assert "Remove Uploaded" in rules_after
assert "M_IR Status.xlsx" in rules_after
main_after = get("/ir-status").text
assert "M_IR Status.xlsx" in main_after
print("LIVE TEMPLATE STORED & REFLECTED IN UI OK")
print("ALL LIVE CHECKS PASSED")
