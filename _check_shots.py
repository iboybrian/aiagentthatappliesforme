import json, re, os
rows = [json.loads(l) for l in open('data/needs_review.jsonl', encoding='utf-8') if l.strip()]
for jid in (2216, 1049, 1081, 3172, 3160, 2759, 1778, 2034, 2894, 3386):
    recs = [r for r in rows if r['job_id'] == jid and not r.get('resolved')]
    if not recs:
        print(jid, 'none'); continue
    r = recs[-1]
    m = re.search(r'(data[\\/][^\s,]+\.png)', r['error'])
    p = m.group(1).replace('\\', '/') if m else None
    print(jid, '|', r['error'][:110].replace('\n', ' '))
    print('   path:', p, 'exists:', bool(p) and os.path.exists(p))