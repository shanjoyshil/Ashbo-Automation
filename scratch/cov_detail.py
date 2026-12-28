import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages, extract_chain_msisdns
import scratch.analyze_ir_dec as a

DHK = timezone(timedelta(hours=6))
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']

def dt(r):
    return datetime.fromisoformat(r['received_time']).astimezone(DHK).replace(tzinfo=None)

def cand(top, subj):
    t = ' '.join(top.split()).lower()
    tags = []
    if 'card information updated accordingly' in t:
        tags.append('A')
    if 'updated accordingly' in t and any(x in t for x in ['ir bill', 'ir service', 'one dollar', 'ir advance', 'deducted']):
        tags.append('UPD')
    if 'ir bill updated' in t:
        tags.append('IBU')
    if 'we have already updated' in t:
        tags.append('ALREADY')
    if 'please arrange to create roaming account' in t:
        tags.append('B')
    if 'checked till the below numbers' in t:
        tags.append('CITY')
    if 'please deduct the roaming bill and update the card information' in t:
        tags.append('REQ1')
    if 'credit card update' in t or 'card update' in (subj or '').lower():
        tags.append('REQ2')
    return tags

rows = []
for r in data:
    body = r.get('body') or ''
    subj = r.get('subject') or ''
    top, full = split_chain_messages(body)
    tags = cand(top, subj)
    if not tags:
        continue
    if 'CITY' in tags:
        m = re.search(r'checked till the below numbers?\s*([0-9\s\+\-]+?)(?:IRBILL|IRPREPAID|Regards)', top, re.I)
        if not m:
            continue
        nums = [str(x) for x in extract_chain_msisdns(m.group(1))]
        if not nums:
            d = re.sub(r'\D', '', m.group(1))
            nums = ['880' + d[-10:]] if len(d) >= 10 else []
    else:
        nums = [str(x) for x in extract_chain_msisdns(full, subject=subj)]
    rows.append((dt(r), tags, nums, subj[:75], r.get('sender_email')))

for n in a.EXPECTED:
    hits = [r for r in rows if n in r[2]]
    if not hits:
        print(n, '=> NONE')
        continue
    desc = []
    for r in hits[:4]:
        desc.append('{} {} | {}'.format(r[0].strftime('%m-%d %H:%M'), ','.join(r[1]), r[3][:50]))
    print(n, '=>', ' || '.join(desc))

print('\n=== ROW CONTRIBUTIONS WITH EXTRAS ===')
EXP = set(a.EXPECTED)
for r in sorted(rows):
    extra = [m for m in r[2] if m not in EXP]
    if extra:
        print(r[0], r[1], 'extra=', extra, '|', r[3])
