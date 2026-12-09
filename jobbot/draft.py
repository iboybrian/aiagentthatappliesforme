"""Pre-fill applications for queued jobs and ask for approval on Telegram, before sending anything.

    python -m jobbot.draft                  # up to --limit queued jobs with no draft yet
    python -m jobbot.draft --job 996

For each queued job with a supported ATS and no application row yet:
- GetOnBrd (multi-screen): opens Chrome, fills every screen through the preview
  (jobbot.fillers.getonbrd.run_through_preview). GetOnBrd saves that draft
  server-side, so the saved preview URL is enough to finish later — nothing
  needs re-filling at send time.
- A single-page filler (recruitee): opens Chrome only to read the real fields
  (the posting's own custom questions aren't known otherwise), then computes
  the answer plan WITHOUT typing anything. The plan is stored and replayed
  verbatim by jobbot.decide at send time, so what Brian approves on Telegram
  is exactly what gets typed.

Either way this never clicks a final send button. The application row goes
to status 'drafted' and a Telegram message with an Aceptar/Rechazar button
goes out; jobbot.decide reads the tap and jobbot.apply's send() logic (for
single-page ATSs) or a direct visit to the saved draft_url (for GetOnBrd)
finishes it for real.
"""

import argparse
import json
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

from jobbot import answers, db, facts, llm, notify, resolve, resumes, review, scoring
from jobbot.apply import best_resume, requeue_newly_supported
from jobbot.browser import start
from jobbot.env import load_env
from jobbot.fillers import FILLERS, MULTISTEP

SHOTS = Path("data/screenshots")


def _fail_shot(page, tag: str) -> str | None:
    """Best-effort screenshot of what the bot saw right before giving up, for later review."""
    if page is None:
        return None
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / f"review_{tag}.png"
    try:
        page.screenshot(path=str(path), full_page=True, timeout=10000)
        return str(path)
    except Exception:
        return None


def _already_drafted(conn, job_id: int) -> bool:
    return conn.execute("SELECT 1 FROM applications WHERE job_id=?", (job_id,)).fetchone() is not None


def _with_learned(conn, facts_data: dict) -> dict:
    """facts_data plus every answer Brian has ever typed back on Telegram, keyed by field label."""
    return dict(facts_data, learned=db.all_learned(conn))


def _ask_pending(conn, job, asks: list[tuple[str, str | None]], out) -> None:
    """One pending_questions row + one Telegram message per still-missing field. Reply to it to teach the bot."""
    for label, reason in asks:
        # never ask twice for the same field on the same posting: the old code created a new row each
        # run, which is how one question became three and left the job paused for days (2542, 2026-12-08)
        if conn.execute("SELECT 1 FROM pending_questions WHERE job_id=? AND trim(field_label)=? "
                       "AND answered_at IS NULL", (job["id"], label.strip())).fetchone():
            continue
        pending_id = db.ask_user(conn, job["id"], "missing_fact", f"{reason} ({label})" if reason else label,
                                field_label=label)
        text = (f"<b>Necesito tu respuesta</b>\n{job['title']} - {job.get('company') or ''}\n\n"
                f"<b>{label}</b>\n{reason or ''}\n\nResponde este mensaje con tu respuesta y la uso de ahora en adelante.")
        result = notify.send_message(text)
        db.set_pending_telegram_message(conn, pending_id, result["message_id"])
        out(f"  asked on Telegram: {label[:60]}")


def _ask_approval(conn, job, app_id: int, key: str, score: int, answer_pairs: list[tuple[str, str]], out) -> None:
    text = notify.approval_text(dict(job), score, key, answer_pairs)
    result = notify.send_message(text, reply_markup=notify.approval_keyboard(app_id))
    db.set_telegram_message(conn, app_id, result["message_id"], result["chat"]["id"])
    out(f"  Telegram approval sent for application #{app_id}")


def draft_getonbrd(conn, session, job, facts_data, resume_texts, client, model, out) -> str:
    from jobbot.fillers import getonbrd
    page = resolve.open_page(session, job["apply_url"], wait=4, human_wait=60, out=out)
    if page is None:
        review.log_failure(dict(job), "draft", "human check not solved")
        return "LEFT FOR MANUAL REVIEW (human check not solved)"
    if "job_application_preview=true" in page.url:
        # GetOnBrd redirected straight to an existing draft (one was already started outside
        # this pipeline, e.g. by hand). Its answers were never captured here, so this cannot
        # honestly go to Telegram as "drafted" — leave it for a manual look instead of guessing.
        return f"ALREADY HAS A DRAFT ON GETONBRD, not tracked here: {page.url}"
    key, score = best_resume(conn, job["id"])
    try:
        pdf = str(resumes.pdf_path(key))
    except FileNotFoundError:
        pdf = None
    problem, logged, asks = getonbrd.run_through_preview(
        page, dict(job), facts_data, key, pdf, resume_texts.get(key, ""),
        scoring.posting_text(job), client, model, date.today().isoformat(), out=out,
    )
    if problem:
        if problem.startswith("knockout:"):
            db.skip_job(conn, job["id"], problem[len("knockout: "):])
            return f"SKIPPED ({problem[10:100]})"
        if asks:
            _ask_pending(conn, dict(job), asks, out)
            return f"ASKED ON TELEGRAM ({len(asks)} question(s)); run jobbot.draft again once answered"
        review.log_failure(dict(job), "draft", problem, _fail_shot(page, f"job{job['id']}_draft"))
        return f"LEFT FOR MANUAL REVIEW ({problem[:100]})"
    app_id = db.start_application(conn, job["id"], key, score, "live", status="drafted")
    for label, value, source, ref in logged:
        db.log_answer(conn, app_id, label, value, source, ref)
    db.set_draft(conn, app_id, page.url)
    SHOTS.mkdir(parents=True, exist_ok=True)
    shot = SHOTS / f"application_{app_id}.png"
    try:
        page.screenshot(path=str(shot), full_page=True, timeout=15000)
        conn.execute("UPDATE applications SET screenshot_path=? WHERE id=?", (str(shot), app_id))
        conn.commit()
    except Exception:
        pass
    _ask_approval(conn, job, app_id, key, score, [(label, value) for label, value, *_ in logged], out)
    return f"DRAFTED #{app_id}, waiting for your Telegram tap"


def draft_single(conn, session, job, facts_data, resume_texts, client, model, out) -> str:
    filler = FILLERS[job["ats"]]
    page = resolve.open_page(session, job["apply_url"], wait=4, human_wait=60, out=out)
    if page is None:
        review.log_failure(dict(job), "draft", "human check not solved")
        return "LEFT FOR MANUAL REVIEW (human check not solved)"
    fields = filler.read_fields(page)
    if not fields:
        review.log_failure(dict(job), "draft", "no form found", _fail_shot(page, f"job{job['id']}_nofields"))
        return "LEFT FOR MANUAL REVIEW (no form found)"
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
    if plan.asks:
        asks = [(f.label, plan.answers[f.key].ask) for f in fields if f.key in plan.asks]
        _ask_pending(conn, dict(job), asks, out)
        return f"ASKED ON TELEGRAM ({len(asks)} question(s)); run jobbot.draft again once answered"
    app_id = db.start_application(conn, job["id"], key, score, "live", status="drafted")
    serializable = {}
    pairs = []
    for f in fields:
        a = plan.answers[f.key]
        value = json.dumps(a.value, ensure_ascii=False) if isinstance(a.value, list) else a.value
        db.log_answer(conn, app_id, f.label, value, a.source, a.ref)
        serializable[f.key] = {"value": a.value, "source": a.source, "ref": a.ref}
        if value:
            pairs.append((f.label, str(value)))
    db.set_draft(conn, app_id, job["apply_url"])
    conn.execute("UPDATE applications SET error=? WHERE id=?",
                 (json.dumps({"plan": serializable}), app_id))  # stash the plan to replay verbatim at send time
    conn.commit()
    _ask_approval(conn, job, app_id, key, score, pairs, out)
    return f"DRAFTED #{app_id}, waiting for your Telegram tap"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--job", type=int, help="draft this posting id only")
    args = ap.parse_args()
    load_env()
    conn = db.connect(args.db)
    if not Path(facts.DEFAULT_PATH).exists():
        raise SystemExit(f"{facts.DEFAULT_PATH} not found.")
    facts_data = _with_learned(conn, facts.load())
    if (n := requeue_newly_supported(conn)):
        print(f"Re-queued {n} posting(s) whose ATS now has a filler.")
    try:
        client = llm.make_client()
    except llm.LLMError as e:
        raise SystemExit(str(e))
    names = tuple(FILLERS) + tuple(MULTISTEP)
    sql = (f"SELECT * FROM jobs WHERE status='queued' AND apply_url IS NOT NULL AND ats IN "
           f"({','.join('?' * len(names))})")
    params = list(names)
    if args.job:
        sql, params = "SELECT * FROM jobs WHERE id=?", [args.job]
    jobs = [j for j in conn.execute(sql + " ORDER BY id LIMIT ?", params + [args.limit * 3]).fetchall()
            if not _already_drafted(conn, j["id"])][: args.limit]
    if not jobs:
        print("Nothing to draft: no queued posting with a supported ATS and no draft yet.")
        return
    texts = resumes.load_all()
    with sync_playwright() as p:
        session = start(p)
        try:
            for job in jobs:
                try:
                    fn = draft_getonbrd if job["ats"] in MULTISTEP else draft_single
                    label = fn(conn, session, job, facts_data, texts, client, llm.model_name(), print)
                except Exception as e:
                    review.log_failure(dict(job), "draft", str(e))
                    label = f"ERROR ({str(e)[:150]})"
                print(f"==> {job['title'][:50]} - {job['company']}: {label}")
        finally:
            session.close()


if __name__ == "__main__":
    main()
