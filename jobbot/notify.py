"""Telegram bridge: digest of newly queued postings + alerts for stuck questions.

Stdlib only (urllib), same spirit as env.py: no extra dependency for one API call.

.env settings:
    TELEGRAM_BOT_TOKEN=...   required (from @BotFather)
    TELEGRAM_CHAT_ID=...     required (your numeric chat id)

Commands:
    python -m jobbot.notify --test        # one message, confirms the bot can reach you
    python -m jobbot.notify               # send digest of queued-but-unnotified jobs
                                           # + alerts for open pending_questions (captcha, etc.)

This never reads a reply and never decides anything by itself. jobbot.score
already picks the resume and jobbot.apply already asks before it sends; this
module only tells Brian what happened and what needs a human.
"""

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from jobbot import db
from jobbot.env import load_env

API = "https://api.telegram.org/bot{token}/{method}"
MAX_LEN = 4096


class NotifyError(Exception):
    pass


def _token() -> str:
    t = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not t:
        raise NotifyError("TELEGRAM_BOT_TOKEN not found. Put it in .env (see jobbot/notify.py docstring).")
    return t


def _chat_id() -> str:
    c = os.environ.get("TELEGRAM_CHAT_ID")
    if not c:
        raise NotifyError("TELEGRAM_CHAT_ID not found. Put it in .env (see jobbot/notify.py docstring).")
    return c


def _call(method: str, **params):
    url = API.format(token=_token(), method=method)
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode())
    except urllib.error.URLError as e:
        raise NotifyError(f"Telegram call failed: {e}") from e
    if not body.get("ok"):
        raise NotifyError(f"Telegram error: {body}")
    return body["result"]


def send_message(text: str, chat_id: str | None = None, disable_web_page_preview: bool = True,
                  reply_markup: dict | None = None) -> dict:
    """One Telegram message, HTML-formatted, silently truncated to Telegram's own limit."""
    params = dict(
        chat_id=chat_id or _chat_id(),
        text=text[:MAX_LEN],
        parse_mode="HTML",
        disable_web_page_preview=disable_web_page_preview,
    )
    if reply_markup is not None:
        params["reply_markup"] = json.dumps(reply_markup)
    return _call("sendMessage", **params)


def edit_message(chat_id: str, message_id: str, text: str, reply_markup: dict | None = None) -> dict:
    params = dict(chat_id=chat_id, message_id=message_id, text=text[:MAX_LEN], parse_mode="HTML")
    params["reply_markup"] = json.dumps(reply_markup or {"inline_keyboard": []})
    return _call("editMessageText", **params)


def answer_callback(callback_query_id: str, text: str = "") -> dict:
    return _call("answerCallbackQuery", callback_query_id=callback_query_id, text=text[:200])


def get_updates(offset: int | None = None, timeout: int = 0) -> list[dict]:
    params = {"timeout": timeout, "allowed_updates": json.dumps(["callback_query", "message"])}
    if offset is not None:
        params["offset"] = offset
    return _call("getUpdates", **params)


def _escape(s) -> str:
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def job_line(job, score: int, resume_key: str, reason: str) -> str:
    title, company = _escape(job["title"]), _escape(job["company"] or "unknown")
    return f"<b>{title}</b>\n{company} · fit {score} ({resume_key})\n{_escape(reason)[:180]}\n{job['url']}"


def approval_text(job, score: int, resume_key: str, answers: list[tuple[str, str]]) -> str:
    """The full drafted application, so Brian approves the real text, not just a description."""
    title, company = _escape(job["title"]), _escape(job["company"] or "unknown")
    lines = [f"<b>{title}</b> — {company}", f"fit {score} ({resume_key})", job.get("apply_url") or job["url"], ""]
    for label, value in answers:
        lines.append(f"<b>{_escape(label)}</b>\n{_escape(value)[:500]}")
    lines.append("\nRevisa el texto. Si algo está mal, Rechazar y lo corrijo; nada se envía sin tu Aceptar.")
    return "\n\n".join(lines)


def approval_keyboard(application_id: int) -> dict:
    return {"inline_keyboard": [[
        {"text": "✅ Aceptar y enviar", "callback_data": f"app:approve:{application_id}"},
        {"text": "❌ Rechazar", "callback_data": f"app:reject:{application_id}"},
    ]]}


def digest(conn, limit: int = 10, out=print) -> int:
    """Send one message per queued job not yet notified, using its best score. Returns count sent."""
    rows = conn.execute(
        "SELECT j.*, s.resume_key, s.score, s.rationale FROM jobs j "
        "JOIN scores s ON s.job_id = j.id AND s.score = (SELECT MAX(score) FROM scores WHERE job_id = j.id) "
        "WHERE j.status = 'queued' AND j.notified_at IS NULL ORDER BY j.id LIMIT ?",
        (limit,),
    ).fetchall()
    sent = 0
    for row in rows:
        send_message(job_line(row, row["score"], row["resume_key"], row["rationale"]))
        conn.execute("UPDATE jobs SET notified_at = ? WHERE id = ?", (db.now(), row["id"]))
        conn.commit()
        sent += 1
        out(f"  sent: {row['title'][:50]} - {row['company']}")
    return sent


def question_alerts(conn, limit: int = 10, out=print) -> int:
    """Ping once per still-open pending_questions row that has not been pinged yet."""
    rows = conn.execute(
        "SELECT pq.*, j.title, j.company FROM pending_questions pq JOIN jobs j ON j.id = pq.job_id "
        "WHERE pq.answered_at IS NULL AND pq.telegram_message_id IS NULL ORDER BY pq.id LIMIT ?",
        (limit,),
    ).fetchall()
    sent = 0
    for row in rows:
        text = (f"<b>Necesito tu ayuda</b> ({_escape(row['kind'])})\n"
                f"{_escape(row['title'])} - {_escape(row['company'] or '')}\n{_escape(row['prompt'])}")
        result = send_message(text)
        conn.execute("UPDATE pending_questions SET telegram_message_id = ? WHERE id = ?",
                     (str(result.get("message_id")), row["id"]))
        conn.commit()
        sent += 1
        out(f"  alert: {row['kind']} - {row['title'][:50]}")
    return sent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--test", action="store_true", help="send one test message and exit")
    args = ap.parse_args()
    load_env()
    try:
        if args.test:
            send_message("jobbot: conectado. Si ves esto, el bot ya puede avisarte por aquí.")
            print("Mensaje de prueba enviado.")
            return 0
        conn = db.connect(args.db)
        n1 = digest(conn, args.limit)
        n2 = question_alerts(conn, args.limit)
        print(f"\ndigest enviado: {n1} | alertas pendientes: {n2}")
        return 0
    except NotifyError as e:
        print(str(e))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
