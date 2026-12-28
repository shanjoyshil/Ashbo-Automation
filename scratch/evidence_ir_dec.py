"""Show top-body evidence emails for each expected number (Dhaka times)."""
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from processes.ir_evening.parser import split_chain_messages

DHK = timezone(timedelta(hours=6))
EXPECTED = """8801895766616 8801844487729 8801678000471 8801678000457 8801670519765
8801847124005 8801817043435 8801805596525 8801895609978 8801895658289
8801819771445 8801711512325 8801841944488 8801841042725 8801885644444
8801844146104 8801833314755 8801810177050 8801673666888 8801819558517
8801868897757 8801826999999 8801613636169 8801678860791 8801833102628
8801611775127 8801678861199 8801678862892 8801871001939 8801847134444
8801819557119 8801881334455 8801888818603 8801894708007 8801819228590
8801847102288 8801819316466 8801819326748 8801713040540 8801833168336
8801888812010 8801819258207 8801819223346 8801837789246""".split()

data = json.loads((ROOT / "scratch" / "ir_dec1_10_inbox_sent.json").read_text(encoding="utf-8"))
emails = data["emails"]
for row in emails:
    rt = row.get("received_time")
    try:
        row["_dt"] = datetime.fromisoformat(rt).astimezone(DHK).replace(tzinfo=None)
    except Exception:
        row["_dt"] = None

CONFIRM_HINTS = [
    "card information updated accordingly",
    "updated accordingly",
    "ir service is ok",
    "ir service ok",
    "ir service is active",
    "ir bill deducted amount",
    "ir bill bdt",
    "as per dcrm",
    "please arrange to create roaming account",
    "activate prepaid ir service",
    "roaming account",
    "ir activated",
    "card info updated",
]


def flexible_find(num, text):
    l10 = num[-10:]
    pat = r"[\s\-]*".join(l10)
    return bool(re.search(pat, text or ""))


for n in EXPECTED:
    hits = []
    for row in emails:
        body = row.get("body") or ""
        subj = row.get("subject") or ""
        top = split_chain_messages(body)[0]
        in_top = flexible_find(n, top) or flexible_find(n, subj)
        in_full = flexible_find(n, body)
        if in_full:
            hints = [h for h in CONFIRM_HINTS if h in (top + "\n" + subj).lower()]
            hits.append((in_top, hints, row, top))
    # prefer top hits with confirmation hints
    hits.sort(key=lambda x: (x[0], bool(x[1]), x[2]["_dt"] or datetime.min), reverse=True)
    print(f"\n### {n} | total={len(hits)} top={sum(1 for h in hits if h[0])}")
    shown = 0
    for in_top, hints, row, top in hits:
        if not in_top and shown >= 1:
            continue
        text = re.sub(r"\s+", " ", top)[:330]
        print(f"  [{'TOP' if in_top else 'quoted'}] {row['_dt']} | {row.get('sender_email')} | {str(row.get('subject'))[:85]}")
        print(f"      hints={hints} | {text}")
        shown += 1
        if shown >= 3:
            break
