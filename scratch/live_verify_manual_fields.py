import io
import json
import urllib.request

import openpyxl

BASE = "http://127.0.0.1:5000"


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
    with urllib.request.urlopen(req, timeout=120) as resp:
        return Resp(resp.status, resp.read())


def get(path):
    return request("GET", path)


def post_json(path, payload):
    return request(
        "POST",
        path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )


# 1) Live config after migration must show the manual-only fields as Manual.
cfg = get("/ir-status/api/config").json()
fields = {f["key"]: f for f in cfg["fields"]}
expected_manual = {
    "hlr_status": "Active",
    "cbs_status": "Active",
    "ir_data_plan": "RoamData_weekly_4GB+30min_tk1399_CP",
    "write_off_amount": "N/A",
    "open_invoices": "0",
    "barring_reason": "N/A",
}
for key, val in expected_manual.items():
    assert fields[key]["source"] == "manual", (key, fields[key])
    assert fields[key]["manual_value"] == val, (key, fields[key])
    assert fields[key]["column"] == "", (key, fields[key])
assert fields["card_status"]["source"] == "database"
assert fields["current_balance"]["source"] == "current_balance"
assert any(s["key"] == "manual" for s in cfg["sources"])
print("LIVE CONFIG MIGRATION OK:", {k: fields[k]["manual_value"] for k in expected_manual})

# 2) Rules page renders Manual source + manual value inputs.
rules_html = get("/ir-status/rules").text
assert rules_html.count("Manual (fixed value)</option>") == 19
assert rules_html.count('class="form-control form-control-sm manual-value-input"') == 19
assert 'id="manual_hlr_status"' in rules_html
assert "Manual Value" in rules_html
assert "Uploaded Template" in rules_html
print("RULES PAGE MANUAL UI OK")

# 3) Default manual fields return their configured values for a real MSISDN.
lookup = get("/ir-status/api/lookup-msisdn?msisdn=01819299823").json()
assert lookup["found"] is True
for key, val in expected_manual.items():
    assert lookup[key] == val, (key, lookup.get(key))
assert lookup["field_mapping"]["hlr_status"]["source"] == "manual"
print("DEFAULT MANUAL LOOKUP OK:", lookup["msisdn"], lookup["hlr_status"], lookup["write_off_amount"], lookup["barring_reason"])

# 4) Edit manual values through the Rules config endpoint and verify lookup + template export.
res = post_json(
    "/ir-status/api/config",
    {
        "fields": [
            {"key": "hlr_status", "source": "manual", "manual_value": "Manual HLR Live"},
            {"key": "cbs_status", "source": "manual", "manual_value": "Manual CBS Live"},
            {"key": "ir_data_plan", "source": "manual", "manual_value": "Custom Pack Live"},
            {"key": "write_off_amount", "source": "manual", "manual_value": "777.5"},
            {"key": "open_invoices", "source": "manual", "manual_value": "4"},
            {"key": "barring_reason", "source": "manual", "manual_value": "Manual Reason Live"},
            {"key": "card_status", "source": "manual", "manual_value": "Manual Card Live"},
        ]
    },
)
assert res.status_code == 200, res.text
assert res.json()["success"] is True
saved = {f["key"]: f for f in res.json()["fields"]}
assert saved["hlr_status"]["manual_value"] == "Manual HLR Live"
assert saved["card_status"]["source"] == "manual"
assert saved["card_status"]["manual_value"] == "Manual Card Live"
assert saved["card_status"]["database_column"] == "Card/Deduction Status"

lookup2 = get("/ir-status/api/lookup-msisdn?msisdn=01819299823").json()
assert lookup2["hlr_status"] == "Manual HLR Live"
assert lookup2["cbs_status"] == "Manual CBS Live"
assert lookup2["ir_data_plan"] == "Custom Pack Live"
assert lookup2["write_off_amount"] == "777.5"
assert lookup2["open_invoices"] == "4"
assert lookup2["barring_reason"] == "Manual Reason Live"
assert lookup2["card_status"] == "Manual Card Live"

export = post_json("/ir-status/api/ir-status/download-bulk-excel", {"items": [lookup2]})
assert export.status_code == 200
ws = openpyxl.load_workbook(io.BytesIO(export.content)).active
headers = [str(c.value or "").strip() for c in ws[1]]
row = [c.value for c in ws[2]]
assert row[headers.index("HLR Status")] == "Manual HLR Live"
assert row[headers.index("CBS Status")] == "Manual CBS Live"
assert row[headers.index("IR Pack")] == "Custom Pack Live"
assert row[headers.index("Write Off")] == 777.5
assert row[headers.index("No. of Open Invoices")] == 4
assert row[headers.index("Barring Reason")] == "Manual Reason Live"
assert row[headers.index("Card/Deduction Status")] == "Manual Card Live"
print("MANUAL OVERRIDE LOOKUP + EXPORT OK")

# 5) Rules page reflects saved manual values.
rules_after = get("/ir-status/rules").text
assert 'value="Manual HLR Live"' in rules_after
assert 'value="Manual Reason Live"' in rules_after
assert 'value="Manual Card Live"' in rules_after
print("RULES PAGE REFLECTS SAVED MANUAL VALUES OK")

# 6) Reset to clean default rules (manual defaults restored, uploaded template kept).
reset = post_json("/ir-status/api/config/reset", {})
assert reset.status_code == 200 and reset.json()["success"] is True
cfg_after = get("/ir-status/api/config").json()
fields_after = {f["key"]: f for f in cfg_after["fields"]}
for key, val in expected_manual.items():
    assert fields_after[key]["source"] == "manual"
    assert fields_after[key]["manual_value"] == val
assert fields_after["card_status"]["source"] == "database"
assert fields_after["card_status"]["column"] == "Card/Deduction Status"
assert all(f["enabled"] for f in cfg_after["fields"])
assert cfg_after["template"]["exists"] is True
assert cfg_after["template"]["original_filename"] == "M_IR Status.xlsx"
lookup3 = get("/ir-status/api/lookup-msisdn?msisdn=01819299823").json()
assert lookup3["hlr_status"] == "Active"
assert lookup3["write_off_amount"] == "N/A"
assert lookup3["barring_reason"] == "N/A"
assert lookup3["card_status"] != "Manual Card Live"
print("RESET TO DEFAULT MANUAL RULES OK; template:", cfg_after["template"]["original_filename"])
print("ALL LIVE MANUAL FIELD CHECKS PASSED")
