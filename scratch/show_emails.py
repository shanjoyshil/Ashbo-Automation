import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages, extract_chain_msisdns

DHK = timezone(timedelta(hours=6))
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']
terms = sys.argv[1:]
for term in terms:
    print('#' * 110)
    print('TERM:', term)
    for r in sorted(data, key=lambda x: x['received_time']):
        subj = r.get('subject') or ''
        body = r.get('body') or ''
        if term.lower() not in subj.lower() and term.lower() not in body.lower():
            continue
        rt = datetime.fromisoformat(r['received_time'])
        top, full = split_chain_messages(body)
        print('---', rt.astimezone(DHK).strftime('%m-%d %H:%M'), '|', r.get('sender_email'), '|', subj[:120])
        print('TOP:', re.sub(r'\s+', ' ', top)[:1700])
