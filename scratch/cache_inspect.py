import sqlite3, json
con = sqlite3.connect('data/portal_state.db')
rows = con.execute("select namespace, run_id, created_at, length(payload_json) from cached_runs order by created_at desc").fetchall()
print('cached_runs', len(rows))
for r in rows[:20]:
    print(r)
for ns, rid, created, ln in rows:
    if ns == 'ir_evening':
        data = json.loads(con.execute("select payload_json from cached_runs where namespace=? and run_id=?", (ns, rid)).fetchone()[0])
        print('\nRUN', rid, created, data.get('report_date'), data.get('date_from'), data.get('date_to'))
        print('counts', data.get('total_scanned'), data.get('matched_emails'), data.get('prepaid_count'), data.get('postpaid_count'), data.get('postpaid_and_card_count'))
        nums = sorted({str(r['msisdn']) for r in data.get('postpaid_and_card_rows', [])})
        print('combined unique', len(nums), nums[:60])
        print('postpaid unique', len({str(r['msisdn']) for r in data.get('postpaid_rows', [])}))
jobs = con.execute("select job_type, job_id, status, created_at, length(payload_json) from jobs order by created_at desc").fetchall()
print('\njobs', len(jobs))
for j in jobs[:20]:
    print(j)
for jt, jid, st, created, ln in jobs:
    if jt == 'ir_evening':
        p = json.loads(con.execute("select payload_json from jobs where job_type=? and job_id=?", (jt, jid)).fetchone()[0])
        d = p.get('data') or {}
        print('\nJOB', jid, st, created, p.get('report_date'), p.get('date_from'), p.get('date_to'))
        print('counts', d.get('total_scanned'), d.get('matched_emails'), d.get('prepaid_count'), d.get('postpaid_count'), d.get('postpaid_and_card_count'))
        nums = sorted({str(r['msisdn']) for r in d.get('postpaid_and_card_rows', [])})
        print('combined unique', len(nums), nums[:60])
