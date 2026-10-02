"""Score new postings against the three resumes and pick the best resume.

    python -m jobbot.score               # score up to 30 new postings
    python -m jobbot.score --limit 5

Postings whose best score is under 60 are marked skipped (no notification).
The rest become 'queued' with all three scores saved.
"""

import argparse
import sys

from pathlib import Path

from jobbot import db, facts, llm, resumes, scoring
from jobbot.env import load_env


def run(conn, client, resume_texts, limit=30, threshold=scoring.THRESHOLD, model=None, out=print, facts_text=""):
    model = model or llm.model_name()
    jobs = conn.execute("SELECT * FROM jobs WHERE status='new' ORDER BY id LIMIT ?", (limit,)).fetchall()
    tally = {"queued": 0, "skipped": 0, "errors": 0, "cache_read": 0, "input": 0, "output": 0}
    for job in jobs:
        try:
            result, usage = scoring.score_job(client, job, resume_texts, model=model, facts_text=facts_text)
        except Exception as e:  # leave the job as 'new' so the next run retries it
            tally["errors"] += 1
            out(f"  ERROR  {job['title'][:50]}: {str(e)[:100]}")
            continue
        db.record_scores(conn, job["id"], result.scores)
        key, best = result.best
        tally["input"] += usage.input
        tally["output"] += usage.output
        tally["cache_read"] += usage.cached
        if best >= threshold:
            conn.execute("UPDATE jobs SET status='queued' WHERE id=?", (job["id"],))
            conn.commit()
            tally["queued"] += 1
            out(f"  {best:3d} {key:16s} QUEUED  {job['title'][:45]} - {job['company']}")
        else:
            db.skip_job(conn, job["id"], f"fit {best} ({key}) below {threshold}")
            tally["skipped"] += 1
            out(f"  {best:3d} {key:16s} skipped {job['title'][:45]} - {job['company']}")
        out(f"        why: {result.scores[key][1][:130]}")
        if result.blockers:
            out(f"        blockers: {'; '.join(result.blockers)[:110]}")
    return tally


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--model", default=None)
    ap.add_argument("--threshold", type=int, default=scoring.THRESHOLD)
    args = ap.parse_args()
    load_env()
    try:
        client = llm.make_client()
    except llm.LLMError as e:
        sys.exit(str(e))
    conn = db.connect(args.db)
    facts_text = ""
    if Path(facts.DEFAULT_PATH).exists():
        facts_text = scoring.facts_summary(facts.load())
    print("Experience the scorer will use beyond the CV dates:", facts_text.replace("\n", " ") or "none (only CV dates)")
    t = run(conn, client, resumes.load_all(), limit=args.limit, model=args.model, facts_text=facts_text, threshold=args.threshold)
    print(f"\nqueued={t['queued']} skipped={t['skipped']} errors={t['errors']} | tokens in={t['input']} "
          f"cached={t['cache_read']} out={t['output']}")


if __name__ == "__main__":
    main()
