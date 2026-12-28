import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages, extract_chain_msisdns

DHK = timezone(timedelta(hours=6))
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']
for n, min_date, max_date in [
    ('8801819326748', '2026-12-10', '2026-12-11'),
    ('8801678861199', '2026-12-07', '2026-12-08'),
    ('8801888818603', '2026-12-08', '2026-12-09'),
    ('8801841944488', '2026-12-03', '2026-12-04'),
]:
    print('=' * 100)
    print(n)
    for r in sorted(data, key=lambda x: x['received_time']):
        rt = datetime.fromisoformat(r['received_time'])
        dhk = rt.astimezone(DHK).strftime('%Y-%m-%d %H:%M')
        if not (min_date <= dhk[:10] <= max_date):
            continue
        body = r.get('body') or ''
        subj = r.get('subject') or ''
        if not re.search(r'[\s\-]*'.join(n[-10:]), body + '\n' + subj):
            continue
        top, full = split_chain_messages(body)
        print('---', dhk, '|', r.get('sender_email'), '|', subj)
        print(' TOP:', re.sub(r'\s+', ' ', top)[:1200])
        print(' MSISDN top:', extract_chain_msisdns(top, subject=subj), '| full:', extract_chain_msisdns(full, subject=subj))
        for ph in ['card information updated accordingly', 'please arrange to create roaming account', 'updated accordingly']:
            idx = top.lower().find(ph)
            if idx >= 0:
                print('   PHRASE', ph, 'at', idx, ':', re.sub(r'\s+', ' ', top[max(0, idx - 80): idx + 220]))
