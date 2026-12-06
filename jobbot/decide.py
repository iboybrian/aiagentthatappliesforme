"""Read Telegram Aceptar/Rechazar taps and finish approved applications for real.

    python -m jobbot.decide                 # one pass: poll Telegram, then send what was approved

Meant to run on a schedule (Task Scheduler, every hour or so) so a tap made
from Brian's phone gets acted on next time this runs, whether or not his PC
was on when he tapped. Nothing is ever sent without a prior 'drafted'
application and an explicit approve tap recorded in the database first;
this module never decides anything on its own.
"""

import argparse
import json

from playwright.sync_api import sync_playwright

from jobbot import answers as answers_mod
from jobbot import db, notify, resolve
from jobbot.apply import send
from jobbot.browser import start
from jobbot.env import load_env
from jobbot.fillers import FILLERS, MULTISTEP

OFFSET_KEY = "telegram_update_offset"


def poll_decisions(conn, out=print) -> int:
    """Read new Telegram updates once: Aceptar/Rechazar taps, and plain-text replies to a
    pending question. Returns how many were recorded."""
    offset = db.kv_get(conn, OFFSET_KEY)
    updates = notify.get_updates(offset=int(offset) + 1 if offset else None, timeout=0)
    n = 0
    for upd in updates:
        db.kv_set(conn, OFFSET_KEY, upd["update_id"])
        cq = upd.get("callback_query")
        if cq and "data" in cq:
            n += _handle_tap(conn, cq, out)
            continue
        msg = upd.get("message")
        if msg and msg.get("reply_to_message") and "text" in msg:
            n += _handle_reply(conn, msg, out)
    return n


def _handle_tap(conn, cq: dict, out) -> int:
    parts = cq["data"].split(":")
    if len(parts) != 3 or parts[0] != "app":
        return 0
    _, action, app_id = parts
    decision = {"approve": "approved", "reject": "rejected"}.get(action)
    if not decision:
        return 0
    db.set_decision(conn, int(app_id), decision)
    try:   # Telegram refuses to acknowledge a tap older than a few minutes; the decision is already saved
        notify.answer_callback(cq["id"], "Aceptado, lo envío." if decision == "approved" else "Rechazado.")
    except notify.NotifyError:
        pass
    msg = cq.get("message") or {}
    label = "✅ Aceptado — enviando..." if decision == "approved" else "❌ Rechazado, no se envía."
    try:
        notify.edit_message(str(msg["chat"]["id"]), str(msg["message_id"]), msg.get("text", "") + f"\n\n{label}")
    except Exception:
        pass
    out(f"  application #{app_id}: {decision}")
    return 1


def _handle_reply(conn, msg: dict, out) -> int:
    """A plain-text reply to one of jobbot.draft's pending-question messages."""
    reply_id = str(msg["reply_to_message"]["message_id"])
    row = db.pending_by_telegram_message(conn, reply_id)
    if not row:
        return 0
    answer = msg["text"].strip()
    db.answer_pending(conn, row["id"], answer)
    if row["field_label"]:
        db.save_learned(conn, row["field_label"], answer)
    resumed = db.resume_answered_jobs(conn, row["field_label"])
    try:
        notify.send_message("Gracias, la uso de ahora en adelante." +
                            (" Esa vacante vuelve a la cola: el próximo jobbot.draft la prepara." if resumed else ""))
    except Exception:
        pass
    out(f"  learned answer for: {(row['field_label'] or row['prompt'])[:60]}")
    return 1


def _rebuild_answers(plan_json: str) -> dict:
    data = json.loads(plan_json)["plan"]
    return {k: answers_mod.Answer(v["value"], v["source"], v.get("ref")) for k, v in data.items()}


def send_getonbrd(conn, session, app_row, out) -> str:
    from jobbot.fillers import getonbrd
    page = resolve.open_page(session, app_row["draft_url"], wait=4, human_wait=60, out=out)
    if page is None:
        return "PAUSED (human check not solved)"
    if not send(page, getonbrd):
        return "SEND NOT CONFIRMED (preview still on screen; check the window)"
    db.mark_submitted(conn, app_row["id"])
    return "SENT"


def send_single(conn, session, app_row, out) -> str:
    filler = FILLERS[app_row["ats"]]
    page = resolve.open_page(session, app_row["draft_url"], wait=4, human_wait=60, out=out)
    if page is None:
        return "PAUSED (human check not solved)"
    fields = filler.read_fields(page)
    stored = _rebuild_answers(app_row["error"] or "{}")
    for f in fields:   # plans saved before fit_to_field existed can hold free text for a checkbox list or a date
        a = stored.get(f.key)
        if a is not None:
            stored[f.key] = answers_mod.Answer(answers_mod.fit_to_field(f, a.value), a.source, a.ref)
    failed = filler.fill(page, fields, stored)
    if failed:
        labels = {f.key: f.label for f in fields}
        names = "; ".join(f"{labels.get(k) or k}={stored[k].value!r}"[:90] for k in failed if k in stored)
        return f"COULD NOT RETYPE {len(failed)} field(s): {names}; check the window"
    if not send(page, filler):
        return "SEND NOT CONFIRMED (" + _why_not_sent(page, app_row["id"]) + ")"
    db.mark_submitted(conn, app_row["id"])
    return "SENT"


def _why_not_sent(page, app_id) -> str:
    """After a send that never left the form: what's on screen (hCaptcha, a field error), plus a screenshot."""
    bits = []
    try:
        if page.locator('iframe[src*="hcaptcha"][title*="challenge" i], iframe[src*="hcaptcha"][title*="desaf" i]').count():
            bits.append("hCaptcha challenge open: solve it in the window while decide waits")
        errs = page.evaluate("""() => [...document.querySelectorAll('[role=alert], [aria-invalid=true]')]
            .map(e => e.getAttribute('aria-invalid') === 'true' ? 'invalid: ' + (e.name || e.id) : e.innerText.trim())
            .filter(t => t).slice(0, 4)""")
        bits += errs
    except Exception:
        pass
    try:
        from jobbot.apply import SHOTS
        SHOTS.mkdir(parents=True, exist_ok=True)
        shot = SHOTS / f"send_failed_{app_id}.png"
        page.screenshot(path=str(shot), full_page=True, timeout=15000)
        bits.append(f"screenshot {shot}")
    except Exception:
        pass
    return "; ".join(bits)[:300] or "form still on screen"


def send_approved(conn, out=print) -> int:
    rows = conn.execute("SELECT a.*, j.title, j.company, j.ats FROM applications a JOIN jobs j ON j.id = a.job_id "
                        "WHERE a.status='approved'").fetchall()
    if not rows:
        return 0
    with sync_playwright() as p:
        session = start(p)
        try:
            for row in rows:
                try:
                    fn = send_getonbrd if row["ats"] in MULTISTEP else send_single
                    label = fn(conn, session, row, out)
                except Exception as e:
                    label = f"ERROR ({str(e)[:150]})"
                out(f"==> {row['title'][:50]} - {row['company']}: {label}")
                try:
                    notify.send_message(f"{'Enviada' if label == 'SENT' else 'Pendiente'}: {row['title'][:60]} - "
                                        f"{row['company']}\n{label}")
                except Exception:
                    pass
        finally:
            session.close()
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    args = ap.parse_args()
    load_env()
    conn = db.connect(args.db)
    n = poll_decisions(conn)
    print(f"decisions read: {n}")
    sent = send_approved(conn)
    print(f"applications processed: {sent}")


if __name__ == "__main__":
    main()
