"""Focused per-number summary for Dec 1-10 IR Evening analysis."""
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.models import Email
from processes.ir_evening.parser import (
    _detect_category, classify_and_parse_email, parse_evening_emails, split_chain_messages,
)
from processes.ir_evening.rules import DEFAULT_RULES, load_rules

EXPECTED = """8801895766616 8801844487729 8801678000471 8801678000457 8801670519765
8801847124005 8801817043435 8801805596525 8801895609978 8801895658289
8801819771445 8801711512325 8801841944488 8801841042725 8801885644444
8801844146104 8801833314755 8801810177050 8801673666888 8801819558517
8801868897757 8801826999999 8801613636169 8801678860791 8801833102628
8801611775127 8801678861199 8801678862892 8801871001939 8801847134444
8801819557119 8801881334455 8801888818603 8801894708007 8801819228590
8801847102288 8801819316466 8801819326748 8801713040540 8801833168336
8801888812010 8801819258207 8801819223346 8801837789246""".split()

DHK = timezone(timedelta(hours=6))


def load_emails(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for row in data["emails"]:
        rt = row.get("received_time")
        if isinstance(rt, str):
            rt = datetime.fromisoformat(rt)
        if rt and rt.tzinfo is not None:
            rt_dhk = rt.astimezone(DHK).replace(tzinfo=None)
        else:
            rt_dhk = rt
        row["received_time"] = rt_dhk
        out.append(Email(**{k: row.get(k) for k in (
            "entry_id", "subject", "sender_email", "received_time", "body", "html_body", "attachment_count", "folder_name"
        )}))
    return out, data


def numbers_in(text):
    return set(re.findall(r"(?<!\d)8801\d{9}(?!\d)", text or ""))


def main():
    emails, meta = load_emails(ROOT / "scratch" / "ir_dec1_10_inbox_sent.json")
    res_def = parse_evening_emails(emails, rules=DEFAULT_RULES)
    cur = load_rules()
    res_cur = parse_evening_emails(emails, rules=cur)

    def all_rows(res):
        rows = []
        for key in ("prepaid_rows", "postpaid_rows", "postpaid_and_card_rows"):
            for r in res[key]:
                rows.append((key, r))
        return rows

    def nums(res, key=None):
        if key:
            return {str(r["msisdn"]) for r in res[key]}
        return {str(r["msisdn"]) for k, r in all_rows(res)}

    print("DEFAULT rules counts:", {k: len(res_def[k]) for k in ("prepaid_rows", "postpaid_rows", "postpaid_and_card_rows")})
    print("CURRENT rules counts:", {k: len(res_cur[k]) for k in ("prepaid_rows", "postpaid_rows", "postpaid_and_card_rows")})

    print("\n== EXPECTED missing under DEFAULT rules ==")
    missing_def = [n for n in EXPECTED if n not in nums(res_def)]
    print(len(missing_def), missing_def)
    print("\n== EXPECTED missing under CURRENT rules ==")
    missing_cur = [n for n in EXPECTED if n not in nums(res_cur)]
    print(len(missing_cur), missing_cur)

    # Map number -> emails where appears in top or full
    mentions = defaultdict(list)
    for e in emails:
        body = e.body or ""
        txt = (e.subject or "") + "\n" + body
        for n in numbers_in(txt):
            mentions[n].append(e)
        # Also digits-only matching for spaced numbers (01819 558517 etc.)
        # normalized body digits with 880 prefix omitted

    print("\n== PER EXPECTED NUMBER COVERAGE ==")
    for n in EXPECTED:
        l10 = n[-10:]
        found = []
        for e in emails:
            body = e.body or ""
            # flexible spaced match for last 10 digits
            pat = r"[\s\-]*".join(l10)
            if n in (e.subject or "") + body or re.search(pat, (e.subject or "") + body):
                found.append(e)
        # dedup
        found = list({id(e): e for e in found}.values())
        in_def = n in nums(res_def)
        in_cur = n in nums(res_cur)
        print(f"\n### {n} | def={in_def} cur={in_cur} | mention_emails={len(found)}")
        # summarize matching emails (most relevant: classifiable or subjects)
        shown = 0
        for e in sorted(found, key=lambda x: x.received_time or datetime.min, reverse=True):
            parsed = classify_and_parse_email(e, rules=DEFAULT_RULES)
            top = split_chain_messages(e.body or "")[0]
            cat_top = _detect_category(top, rules=DEFAULT_RULES)
            body = e.body or ""
            # does number appear in top?
            in_top = (n in top) or bool(re.search(r"[\s\-]*".join(l10), top))
            if parsed or in_top or shown < 2:
                subj = (e.subject or "")[:88]
                print(f"   {e.received_time} | top={in_top} cat_top={cat_top} parsed={parsed and (parsed['category'], parsed['msisdns'])} | {subj}")
                shown += 1

    print("\n== CURRENT-RULES EXTRA rows and why matched ==")
    exp = set(EXPECTED)
    seen = set()
    for key, r in all_rows(res_cur):
        n = str(r["msisdn"])
        if n in exp or n in seen:
            continue
        seen.add(n)
        print(f"\n### EXTRA {n} ({key} {r.get('source_type','')}) | {r.get('received_time')} | {r.get('subject','')[:90]}")
        # locate matching email
        for e in emails:
            if (e.subject or "") == (r.get("subject") or ""):
                top = split_chain_messages(e.body or "")[0]
                print("   matched by top category:", _detect_category(top, rules=cur))
                idx = top.lower().find((cur.get("postpaid_triggers") or [""])[0][:40])
                print("   TOP TEXT:", top[:700].replace("\n", " / "))
                break


if __name__ == "__main__":
    main()
