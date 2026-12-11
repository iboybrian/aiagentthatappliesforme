import json, collections
rows = [json.loads(l) for l in open('data/needs_review.jsonl', encoding='utf-8') if l.strip()]
print('total lines:', len(rows))
print('resolved:', sum(1 for r in rows if r.get('resolved')))
print('pending:', sum(1 for r in rows if not r.get('resolved')))
pend = [r for r in rows if not r.get('resolved')]
by = collections.OrderedDict()
for r in pend:
    by.setdefault(r['job_id'], []).append(r)
print('\npending unique jobs:', len(by))
test = {1, 4}
real = []
for jid, rs in sorted(by.items()):
    r = rs[-1]
    tag = 'TEST' if jid in test else 'REAL'
    print(f"\n[{tag}] job {jid} | {len(rs)} entradas | {r['stage']} | {r['title'][:45]} | {r['company'][:22]}")
    print('   last:', r['ts'][:19], '|', r['error'][:180].replace('\n', ' '))
    if jid not in test:
        real.append(jid)
print('\nreal pending jobs:', len(real), real)
print('test entries:', sum(1 for r in pend if r['job_id'] in test))