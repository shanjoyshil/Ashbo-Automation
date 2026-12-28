import io
import json
import urllib.request

import openpyxl

base = "http://127.0.0.1:5000"


def get_json(path, payload=None):
    if payload is None:
        req = urllib.request.Request(base + path)
    else:
        req = urllib.request.Request(
            base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


lookup = get_json("/ir-status/api/lookup-msisdns", {"msisdns": ["01819299823", "01844221919", "01777796811"]})
print("found:", lookup["count"])
for row in lookup["results"]:
    print(row["msisdn"], row.get("company_name"), row.get("ir_service_status"), row.get("current_balance"), row.get("ir_unbilled"), row.get("credit_exposure"), row.get("initial_credit_limit"), row.get("deposit_amount"), row.get("total_credit_limit"), row.get("bank"), row.get("card_no_display") or row.get("card_no"))

req = urllib.request.Request(
    base + "/ir-status/api/ir-status/download-bulk-excel",
    data=json.dumps({"items": lookup["results"]}).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req, timeout=120) as r:
    content = r.read()
wb = openpyxl.load_workbook(io.BytesIO(content))
ws = wb.active
headers = [str(c.value or "").strip() for c in ws[1]]
print("sheet:", ws.title, "max_row:", ws.max_row, "max_col:", ws.max_column)
print("headers:", headers)
for row in ws.iter_rows(min_row=2, values_only=True):
    print(dict(zip(headers, row)))
