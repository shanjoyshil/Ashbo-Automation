import json
import urllib.request
import uuid

base = "http://127.0.0.1:5000"
csv_data = (
    "MSISDN,IR Service Status,ACCT_CUR_BALANCE,UNBILLED_AMOUNT,CREDIT_EXPOSURE,CREDIT_LIMIT,DEPOSIT\n"
    "8801844221919,Bar,1234.5,100,1334.5,7000,250\n"
).encode("utf-8")
boundary = "----boundary" + uuid.uuid4().hex
body = (
    ("--" + boundary + "\r\n").encode()
    + b'Content-Disposition: form-data; name="file"; filename="live_smoke_current_balance.csv"\r\n'
    + b"Content-Type: text/csv\r\n\r\n"
    + csv_data
    + ("\r\n--" + boundary + "--\r\n").encode()
)


def req(path, data=None, headers=None):
    r = urllib.request.Request(base + path, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


try:
    st, data = req(
        "/ir-status/upload-current-balance",
        data=body,
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary, "X-Requested-With": "XMLHttpRequest"},
    )
    print("upload", st, data.get("success"), data.get("meta", {}).get("unique_count"))
    assert st == 200 and data.get("success")
    st, lookup = req("/ir-status/api/lookup-msisdn?msisdn=01844221919")
    print("lookup", st, {k: lookup.get(k) for k in ["found", "ir_service_status", "current_balance", "ir_unbilled", "credit_exposure", "initial_credit_limit", "deposit_amount", "company_name", "bank"]})
    assert lookup["current_balance"] == "1234.5" and lookup["ir_service_status"] == "Bar"
    st, old = req("/database/api/lookup-msisdn?msisdn=01844221919")
    assert old["current_balance"] == "1234.5"
    st, data = req("/ir-status/delete-current-balance", data=b"{}", headers={"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest"})
    print("delete", st, data.get("removed"))
    st, lookup = req("/ir-status/api/lookup-msisdn?msisdn=01844221919")
    print("after delete", lookup["current_balance"], lookup["ir_service_status"])
    assert lookup["current_balance"] == "0"
    print("LIVE UPLOAD CHECK OK")
except Exception as e:
    print("LIVE UPLOAD CHECK FAILED:", repr(e))
    raise
