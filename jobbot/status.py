"""Snapshot of where every posting sits in the pipeline.

    python -m jobbot.status

Counts postings by job status and applications by application status, then
lists the ones that need you right now: postings paused on a question you
haven't answered on Telegram, drafted applications waiting on your
Aceptar/Rechazar tap, and already-approved ones decide.py will send next run.
"""

import argparse

from jobbot.db import connect
from jobbot.env import load_env

JOB_STATUSES = ["new", "queued", "paused", "submitted", "skipped", "failed", "blocked"]
APP_STATUSES = ["filled", "drafted", "approved", "rejected", "submitted", "paused", "failed"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    args = ap.parse_args()
    load_env()
    conn = connect(args.db)

    print("JOBS POR ESTADO")
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
    for s in JOB_STATUSES:
        print(f"  {s:12s} {counts.get(s, 0)}")
    for s, n in counts.items():
        if s not in JOB_STATUSES:
            print(f"  {s:12s} {n}")

    print("\nAPLICACIONES POR ESTADO")
    acounts = dict(conn.execute("SELECT status, COUNT(*) FROM applications GROUP BY status").fetchall())
    for s in APP_STATUSES:
        if acounts.get(s):
            print(f"  {s:12s} {acounts[s]}")
    if not acounts:
        print("  (ninguna todavía)")

    paused = conn.execute(
        "SELECT j.id, j.company, j.title, q.field_label, q.prompt FROM jobs j "
        "JOIN pending_questions q ON q.job_id = j.id AND q.answered_at IS NULL "
        "WHERE j.status='paused' ORDER BY j.id"
    ).fetchall()
    if paused:
        print(f"\nEN PAUSA, esperando tu respuesta en Telegram ({len(paused)}):")
        for r in paused:
            print(f"  #{r['id']} {r['company'] or '-'} - {(r['title'] or '')[:60]}")
            print(f"      {(r['field_label'] or '')[:40]}: {(r['prompt'] or '')[:100]}")

    drafted = conn.execute(
        "SELECT a.id AS app_id, j.id AS job_id, j.company, j.title, a.fit_score FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.status='drafted' ORDER BY a.id"
    ).fetchall()
    if drafted:
        print(f"\nESPERANDO TU TAP EN TELEGRAM, Aceptar/Rechazar ({len(drafted)}):")
        for r in drafted:
            print(f"  app #{r['app_id']} job #{r['job_id']} {r['company'] or '-'} - {(r['title'] or '')[:60]} (fit {r['fit_score']})")

    approved = conn.execute(
        "SELECT a.id AS app_id, j.company, j.title FROM applications a JOIN jobs j ON j.id = a.job_id "
        "WHERE a.status='approved' ORDER BY a.id"
    ).fetchall()
    if approved:
        print(f"\nAPROBADAS, el próximo jobbot.decide las envía ({len(approved)}):")
        for r in approved:
            print(f"  app #{r['app_id']} {r['company'] or '-'} - {(r['title'] or '')[:60]}")


if __name__ == "__main__":
    main()
