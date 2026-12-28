import sys
sys.path.insert(0, ".")
from processes.payment.breakdown_processor import evaluate_excel_formula

ctx = {
    "WIC": "KCP",
    "AMOUNT": "16561",
    "CHQ_NO": "9240401",
    "AUTH_CODE": "002092",
    "COMPANY": "Little Feat Pvt Ltd",
}

print("FTR:", evaluate_excel_formula('={WIC} & "_BDT" & {AMOUNT}', ctx))
print("CHQ:", evaluate_excel_formula('="CHQ" & {CHQ_NO} & "_BDT" & {AMOUNT}', ctx))
print("CASH:", evaluate_excel_formula('={WIC} & "_BDT" & {AMOUNT}', ctx))
print("CARD:", evaluate_excel_formula('={WIC} & "_AUTH" & {AUTH_CODE} & "_BDT" & {AMOUNT}', ctx))
