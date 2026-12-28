import json
import urllib.request

for path in [
    "/ir-status/api/lookup-msisdn?msisdn=8801844221919",
    "/database/api/lookup-msisdn?msisdn=8801844221919",
]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:5000" + path, timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
            print(path, r.status, {k: d.get(k) for k in ["found", "msisdn", "company_name", "bank", "card_no", "card_no_display", "expiry", "card_status", "ir_service_status", "current_balance", "initial_credit_limit", "deposit_amount"]})
    except Exception as e:
        print(path, "ERR", e)
