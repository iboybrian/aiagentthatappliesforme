import json
rows = [json.loads(l) for l in open('data/needs_review.jsonl', encoding='utf-8') if l.strip()]
ids = [1081, 1231, 1283, 1395, 1448, 1548, 1565, 1584, 3072, 3017, 2944, 2849, 2848, 1049]
for jid in ids:
    print(f"===== {jid} =====")
    for r in rows:
        if r['job_id'] == jid:
            print(f"  {r['ts'][:19]} resolved={r.get('resolved')} stage={r['stage']}")
            print(f"    {r['error'][:260].replace(chr(10), ' ')}")
    print()