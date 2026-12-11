import json, sqlite3
rows = [json.loads(l) for l in open('data/needs_review.jsonl', encoding='utf-8') if l.strip()]
ids = []
for r in rows:
    if not r.get('resolved') and r['job_id'] not in ids:
        ids.append(r['job_id'])
db = sqlite3.connect('data/jobbot.db')
db.row_factory = sqlite3.Row
for jid in ids:
    r = db.execute('select id,title,company,status,skip_reason,ats from jobs where id=?', (jid,)).fetchone()
    if r is None:
        print(f"{jid:6} | JOB MISSING")
        continue
    reason = (r['skip_reason'] or '').replace('\n', ' ')
    print(f"{jid:6} | {r['status']:9} | {(r['title'] or '')[:48]:48} | {r['company'][:22]:22} | {reason[:90]}")