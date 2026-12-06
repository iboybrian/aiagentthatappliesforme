"""Find postings on each board's own listings and record them in SQLite.

    python -m jobbot.discover                 # all boards, all three tracks
    python -m jobbot.discover --boards getonbrd --db data/jobbot.db

Each posting is checked in order: already seen, off-track, not open to a
Guatemala-based contractor, below the pay floor. Anything dropped is stored as
skipped with the reason, so it is never re-evaluated and never costs a model call.
"""

import argparse
import collections
import json
from pathlib import Path

from jobbot import db
from jobbot.sources import getonbrd, himalayas, latojobs
from jobbot.tracks import all_queries, match_tracks

SOURCES = {"getonbrd": getonbrd, "himalayas": himalayas, "latojobs": latojobs}


def run(conn, boards, queries, pages=2, out=print):
    summary = {}
    for name in boards:
        src = SOURCES[name]
        stats = collections.Counter()
        reasons = collections.Counter()
        seen = set()
        for q in queries:
            raws = []
            try:
                for raw in src.fetch(q, pages=pages):
                    raws.append(raw)
            except Exception as e:   # keep what earlier pages already returned
                out(f"  [{name}] '{q}' stopped after {len(raws)} postings: {str(e)[:80]}")
            for raw in raws:
                job = src.normalize(raw)
                if job["external_id"] in seen:
                    continue
                seen.add(job["external_id"])
                stats["fetched"] += 1
                tracks = match_tracks(*src.track_text(raw))
                why = None if tracks else "off-track title"
                why = why or src.eligibility(raw)
                job_id = db.add_job(conn, **job)
                if job_id is None:
                    stats["already_known"] += 1
                    continue
                if why:
                    db.skip_job(conn, job_id, why)
                    stats["skipped"] += 1
                    reasons[why.split(":")[0].split(" ~")[0]] += 1
                else:
                    stats["new_candidates"] += 1
        summary[name] = (stats, reasons)
        out(f"[{name}] " + ", ".join(f"{k}={v}" for k, v in stats.items()))
        for r, n in reasons.most_common():
            out(f"    skipped: {r} x{n}")
    return summary


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def raw_from_row(row) -> dict:
    """Rebuild enough of a board's API record from a stored job to run its track and eligibility checks again."""
    if row["board"] == "himalayas":
        try:
            loc = json.loads(row["location_raw"] or "{}")
        except ValueError:
            loc = {}
        return {"title": row["title"], "categories": [], "pubDate": _num(row["posted_at"]), "expiryDate": _num(row["deadline"]),
                "locationRestrictions": loc.get("restrictions") or [], "timezoneRestrictions": loc.get("tz") or [],
                "minSalary": row["salary_min"], "maxSalary": row["salary_max"], "salaryPeriod": row["salary_period"],
                "currency": row["salary_currency"]}
    places = [p.strip() for p in (row["location_raw"] or "").split(",") if p.strip()]
    return {"attributes": {"title": row["title"], "published_at": _num(row["posted_at"]), "remote_modality": row["remote_modality"],
                           "location_tenants": {"data": [{"id": p} for p in places]}, "location_regions": {"data": []},
                           "min_salary": row["salary_min"], "max_salary": row["salary_max"]}}


def recheck_titles(conn, out=print) -> collections.Counter:
    """Postings once skipped as 'off-track title' are checked again with the current tracks (after adding Spanish
    titles and the buying/category track). A match that is still eligible becomes 'new' for scoring; a match that is
    not keeps 'skipped' with the real reason (location, age...). No network calls."""
    stats = collections.Counter()
    rows = conn.execute("SELECT * FROM jobs WHERE status='skipped' AND skip_reason='off-track title'").fetchall()
    for row in rows:
        src = SOURCES.get(row["board"])
        if src is None or not match_tracks(row["title"]):
            stats["still off-track"] += 1
            continue
        why = src.eligibility(raw_from_row(row))
        if why:
            conn.execute("UPDATE jobs SET skip_reason=? WHERE id=?", (why, row["id"]))
            stats[f"on-track now, but {why.split(':')[0].split(' ~')[0]}"] += 1
        else:
            conn.execute("UPDATE jobs SET status='new', skip_reason=NULL WHERE id=?", (row["id"],))
            stats["back to scoring"] += 1
    conn.commit()
    for k, v in stats.most_common():
        out(f"  {k}: {v}")
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--boards", nargs="+", default=list(SOURCES), choices=list(SOURCES))
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--recheck-titles", action="store_true",
                    help="only re-check postings skipped as 'off-track title' against the current tracks, then stop")
    args = ap.parse_args()
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(args.db)
    if args.recheck_titles:
        recheck_titles(conn)
        return
    run(conn, args.boards, all_queries(), pages=args.pages)
    rows = conn.execute("SELECT board, title, company, url FROM jobs WHERE status='new' ORDER BY id DESC LIMIT 15").fetchall()
    print(f"\nNew candidates (latest {len(rows)}):")
    for r in rows:
        print(f"  [{r['board']}] {r['title']} - {r['company']}\n      {r['url']}")


if __name__ == "__main__":
    main()
