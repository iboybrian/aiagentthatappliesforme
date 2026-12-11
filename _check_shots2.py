import json, re, os
rows = [json.loads(l) for l in open('data/needs_review.jsonl', encoding='utf-8') if l.strip()]
jobs = [1154, 1214, 1235, 1238, 1239, 1345, 1412, 1437, 1501, 1554, 1575, 3145, 2216]
for jid in jobs:
    recs = [r for r in rows if r['job_id'] == jid and not r.get('resolved')]
    if not recs:
        print(jid, 'none'); continue
    r = recs[-1]
    m = re.search(r'(data[\\/][^\s,]+\.png)', r['error'])
    p = m.group(1).replace('\\', '/') if m else None
    print(f"### {jid} | {r['title'][:50]} | {r['company']}")
    print('ERR:', r['error'][:300].replace('\n', ' '))
    print('SHOT:', p, '| exists:', bool(p) and os.path.exists(p))
    print()