import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages

DHK = timezone(timedelta(hours=6))
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']
nums = sys.argv[1:]
for n in nums:
    print('=' * 100)
    print(n)
    for r in sorted(data, key=lambda x: x.get('received_time') or ''):
        body = r.get('body') or ''
        subj = r.get('subject') or ''
        if not re.search(r'[\s\-]*'.join(n[-10:]), body + '\n' + subj):
            continue
        rt = datetime.fromisoformat(r['received_time'])
        top, full = split_chain_messages(body)
        print('--- rawUTC', rt.strftime('%m-%d %H:%M'), '| dhk', rt.astimezone(DHK).strftime('%m-%d %H:%M'), '|', r.get('sender_email'), '|', subj[:100])
        print('  TOP:', re.sub(r'\s+', ' ', top)[:360])
