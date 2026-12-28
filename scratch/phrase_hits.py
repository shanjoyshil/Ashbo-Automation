import json, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, '.')
from processes.ir_evening.parser import split_chain_messages, extract_chain_msisdns
import scratch.analyze_ir_dec as a

DHK = timezone(timedelta(hours=6))
data = json.loads(Path('scratch/ir_dec1_10_inbox_sent.json').read_text(encoding='utf-8'))['emails']
EXP = set(a.EXPECTED)
phrases = [
    'we have set ir credit limit',
    'ir bill deducted amount',
    'please deduct the roaming bill and update the card information',
    'credit card update beside postpaid ir number',
    'checked till the below numbers',
    'one dollar updated accordingly',
    'ir bill updated',
    'we have already updated',
    'card information updated accordingly',
    'please arrange to create roaming account',
]
for ph in phrases:
    print('=' * 90)
    print('PHRASE:', ph)
    for r in sorted(data, key=lambda x: x['received_time']):
        rt = datetime.fromisoformat(r['received_time'])
        subj = r.get('subject') or ''
        body = r.get('body') or ''
        top, full = split_chain_messages(body)
        t = ' '.join(top.split()).lower()
        s = ' '.join(subj.split()).lower()
        if ph in t or ph in s:
            nums = [str(x) for x in extract_chain_msisdns(top, subject=subj)]
            if not nums:
                nums = [str(x) for x in extract_chain_msisdns(full, subject=subj)]
            tag = 'EXP' if any(n in EXP for n in nums) else 'EXTRA'
            print(rt.astimezone(DHK).strftime('%m-%d %H:%M'), tag, nums[:4], '|', r.get('sender_email'), '|', subj[:70])
