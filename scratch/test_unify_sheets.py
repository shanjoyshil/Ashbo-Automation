import sys
sys.path.insert(0, ".")
import pandas as pd
from processes.payment.collection_processor import normalize_amount

xls = pd.ExcelFile("data/payment/database/Payment_Database.xlsx")
print("Sheet names in file:", xls.sheet_names)

sheets_summary = []
all_rows = []

for s in xls.sheet_names:
    if s.upper() in ["FAILED DATA", "SUMMARY", "SHEET_LOG"]:
        continue
    df_s = pd.read_excel(xls, sheet_name=s)
    cols_map = {str(c).lower().strip(): c for c in df_s.columns}
    
    # Check if this sheet has amount column
    amt_col = next((cols_map[a] for a in ["chq amount", "cash / card amount", "amount’s", "amount", "paid amount", "bdt"] if a in cols_map), None)
    comp_col = next((cols_map[a] for a in ["company name", "company", "company's name", "customer name"] if a in cols_map), None)
    
    if not amt_col:
        print(f"Skipping sheet {s} (no amount col)")
        continue
        
    valid_count = 0
    sheet_sum = 0.0
    for idx, r in df_s.iterrows():
        amt_raw = r.get(amt_col) if amt_col else 0
        amt_val = normalize_amount(amt_raw)
        if amt_val <= 0:
            continue
        comp_val = str(r.get(comp_col) or "").strip()
        if not comp_val or comp_val.lower() == "nan":
            continue
        valid_count += 1
        sheet_sum += amt_val
        all_rows.append(r)
        
    sheets_summary.append({"name": s, "records": valid_count, "total_amount": round(sheet_sum, 2)})

print("Sheets summary:", sheets_summary)
print("Total vouchers across sheets:", len(all_rows))
