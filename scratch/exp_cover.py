import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages, extract_chain_msisdns
import scratch.analyze_ir_dec as a

DHK = timezone(timedelta(hours=6))
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']
EXP = set(a.EXPECTED)

def dt(r):
    return datetime.fromisoformat(r['received_time']).astimezone(DHK).replace(tzinfo=None)

def tags(top, subj):
    t = ' '.join(top.split()).lower()
    out = []
    if 'card information updated accordingly' in t:
        out.append('A')
    if 'updated accordingly' in t and any(x in t for x in ['ir bill', 'ir service', 'one dollar', 'ir advance', 'deducted']):
        out.append('UPD')
    if 'ir bill updated' in t:
        out.append('IBU')
    if 'we have already updated' in t:
        out.append('ALREADY')
    if 'please arrange to create roaming account' in t:
        out.append('B')
    if 'checked till the below numbers' in t:
        out.append('CITY')
    if 'please deduct the roaming bill and update the card information' in t:
        out.append('REQ1')
    if 'credit card update' in t or 'card update' in (subj or '').lower():
        out.append('REQ2')
    return out

rows = []
for r in data:
    body = r.get('body') or ''
    subj = r.get('subject') or ''
    top, full = split_chain_messages(body)
    tg = tags(top, subj)
    if not tg:
        continue
    tnums = [str(x) for x in extract_chain_msisdns(top, subject=subj)]
    fnums = [str(x) for x in extract_chain_msisdns(full, subject=subj)]
    rows.append((dt(r), tg, tnums, fnums, r, top, full))

print('=== EXPECTED: email-level tags and whether number in top/full ===')
for n in a.EXPECTED:
    hits = []
    for d, tg, tn, fn, r, top, full in rows:
        if n in tn or n in fn or re.search(r'[\s\-]*'.join(n[-10:]), (r.get('subject') or '') + '\n' + (r.get('body') or '')):
            hits.append((d, tg, n in tn, n in fn, (r.get('subject') or '')[:50]))
    if not hits:
        print(n, 'NO TAGGED EMAIL')
        continue
    best = [h for h in hits if h[2] and set(h[1]) & {'A','UPD','IBU','ALREADY','B','CITY','REQ1'}]
    print(n, '| top-tag-hits:', [(h[0].strftime('%m-%d %H:%M'), ','.join(h[1]), h[4]) for h in best[:3]])
    if not best:
        print('    any:', [(h[0].strftime('%m-%d %H:%M'), ','.join(h[1]), 'top' if h[2] else 'full', h[4]) for h in hits[:4]])

print('\n=== TAGGED EMAILS WITH NON-EXPECTED NUMBERS (by tag/flags, filtered) ===')
for d, tg, tn, fn, r, top, full in sorted(rows):
    if not tg:
        continue
    # for CITY parse
    if 'CITY' in tg:
        m = re.search(r'checked till the below numbers?\s*([0-9\s\+\-]+?)(?:IRBILL|IRPREPAID|Regards)', top, re.I)
        if not m:
            continue
        nums = [str(x) for x in extract_chain_msisdns(m.group(1))]
        if not nums:
            dgs = re.sub(r'\D', '', m.group(1))
            nums = ['880' + dgs[-10:]] if len(dgs) >= 10 else []
    else:
        nums = tn or fn
    extras = [x for x in nums if x not in EXP]
    if extras:
        print(d.strftime('%m-%d %H:%M'), tg, 'tnums=', tn[:3], 'extra=', extras[:5], '|', (r.get('subject') or '')[:65])
