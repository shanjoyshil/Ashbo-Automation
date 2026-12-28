import re
import urllib.request

with urllib.request.urlopen("http://127.0.0.1:5000/ir-status", timeout=30) as r:
    html = r.read().decode("utf-8")

row = re.search(r'<tr data-field-key="initial_credit_limit".*?</tr>', html, re.S)
print(row.group(0)[:1200] if row else "ROW NOT FOUND")
print("virtual option present:", "Initial Credit Limit (Total Credit Limit - Deposit)" in html)
print("selected initial virtual:", bool(re.search(r'<option value="Initial Credit Limit \(Total Credit Limit - Deposit\)"\s+selected>', html)))
