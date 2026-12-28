import io
import shutil
import tempfile
from pathlib import Path

import pandas as pd

import processes.ir_unbill.service as unbill_service
import processes.ir_status.service as ir_status_service
from web.app import create_app

tmp = Path(tempfile.mkdtemp(prefix="ir_status_smoke_"))
try:
    db_dir = tmp / "db"
    db_dir.mkdir()
    pd.DataFrame([
        {
            "MSISDN": "8801844221919",
            "Master Account": "1001",
            "Company Name": "SQUARE PHARMACUETICALS LTD",
            "Account Number": "2001",
            "C. Holder Name": "SQUARE",
            "Card No": "********43794",
            "Expiry": "04--30",
            "BANK": "CITY",
            "Card/Deduction Status": "N/A",
            "Brand": "Robi",
        }
    ]).to_excel(db_dir / "Database.xlsx", index=False)
    unbill_service.DATABASE_DIR = db_dir
    ir_status_service.IR_STATUS_DIR = tmp / "ir_status"

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        # Upload Current Balance CSV
        csv_data = (
            "MSISDN,IR Service Status,ACCT_CUR_BALANCE,UNBILLED_AMOUNT,CREDIT_EXPOSURE,CREDIT_LIMIT,DEPOSIT\n"
            "01844221919,Bar,1507.0575,200.5,1707.5575,7000,500\n"
        )
        r = c.post(
            "/ir-status/upload-current-balance",
            data={"file": (io.BytesIO(csv_data.encode()), "Current_Balance.csv")},
            content_type="multipart/form-data",
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        print("upload", r.status_code, r.get_json())
        assert r.status_code == 200 and r.get_json()["success"]

        r = c.get("/ir-status/api/lookup-msisdn?msisdn=01844221919")
        data = r.get_json()
        print("lookup", r.status_code, {k: data.get(k) for k in ["found","msisdn","company_name","bank","ir_service_status","current_balance","ir_unbilled","credit_exposure","initial_credit_limit","deposit_amount","card_no","expiry"]})
        assert data["found"] and data["current_balance"] == "1507.0575"
        assert data["ir_service_status"] == "Bar"
        assert data["initial_credit_limit"] == "7000"
        assert data["deposit_amount"] == "500"
        assert data["credit_exposure"] == "1707.5575"

        # Legacy route also merged
        r = c.get("/database/api/lookup-msisdn?msisdn=01844221919")
        legacy = r.get_json()
        assert legacy["found"] and legacy["current_balance"] == "1507.0575"
        assert legacy["card_no"] == "********43794"

        # Save mapping: map current_balance from Database column (impossible column -> fallback) and ir_service_status from CB
        r = c.post("/ir-status/api/config", json={"fields": [
            {"key": "current_balance", "source": "current_balance", "column": "UNBILLED_AMOUNT"},
        ]})
        print("save config", r.status_code, r.get_json()["success"])
        r = c.get("/ir-status/api/lookup-msisdn?msisdn=01844221919")
        assert r.get_json()["current_balance"] == "200.5"

        r = c.post("/ir-status/api/config/reset", json={})
        assert r.get_json()["success"]
        r = c.get("/ir-status/api/lookup-msisdn?msisdn=01844221919")
        assert r.get_json()["current_balance"] == "1507.0575"

        r = c.post("/ir-status/api/lookup-msisdns", json={"msisdns": ["01844221919"]})
        b = r.get_json()
        print("bulk", r.status_code, b["count"], b["results"][0]["current_balance"])
        assert b["success"] and b["results"][0]["current_balance"] == "1507.0575"

        r = c.get("/ir-status/api/columns")
        print("columns", r.get_json()["current_balance_columns"])
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("SMOKE OK")
