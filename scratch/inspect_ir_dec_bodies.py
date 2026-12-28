"""Print email bodies for numbers given on command line."""
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from processes.ir_evening.parser import split_chain_messages

DHK = timezone(timedelta(hours=6))
data = json.loads((ROOT / "scratch" / "ir_dec1_10_inbox_sent.json").read_text(encoding="utf-8"))
emails = data["emails"]

nums = sys.argv[1:]
max_show = 4
for n in nums:
    l10 = n[-10:]
    pat = r"[\s\-]*".join(l10)
    hits = []
    for row in emails:
        body = row.get("body") or ""
        subj = row.get("subject") or ""
        if n in body + subj or re.search(pat, body + subj):
            hits.append(row)
    hits.sort(key=lambda r: r.get("received_time") or "")
    print(f"\n{'='*90}\nNUMBER {n}: {len(hits)} hits")
    for row in hits[-max_show:]:
        rt = row.get("received_time")
        try:
            dt = datetime.fromisoformat(rt).astimezone(DHK).strftime("%Y-%m-%d %H:%M Dhaka")
        except Exception:
            dt = str(rt)
        body = (row.get("body") or "").replace("\r", "")
        top = split_chain_messages(body)[0]
        print(f"\n--- {dt} | FROM {row.get('sender_email')} | SUBJ {row.get('subject')}")
        print("TOP BODY:")
        print(top[:1400])
