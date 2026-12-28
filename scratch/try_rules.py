import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages, extract_chain_msisdns
import scratch.analyze_ir_dec as a

DHK = timezone(timedelta(hours=6))
UTC = timezone.utc
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']
EXP = set(a.EXPECTED)

def prep(r):
    return {
        'raw': datetime.fromisoformat(r['received_time']),
        'subj': r.get('subject') or '',
        'body': r.get('body') or '',
        'sender': r.get('sender_email') or '',
    }

rows = [prep(r) for r in data]

def numbers_for(top, full, subj):
    nums = extract_chain_msisdns(top, subject=subj)
    if not nums:
        nums = extract_chain_msisdns(full, subject=subj)
    return [str(x) for x in nums]

def city_number(top):
    m = re.search(r'checked till the below numbers?\s*([0-9\s\+\-]+?)(?:IRBILL|IRPREPAID|Regards)', top, re.I)
    if not m:
        return []
    nums = extract_chain_msisdns(m.group(1))
    if nums:
        return [str(x) for x in nums]
    d = re.sub(r'\D', '', m.group(1))
    return ['880' + d[-10:]] if len(d) >= 10 else []

def tags(top):
    t = ' '.join(top.split()).lower()
    out = []
    if 'card information updated accordingly' in t:
        out.append('A')
    if 'one dollar updated accordingly' in t:
        out.append('1$')
    if 'ir bill updated' in t:
        out.append('IBU')
    if 'we have already updated' in t:
        out.append('ALREADY')
    if 'please arrange to create roaming account' in t:
        out.append('B')
    if 'please activate prepaid ir service' in t:
        out.append('C')
    if 'checked till the below numbers' in t and 'irbill' in t:
        out.append('CITY')
    return out

def run(keep_tags, date_mode='utc', verbose=True):
    got = {}
    for r in rows:
        if date_mode == 'utc':
            d = r['raw'].astimezone(UTC)
            if not (d.strftime('%Y-%m-%d') >= '2026-12-01' and d.strftime('%Y-%m-%d') <= '2026-12-10'):
                continue
        top, full = split_chain_messages(r['body'])
        tg = tags(top)
        use = [t for t in tg if t in keep_tags]
        if not use:
            continue
        nums = city_number(top) if 'CITY' in tg else numbers_for(top, full, r['subj'])
        for n in nums:
            got.setdefault(n, []).append((r['raw'].astimezone(DHK).strftime('%m-%d %H:%M'), use, r['subj'][:55]))
    missing = sorted(EXP - set(got))
    extra = sorted(set(got) - EXP)
    if verbose:
        print('KEEP', keep_tags, 'date', date_mode, '| covered', len(EXP & set(got)), '/', len(EXP), '| extra', len(extra))
        print('  MISSING:', missing)
        print('  EXTRA:', extra)
    return got

all_tags = {'A', '1$', 'IBU', 'ALREADY', 'B', 'C', 'CITY'}
for tags_ in [
    {'A', 'B'},
    {'A', '1$', 'B'},
    {'A', '1$', 'IBU', 'B'},
    {'A', '1$', 'IBU', 'ALREADY', 'B'},
    {'A', '1$', 'IBU', 'ALREADY', 'B', 'CITY'},
    {'A', '1$', 'IBU', 'ALREADY', 'B', 'C', 'CITY'},
]:
    for dm in ['utc', 'dhk', 'none']:
        run(tags_, dm)

# Detail for chosen combination
g = run({'A', '1$', 'IBU', 'ALREADY', 'B', 'C', 'CITY'}, 'utc', verbose=False)
print('\nDETAIL missing:')
for n in sorted(EXP - set(g)):
    print(' ', n)
print('\nDETAIL extra:')
for n in sorted(set(g) - EXP):
    print(' ', n, g[n][:2])
print('\nDETAIL expected rows:')
for n in a.EXPECTED:
    print(' ', n, g.get(n, [])[:3])
