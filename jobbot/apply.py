"""Fill application forms for queued postings.

    python -m jobbot.apply                 # dry run: fill one application, screenshot, never submit
    python -m jobbot.apply --limit 3
    python -m jobbot.apply --job 12        # one specific posting
    python -m jobbot.apply --send          # same, then press Send after you type y

It opens the form in your Chrome, works out every answer (jobbot.answers), types
them in, saves a screenshot under data/screenshots/, logs every answer to the
database, and prints them so you can check them. Without --send it never presses
Send. With --send it asks y/N per application, and only offers when nothing is
left for you to answer. The window stays open until you press Enter.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

from jobbot import answers, ats, db, facts, llm, resolve, resumes, scoring
from jobbot.browser import start
from jobbot.env import load_env
from jobbot.fillers import FILLERS, MULTISTEP

SHOTS = Path("data/screenshots")


def requeue_newly_supported(conn) -> int:
    """Postings skipped only because their ATS had no filler yet go back in the queue once it has one."""
    n = 0
    for name in {**FILLERS, **MULTISTEP}:
        n += conn.execute("UPDATE jobs SET status='queued', skip_reason=NULL WHERE status='skipped' AND ats=? "
                          "AND skip_reason LIKE 'unsupported ATS:%'", (name,)).rowcount
    conn.commit()
    return n


def best_resume(conn, job_id: int) -> tuple[str, int]:
    row = conn.execute("SELECT resume_key, score FROM scores WHERE job_id=? ORDER BY score DESC LIMIT 1", (job_id,)).fetchone()
    return (row["resume_key"], row["score"]) if row else ("data_analyst", 0)


def show(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, list):
        return "; ".join(value) or "-"
    return str(value)


def report(fields, plan, failed, out=print):
    for f in fields:
        a = plan.answers.get(f.key)
        mark = "!" if (a and a.ask) or f.key in failed else ("?" if a and a.review else " ")
        out(f" {mark} {f.label[:70]}{' *' if f.required else ''}")
        if a and a.ask:
            out(f"      ASK YOU: {a.ask}")
        elif f.key in failed:
            out(f"      COULD NOT TYPE: {show(a.value)[:200]}")
        else:
            text = show(a.value if a else None)
            out("      " + (text if len(text) <= 300 else text[:300] + "...") + f"   [{a.source if a else '-'}"
                + (f": {a.ref}" if a and a.ref else "") + "]")


def send(page, filler, timeout=180) -> bool:
    """Press Send and wait for the form to go away. A visible hCaptcha is yours to solve in the window."""
    filler.submit_button(page).click()
    try:
        filler.submit_button(page).wait_for(state="detached", timeout=timeout * 1000)
        return True
    except Exception:
        return False


def run_one(conn, session, job, facts_data, resume_texts, client, model, human_wait=150, out=print,
            submit=False, confirm=input) -> str:
    filler = FILLERS[job["ats"]]
    page = resolve.open_page(session, job["apply_url"], wait=4, human_wait=human_wait, out=out)
    if page is None:
        return "PAUSED (human check not solved)"
    fields = filler.read_fields(page)
    if not fields:
        conn.execute("UPDATE jobs SET note='no form found on the apply page' WHERE id=?", (job["id"],))
        conn.commit()
        return "RETRY LATER (no form found)"
    key, score = best_resume(conn, job["id"])
    try:
        pdf = str(resumes.pdf_path(key))
    except FileNotFoundError:
        pdf = None
    plan = answers.plan(fields, facts_data, dict(job), resume_file=pdf, resume_text=resume_texts.get(key, ""),
                        posting=scoring.posting_text(job), client=client, model=model, today=date.today().isoformat())
    if plan.knockout:
        db.skip_job(conn, job["id"], plan.knockout)
        return f"SKIPPED ({plan.knockout[:90]})"
    app_id = db.start_application(conn, job["id"], key, score, "send" if submit else "dry_run")
    failed = filler.fill(page, fields, plan.answers)
    for f in fields:
        a = plan.answers[f.key]
        value = json.dumps(a.value, ensure_ascii=False) if isinstance(a.value, list) else a.value
        db.log_answer(conn, app_id, f.label, value, a.source, a.ref)
    SHOTS.mkdir(parents=True, exist_ok=True)
    shot = SHOTS / f"application_{app_id}.png"
    try:
        page.screenshot(path=str(shot), full_page=True, timeout=15000)
        conn.execute("UPDATE applications SET screenshot_path=? WHERE id=?", (str(shot), app_id))
        conn.commit()
    except Exception:
        shot = None
    out(f"\n{job['title']} - {job['company']}  (resume: {key}, fit {score})\n{job['apply_url']}")
    report(fields, plan, failed, out)
    asks = len(plan.asks) + len(failed)
    out(f"   screenshot: {shot or 'failed'}")
    if asks:
        return f"NOT SENT, {asks} question(s) for you" if submit else f"DRY RUN filled, {asks} question(s) for you"
    if not submit:
        return "DRY RUN filled, nothing missing"
    if confirm("   Send this application? [y/N] ").strip().lower() not in ("y", "yes", "s", "si"):
        return "NOT SENT (you said no)"
    out("   Sending. If a captcha shows up in the window, solve it there.")
    if not send(page, filler):
        return "SEND NOT CONFIRMED (form still on screen after 3 min; check the window)"
    db.mark_submitted(conn, app_id)
    return "SENT"


def run_one_getonbrd(conn, session, job, facts_data, resume_texts, client, model, human_wait=150, out=print,
                      submit=False, confirm=input) -> str:
    """Same contract as run_one(), for GetOnBrd's multi-screen wizard (see jobbot.fillers.getonbrd)."""
    from jobbot.fillers import getonbrd
    page = resolve.open_page(session, job["apply_url"], wait=4, human_wait=human_wait, out=out)
    if page is None:
        return "PAUSED (human check not solved)"
    key, score = best_resume(conn, job["id"])
    try:
        pdf = str(resumes.pdf_path(key))
    except FileNotFoundError:
        pdf = None
    problem, logged = getonbrd.run_through_preview(
        page, dict(job), facts_data, key, pdf, resume_texts.get(key, ""),
        scoring.posting_text(job), client, model, date.today().isoformat(), out=out,
    )[:2]
    if problem:
        if problem.startswith("knockout:"):
            db.skip_job(conn, job["id"], problem[len("knockout: "):])
            return f"SKIPPED ({problem[10:100]})"
        if problem.startswith("already_applied:"):
            db.skip_job(conn, job["id"], problem[len("already_applied: "):])
            return f"ALREADY APPLIED ({problem[17:100]})"
        return f"NOT SENT ({problem[:100]})" if submit else f"DRY RUN stopped ({problem[:100]})"
    app_id = db.start_application(conn, job["id"], key, score, "send" if submit else "dry_run")
    for label, value, source, ref in logged:
        db.log_answer(conn, app_id, label, value, source, ref)
    SHOTS.mkdir(parents=True, exist_ok=True)
    shot = SHOTS / f"application_{app_id}.png"
    try:
        page.screenshot(path=str(shot), full_page=True, timeout=15000)
        conn.execute("UPDATE applications SET screenshot_path=? WHERE id=?", (str(shot), app_id))
        conn.commit()
    except Exception:
        shot = None
    out(f"\n{job['title']} - {job['company']}  (resume: {key}, fit {score})\n{job['apply_url']}")
    for label, value, source, _ref in logged:
        out(f"      {label[:70]}\n      " + (value[:300] if isinstance(value, str) else str(value)) + f"   [{source}]")
    out(f"   screenshot: {shot or 'failed'}")
    out("   Reached the preview screen. The real button is \"Enviar postulación ahora\".")
    if not submit:
        return "DRY RUN filled, reached preview (not sent)"
    if confirm("   Send this application? [y/N] ").strip().lower() not in ("y", "yes", "s", "si"):
        return "NOT SENT (you said no)"
    out("   Sending. If a captcha shows up in the window, solve it there.")
    if not send(page, getonbrd):
        return "SEND NOT CONFIRMED (preview still on screen after 3 min; check the window)"
    db.mark_submitted(conn, app_id)
    return "SENT"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=1)
    ap.add_argument("--job", type=int, help="fill this posting id only")
    ap.add_argument("--human-wait", type=float, default=150)
    ap.add_argument("--send", action="store_true", help="press Send after you confirm each application")
    args = ap.parse_args()
    load_env()
    sys.stdout.reconfigure(errors="replace")
    conn = db.connect(args.db)
    if not Path(facts.DEFAULT_PATH).exists():
        sys.exit(f"{facts.DEFAULT_PATH} not found.")
    facts_data = facts.load()
    try:
        client = llm.make_client()
    except llm.LLMError as e:
        sys.exit(str(e))
    n = requeue_newly_supported(conn)
    if n:
        print(f"{n} posting(s) back in the queue: their ATS now has a filler.")
    names = tuple(FILLERS) + tuple(MULTISTEP)
    sql = (f"SELECT * FROM jobs WHERE status='queued' AND apply_url IS NOT NULL AND ats IN ({','.join('?' * len(names))})")
    params = list(names)
    if args.job:
        sql, params = "SELECT * FROM jobs WHERE id=?", [args.job]
    jobs = conn.execute(sql + " ORDER BY id LIMIT ?", params + [args.limit]).fetchall()
    if not jobs:
        print("Nothing to fill: no queued posting with a supported ATS (" + ", ".join(names) + ").")
        return
    texts = resumes.load_all()
    with sync_playwright() as p:
        session = start(p)
        try:
            for job in jobs:
                if job["ats"] not in FILLERS and job["ats"] not in MULTISTEP:
                    print(f"No filler for {job['ats'] or ats.host(job['apply_url'])}: {job['title']}")
                    continue
                try:
                    runner = run_one_getonbrd if job["ats"] in MULTISTEP else run_one
                    label = runner(conn, session, job, facts_data, texts, client, llm.model_name(), args.human_wait,
                                    submit=args.send)
                except Exception as e:
                    if resolve.is_closed_error(e):
                        print("\nThe browser window was closed, so the run stopped.")
                        return
                    label = f"ERROR ({str(e)[:120]})"
                print(f"==> {label}\n")
            input(("" if args.send else "Nothing was sent. ") + "Look at the browser window, then press Enter here to close it...")
        finally:
            session.close()


if __name__ == "__main__":
    main()
