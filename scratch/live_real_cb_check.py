import json
import urllib.request

base = "http://127.0.0.1:5000"

with urllib.request.urlopen(base + "/ir-status/api/config", timeout=30) as r:
    cfg = json.loads(r.read().decode("utf-8"))
fields = {f["key"]: f for f in cfg["fields"]}
print("cb columns:", cfg["current_balance_columns"])
for k in ["ir_service_status", "current_balance", "ir_unbilled", "credit_exposure", "initial_credit_limit", "deposit_amount", "total_credit_limit"]:
    f = fields[k]
    print(f"  {k}: source={f['source']} column={f['column']!r} db={f['database_column']!r} cb={f['current_balance_column']!r}")

for msisdn in ["01819299823", "8801844221919"]:
    with urllib.request.urlopen(base + "/ir-status/api/lookup-msisdn?msisdn=" + msisdn, timeout=60) as r:
        d = json.loads(r.read().decode("utf-8"))
    print(msisdn, {k: d.get(k) for k in ["found", "msisdn", "company_name", "bank", "ir_service_status", "current_balance", "ir_unbilled", "credit_exposure", "initial_credit_limit", "deposit_amount", "total_credit_limit"]})
