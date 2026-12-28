import pandas as pd

path = r"C:\Users\HP\Desktop\update\data\ir_status\current_balance\current_balance.csv"
df = pd.read_csv(path, dtype=str).fillna("")
print(df.columns.tolist())
print(df[["MSISDN", "CURRENT_BALANCE", "DEPOSIT_AMOUNT", "TOTAL_CREDIT_LIMIT", "UNBILLED_AMOUNT", "CREDIT_EXPOSURE", "SUB_STATUS"]].head(10).to_string())
for c in ["CURRENT_BALANCE", "DEPOSIT_AMOUNT", "TOTAL_CREDIT_LIMIT", "UNBILLED_AMOUNT", "CREDIT_EXPOSURE", "SUB_STATUS"]:
    print(c, df[c].head(5).tolist(), "nonempty", int((df[c].str.strip() != "").sum()))

# Check config GET from live? use requests not installed; inspect directly via service.
from processes.ir_status.service import IRStatusService
svc = IRStatusService()
fields = svc.get_fields()
for f in fields:
    print(f["key"], "|", f["source"], "|", f["column"], "| db:", f["database_column"], "| cb:", f["current_balance_column"])
