"""Analyze Dec 1-10 IR Evening dump against expected numbers."""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.models import Email
from processes.ir_evening.parser import (
    _detect_category,
    classify_and_parse_email,
    parse_evening_emails,
    split_chain_messages,
)
from processes.ir_evening.rules import DEFAULT_RULES, load_rules

EXPECTED = """8801895766616
8801844487729
8801678000471
8801678000457
8801670519765
8801847124005
8801817043435
8801805596525
8801895609978
8801895658289
8801819771445
8801711512325
8801841944488
8801841042725
8801885644444
8801844146104
8801833314755
8801810177050
8801673666888
8801819558517
8801868897757
8801826999999
8801613636169
8801678860791
8801833102628
8801611775127
8801678861199
8801678862892
8801871001939
8801847134444
8801819557119
8801881334455
8801888818603
8801894708007
8801819228590
8801847102288
8801819316466
8801819326748
8801713040540
8801833168336
8801888812010
8801819258207
8801819223346
8801837789246""".split()

REPORT_SEEN = """8801886994444
8801844506608
8801819228590
8801894708007
8801888818603
8801847134444
8801871001939
8801709031800
8801678862892
8801611775127
8801833102628
8801886994444
8801805467786
8801810147691
8801673666888
8801819558517
8801819558517
8801844146104
8801833314755
8801841944488
8801885644444
8801841042725
8801833122123
8801847350005
8801711512325
8801833122123
8801841944488
8801841042725
8801847350005
8801885644444
8801895658289
8801670519765
8801895609978
8801844487729
8801805596525
8801844287959
8801895766616
8801844487729
8801805596525
8801805596525
8801847323497
8801819559073
8801819815802
8801678060987""".split()


def load_emails(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for row in data["emails"]:
        rt = row.get("received_time")
        if isinstance(rt, str):
            try:
                rt = datetime.fromisoformat(rt)
            except Exception:
                pass
        row["received_time"] = rt
        out.append(Email(**{k: row.get(k) for k in (
            "entry_id", "subject", "sender_email", "received_time", "body", "html_body", "attachment_count", "folder_name"
        )}))
    return out, data


def last10(n):
    return n[-10:]


def main():
    dump_path = sys.argv[1] if len(sys.argv) > 1 else ROOT / "scratch" / "ir_dec1_10_inbox_sent.json"
    emails, meta = load_emails(dump_path)
    print("Loaded", len(emails), "emails", meta.get("date_from"), "->", meta.get("date_to"))
    print("Folders:", meta.get("folder_stats"))

    cur_rules = load_rules()
    print("\nCURRENT RULES IN DATA FILE:")
    for k, v in cur_rules.items():
        print(" ", k, "=", v)

    for label, rules in (("CURRENT", cur_rules), ("DEFAULTS", DEFAULT_RULES)):
        res = parse_evening_emails(emails, rules=rules)
        print(f"\n===== {label} RULES RESULT =====")
        print("scanned", res["total_scanned"], "matched", res["matched_emails"],
              "prepaid", res["prepaid_count"], "postpaid", res["postpaid_count"],
              "combined", res["postpaid_and_card_count"], "card_only", res["card_update_only_count"])
        for key in ("prepaid_rows", "postpaid_rows", "postpaid_and_card_rows"):
            nums = [str(r["msisdn"]) for r in res[key]]
            print(f" {key}: {len(nums)} rows, {len(set(nums))} unique")
            for r in res[key]:
                print("   ", r.get("source_type", key), r["msisdn"], "|", r.get("received_time"), "|", r.get("subject", "")[:95])

    # Compare expected vs CURRENT report rows (all sections)
    res = parse_evening_emails(emails, rules=cur_rules)
    report_nums = []
    for key in ("prepaid_rows", "postpaid_rows", "postpaid_and_card_rows"):
        report_nums += [str(r["msisdn"]) for r in res[key]]
    report_unique = set(report_nums)
    expected_set = set(EXPECTED)
    print("\n===== EXPECTED vs CURRENT REPORT =====")
    print("Expected unique:", len(expected_set), "Report unique:", len(report_unique), "Report rows:", len(report_nums))
    print("\nExpected numbers MISSING from report:", len(expected_set - report_unique))
    for n in EXPECTED:
        if n not in report_unique:
            print("  MISSING", n)
    print("\nReport numbers NOT in expected:", len(report_unique - expected_set))
    for n in sorted(report_unique - expected_set):
        print("  EXTRA", n, "x", report_nums.count(n))

    # For each expected number, find all emails mentioning it (last10 / full / 01.. variants)
    print("\n===== EXPECTED NUMBER EMAIL MENTIONS (not in report) =====")
    norm_bodies = []
    for e in emails:
        text = ((e.subject or "") + "\n" + (e.body or "") + "\n" + (e.html_body or "")).lower()
        digits_only = re.sub(r"\D", "", text)
        norm_bodies.append((e, text, digits_only))

    for n in EXPECTED:
        if n in report_unique:
            continue
        l10 = last10(n)
        mentions = []
        for e, text, digits in norm_bodies:
            if n in text or l10 in digits or ("0" + l10) in text or ("+88" + l10) in text:
                mentions.append(e)
        print(f"\n--- {n}: {len(mentions)} mention emails ---")
        for e in mentions:
            chain = (e.body or "")
            top, full = split_chain_messages(chain)
            cat_top = _detect_category(top, rules=cur_rules)
            cat_full = _detect_category(full, rules=cur_rules)
            parsed = classify_and_parse_email(e, rules=cur_rules)
            print(f"  {e.received_time} | {e.folder_name} | {e.subject[:100]}")
            print(f"      cat_top={cat_top} cat_full={cat_full} parsed={parsed and (parsed['category'], parsed['msisdns'])}")
            # excerpt around number
            for m in re.finditer(re.escape(n) + "|" + re.escape(l10), (e.body or "")):
                s = max(0, m.start() - 90)
                ex = (e.body or "")[s:m.end() + 60].replace("\r", " ").replace("\n", " / ")
                print("      EXCERPT:", ex[:260])
                break

    # Inspect extra numbers: where did they come from?
    print("\n===== EXTRA NUMBER SOURCE EMAILS (CURRENT RULES) =====")
    for key in ("prepaid_rows", "postpaid_rows", "postpaid_and_card_rows"):
        for r in res[key]:
            n = str(r["msisdn"])
            if n in expected_set:
                continue
            print(f"\n--- {n} from {key} {r.get('source_type','')} | {r.get('received_time')} | {r.get('subject','')[:100]}")
            # find matching email by subject/time
            for e in emails:
                if (e.subject or "")[:100] == (r.get("subject") or "")[:100]:
                    cat = _detect_category(split_chain_messages(e.body or "")[0], rules=cur_rules)
                    print(f"    email folder={e.folder_name} cat_top={cat}")
                    idx = (e.body or "").find(n) if n in (e.body or "") else (e.body or "").find(n[-10:])
                    if idx >= 0:
                        print("    EXCERPT:", (e.body or "")[max(0, idx-120):idx+80].replace("\n", " / ")[:300])
                    break


if __name__ == "__main__":
    main()
