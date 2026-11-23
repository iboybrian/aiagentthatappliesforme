"""Score new postings against the three resumes and pick the best resume.

    python -m jobbot.score               # score up to 30 new postings
    python -m jobbot.score --limit 5

Postings whose best score is under 60 are marked skipped (no notification).
The rest become 'queued' with all three scores saved.
"""

import argparse
import sys
import time

from pathlib import Path

from jobbot import db, facts, llm, resumes, scoring
from jobbot.env import load_env
from jobbot.sources.common import MAX_AGE_DAYS


def expire_stale(conn, days: int = MAX_AGE_DAYS, now: float | None = None) -> int:
    """Postings waiting in 'new' or 'queued' that passed the age limit since discovery are skipped: by the time they
    would be applied to they are usually filled or closed. Same 30-day rule discover uses, applied again later."""
    now = now or time.time()
    n = 0
    for r in conn.execute("SELECT id, posted_at FROM jobs WHERE status IN ('new', 'queued') AND posted_at != ''").fetchall():
        try:
            posted = float(r["posted_at"])
        except (TypeError, ValueError):
            continue
        if now - posted > days * 86400:
            db.skip_job(conn, r["id"], f"older than {days} days (expired while waiting)")
            n += 1
    return n


def run(conn, client, resume_texts, limit=30, threshold=scoring.THRESHOLD, model=None, out=print, facts_text=""):
    model = model or llm.model_name()
    expired = expire_stale(conn)
    if expired:
        out(f"  {expired} waiting posting(s) passed {MAX_AGE_DAYS} days and were skipped.")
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


def requeue_low_fit(conn) -> int:
    """Postings skipped only because of their fit score become 'new' again, so the next run scores them."""
    n = conn.execute("UPDATE jobs SET status='new', skip_reason=NULL WHERE status='skipped' "
                     "AND skip_reason LIKE 'fit % below %'").rowcount
    conn.commit()
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--model", default=None)
    ap.add_argument("--threshold", type=int, default=scoring.THRESHOLD)
    ap.add_argument("--rescore", action="store_true",
                    help="score again every posting an earlier run skipped for a low fit (after a rubric/threshold change)")
    args = ap.parse_args()
    load_env()
    try:
        client = llm.make_client()
    except llm.LLMError as e:
        sys.exit(str(e))
    conn = db.connect(args.db)
    if args.rescore:
        n = requeue_low_fit(conn)
        print(f"{n} posting(s) skipped for a low fit go back to be scored again.")
    facts_text = ""
    if Path(facts.DEFAULT_PATH).exists():
        facts_text = scoring.facts_summary(facts.load())
    print("Experience the scorer will use beyond the CV dates:", facts_text.replace("\n", " ") or "none (only CV dates)")
    t = run(conn, client, resumes.load_all(), limit=args.limit, model=args.model, facts_text=facts_text, threshold=args.threshold)
    print(f"\nqueued={t['queued']} skipped={t['skipped']} errors={t['errors']} | tokens in={t['input']} "
          f"cached={t['cache_read']} out={t['output']}")


if __name__ == "__main__":
    main()
