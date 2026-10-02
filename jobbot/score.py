"""Score new postings against the three resumes and pick the best resume.

    python -m jobbot.score               # score up to 30 new postings
    python -m jobbot.score --limit 5

Postings whose best score is under 60 are marked skipped (no notification).
The rest become 'queued' with all three scores saved.
"""

import argparse
import sys

from jobbot import db, resumes, scoring
from jobbot.env import load_env


def run(conn, client, resume_texts, limit=30, threshold=scoring.THRESHOLD, model=scoring.MODEL, out=print):
    jobs = conn.execute("SELECT * FROM jobs WHERE status='new' ORDER BY id LIMIT ?", (limit,)).fetchall()
    tally = {"queued": 0, "skipped": 0, "errors": 0, "cache_read": 0, "input": 0, "output": 0}
    for job in jobs:
        try:
            result, usage = scoring.score_job(client, job, resume_texts, model=model)
        except Exception as e:  # leave the job as 'new' so the next run retries it
            tally["errors"] += 1
            out(f"  ERROR  {job['title'][:50]}: {str(e)[:100]}")
            continue
        db.record_scores(conn, job["id"], result.scores)
        key, best = result.best
        tally["input"] += usage.input_tokens
        tally["output"] += usage.output_tokens
        tally["cache_read"] += getattr(usage, "cache_read_input_tokens", 0) or 0
        if best >= threshold:
            conn.execute("UPDATE jobs SET status='queued' WHERE id=?", (job["id"],))
            conn.commit()
            tally["queued"] += 1
            out(f"  {best:3d} {key:16s} QUEUED  {job['title'][:45]} - {job['company']}")
        else:
            db.skip_job(conn, job["id"], f"fit {best} ({key}) below {threshold}")
            tally["skipped"] += 1
            out(f"  {best:3d} {key:16s} skipped {job['title'][:45]} - {job['company']}")
        if result.blockers:
            out(f"        blockers: {'; '.join(result.blockers)[:110]}")
    return tally


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--model", default=scoring.MODEL)
    args = ap.parse_args()
    load_env()
    import os
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY not found. Put it in a file named .env in the project folder.")
    import anthropic
    conn = db.connect(args.db)
    t = run(conn, anthropic.Anthropic(), resumes.load_all(), limit=args.limit, model=args.model)
    print(f"\nqueued={t['queued']} skipped={t['skipped']} errors={t['errors']} | tokens in={t['input']} "
          f"cached={t['cache_read']} out={t['output']}")


if __name__ == "__main__":
    main()
