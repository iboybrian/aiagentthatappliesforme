"""Find postings on each board's own listings and record them in SQLite.

    python -m jobbot.discover                 # all boards, all three tracks
    python -m jobbot.discover --boards getonbrd --db data/jobbot.db

Each posting is checked in order: already seen, off-track, not open to a
Guatemala-based contractor, below the pay floor. Anything dropped is stored as
skipped with the reason, so it is never re-evaluated and never costs a model call.
"""

import argparse
import collections
from pathlib import Path

from jobbot import db
from jobbot.sources import getonbrd, himalayas
from jobbot.tracks import all_queries, match_tracks

SOURCES = {"getonbrd": getonbrd, "himalayas": himalayas}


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--boards", nargs="+", default=list(SOURCES), choices=list(SOURCES))
    ap.add_argument("--pages", type=int, default=2)
    args = ap.parse_args()
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(args.db)
    run(conn, args.boards, all_queries(), pages=args.pages)
    rows = conn.execute("SELECT board, title, company, url FROM jobs WHERE status='new' ORDER BY id DESC LIMIT 15").fetchall()
    print(f"\nNew candidates (latest {len(rows)}):")
    for r in rows:
        print(f"  [{r['board']}] {r['title']} - {r['company']}\n      {r['url']}")


if __name__ == "__main__":
    main()
