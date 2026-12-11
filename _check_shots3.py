import json, re, os
rows = [json.loads(l) for l in open('data/needs_review.jsonl', encoding='utf-8') if l.strip()]
for jid in (1283, 1395, 1448, 1548, 1584, 2849, 2848):
    recs = [r for r in rows if r['job_id'] == jid and not r.get('resolved')]
    if not recs:
        print(jid, 'no unresolved'); continue
    r = recs[-1]
    m = re.search(r'(data[\\/][^\s,]+\.png)', r['error'])
    p = m.group(1).replace('\\', '/') if m else None
    print(jid, '|', r['error'][:120].replace('\n', ' '))
    print('   ', p, '|', bool(p) and os.path.exists(p))