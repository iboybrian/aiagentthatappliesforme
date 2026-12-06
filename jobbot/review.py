"""Failures a run couldn't resolve by itself, logged for a human (or Claude, acting for Brian) to triage.

Append-only JSONL at data/needs_review.jsonl: one line per failure, with enough context (job,
stage, error, screenshot) to diagnose without re-running anything. Nothing here is ever read
automatically by the pipeline — pending() is for a person to go through by hand after a run,
look at the screenshot + error, and either:
  - invent a reasonable value for a missing field (then db.save_learned + resume_answered_jobs
    so it is never asked again), or
  - db.skip_job(conn, job_id, reason) when the posting is genuinely dead (geo-restricted,
    requires an account the bot can't make, etc.), or
  - leave it queued when it looks like a transient/technical bug worth fixing in code first.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

LOG = Path("data/needs_review.jsonl")


def log_failure(job: dict, stage: str, error: str, screenshot: str | None = None) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "job_id": job.get("id"),
        "title": job.get("title"),
        "company": job.get("company"),
        "url": job.get("apply_url") or job.get("url"),
        "ats": job.get("ats"),
        "stage": stage,
        "error": str(error)[:500],
        "screenshot": screenshot,
        "resolved": False,
    }
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def pending() -> list[dict]:
    """Every logged failure not yet marked resolved, oldest first."""
    if not LOG.exists():
        return []
    out = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            if not rec.get("resolved"):
                out.append(rec)
    return out


def mark_resolved(job_id: int, note: str = "") -> int:
    """Mark every pending entry for this job resolved (rewrites the file in place). Returns how many."""
    if not LOG.exists():
        return 0
    lines = [l for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip()]
    n = 0
    out = []
    for line in lines:
        rec = json.loads(line)
        if rec.get("job_id") == job_id and not rec.get("resolved"):
            rec["resolved"] = True
            rec["resolution"] = note
            n += 1
        out.append(json.dumps(rec, ensure_ascii=False))
    LOG.write_text("\n".join(out) + "\n", encoding="utf-8")
    return n


def main() -> None:
    items = pending()
    if not items:
        print("Nothing pending review.")
        return
    for r in items:
        print(f"\n[job {r['job_id']}] {r['stage']}  {r['title']} - {r['company']}")
        print(f"   {r['url']}")
        print(f"   error: {r['error']}")
        print(f"   screenshot: {r['screenshot'] or '-'}")


if __name__ == "__main__":
    main()
