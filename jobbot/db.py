"""SQLite schema and helpers. The audit trail lives here.

Every submitted application records company, title, board, resume used, fit
score, timestamp and each answer with where it came from. Nothing else is
needed to reconstruct what went out under Brian's name.
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    board TEXT NOT NULL,
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    apply_url TEXT,
    ats TEXT,
    title TEXT NOT NULL,
    company TEXT,
    location_raw TEXT,
    remote_modality TEXT,
    salary_min REAL, salary_max REAL, salary_currency TEXT, salary_period TEXT,
    posted_at TEXT, deadline TEXT,
    description TEXT,
    discovered_at TEXT NOT NULL,
    -- new | skipped | queued | submitted | paused | failed | blocked
    status TEXT NOT NULL DEFAULT 'new',
    skip_reason TEXT,
    note TEXT,
    notified_at TEXT,
    UNIQUE (board, external_id)
);

CREATE TABLE IF NOT EXISTS scores (
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    resume_key TEXT NOT NULL,
    score INTEGER NOT NULL,
    rationale TEXT,
    scored_at TEXT NOT NULL,
    PRIMARY KEY (job_id, resume_key)
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    resume_used TEXT NOT NULL,
    fit_score INTEGER NOT NULL,
    mode TEXT NOT NULL,              -- dry_run | live
    -- filled | drafted | approved | rejected | submitted | paused | failed
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    submitted_at TEXT,
    screenshot_path TEXT,
    error TEXT,
    draft_url TEXT,                  -- where to find/finish this draft: GetOnBrd's saved preview,
                                      -- or the plain ATS form URL for a single-page filler
    telegram_message_id TEXT,        -- the approval message, so a second notify run never resends it
    telegram_chat_id TEXT
);

CREATE TABLE IF NOT EXISTS application_answers (
    id INTEGER PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES applications(id),
    field_label TEXT NOT NULL,
    answer TEXT,
    -- facts | facts_llm | rule | telegram | left_blank
    source TEXT NOT NULL,
    fact_ref TEXT                    -- path of the facts-file entry that backs it
);

CREATE TABLE IF NOT EXISTS pending_questions (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    application_id INTEGER REFERENCES applications(id),
    kind TEXT NOT NULL,              -- missing_fact | legal | captcha | other
    field_label TEXT,
    prompt TEXT NOT NULL,
    options_json TEXT,
    created_at TEXT NOT NULL,
    telegram_message_id TEXT,
    answered_at TEXT,
    answer TEXT
);

-- Small durable key/value store. Today: the Telegram getUpdates offset, so
-- jobbot.decide never re-processes a tap it already handled.
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT
);

-- An answer Brian typed in reply to a Telegram question, keyed by the exact
-- field label that was asked. jobbot.answers checks this before the LLM.
CREATE TABLE IF NOT EXISTS learned_answers (
    question TEXT PRIMARY KEY,
    answer TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "note" not in cols:  # databases made before `note` existed
        conn.execute("ALTER TABLE jobs ADD COLUMN note TEXT")
        conn.commit()
    if "notified_at" not in cols:  # databases made before Telegram notify existed
        conn.execute("ALTER TABLE jobs ADD COLUMN notified_at TEXT")
        conn.commit()
    app_cols = {r[1] for r in conn.execute("PRAGMA table_info(applications)")}
    for col in ("draft_url", "telegram_message_id", "telegram_chat_id"):
        if col not in app_cols:  # databases made before the draft-and-approve flow existed
            conn.execute(f"ALTER TABLE applications ADD COLUMN {col} TEXT")
            conn.commit()
    return conn


def add_job(conn, **job) -> int | None:
    """Insert a discovered job. Returns the new id, or None if already known."""
    cols = ["board", "external_id", "url", "title"]
    missing = [c for c in cols if not job.get(c)]
    if missing:
        raise ValueError(f"add_job missing {missing}")
    job.setdefault("discovered_at", now())
    keys = list(job)
    cur = conn.execute(
        f"INSERT OR IGNORE INTO jobs ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
        [job[k] for k in keys],
    )
    conn.commit()
    return cur.lastrowid if cur.rowcount else None


def skip_job(conn, job_id: int, reason: str) -> None:
    conn.execute("UPDATE jobs SET status='skipped', skip_reason=? WHERE id=?", (reason, job_id))
    conn.commit()


def record_scores(conn, job_id: int, scores: dict[str, tuple[int, str]]) -> None:
    for resume_key, (score, why) in scores.items():
        conn.execute(
            "INSERT OR REPLACE INTO scores VALUES (?,?,?,?,?)",
            (job_id, resume_key, score, why, now()),
        )
    conn.commit()


def start_application(conn, job_id: int, resume_used: str, fit_score: int, mode: str, status: str = "filled") -> int:
    if mode not in ("dry_run", "live"):
        raise ValueError(mode)
    cur = conn.execute(
        "INSERT INTO applications (job_id, resume_used, fit_score, mode, status, started_at) "
        "VALUES (?,?,?,?,?,?)",
        (job_id, resume_used, fit_score, mode, status, now()),
    )
    conn.commit()
    return cur.lastrowid


def set_draft(conn, application_id: int, draft_url: str) -> None:
    conn.execute("UPDATE applications SET draft_url=? WHERE id=?", (draft_url, application_id))
    conn.commit()


def set_telegram_message(conn, application_id: int, message_id: str, chat_id: str) -> None:
    conn.execute("UPDATE applications SET telegram_message_id=?, telegram_chat_id=? WHERE id=?",
                 (str(message_id), str(chat_id), application_id))
    conn.commit()


def set_decision(conn, application_id: int, decision: str) -> None:
    """decision is 'approved' or 'rejected', from a Telegram button tap."""
    if decision not in ("approved", "rejected"):
        raise ValueError(decision)
    conn.execute("UPDATE applications SET status=? WHERE id=? AND status='drafted'", (decision, application_id))
    conn.commit()


def application_by_telegram_message(conn, message_id: str):
    return conn.execute("SELECT a.*, j.title, j.company, j.ats FROM applications a JOIN jobs j ON j.id = a.job_id "
                        "WHERE a.telegram_message_id=?", (str(message_id),)).fetchone()


def kv_get(conn, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def kv_set(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO kv (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, str(value)))
    conn.commit()


def log_answer(conn, application_id: int, label: str, answer, source: str, fact_ref: str | None = None) -> None:
    if source not in ("facts", "facts_llm", "rule", "telegram", "left_blank"):
        raise ValueError(source)
    conn.execute(
        "INSERT INTO application_answers (application_id, field_label, answer, source, fact_ref) VALUES (?,?,?,?,?)",
        (application_id, label, None if answer is None else str(answer), source, fact_ref),
    )
    conn.commit()


def mark_submitted(conn, application_id: int) -> None:
    conn.execute("UPDATE applications SET status='submitted', submitted_at=? WHERE id=?", (now(), application_id))
    conn.execute(
        "UPDATE jobs SET status='submitted' WHERE id=(SELECT job_id FROM applications WHERE id=?)",
        (application_id,),
    )
    conn.commit()


def ask_user(conn, job_id: int, kind: str, prompt: str, field_label: str | None = None,
             options: list[str] | None = None, application_id: int | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO pending_questions (job_id, application_id, kind, field_label, prompt, options_json, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (job_id, application_id, kind, field_label, prompt, json.dumps(options) if options else None, now()),
    )
    conn.execute("UPDATE jobs SET status='paused' WHERE id=?", (job_id,))
    conn.commit()
    return cur.lastrowid


def set_pending_telegram_message(conn, pending_id: int, message_id: str) -> None:
    conn.execute("UPDATE pending_questions SET telegram_message_id=? WHERE id=?", (str(message_id), pending_id))
    conn.commit()


def pending_by_telegram_message(conn, message_id: str):
    return conn.execute("SELECT * FROM pending_questions WHERE telegram_message_id=? AND answered_at IS NULL",
                        (str(message_id),)).fetchone()


def answer_pending(conn, pending_id: int, answer: str) -> None:
    conn.execute("UPDATE pending_questions SET answer=?, answered_at=? WHERE id=?", (answer, now(), pending_id))
    conn.commit()


def save_learned(conn, question: str, answer: str) -> None:
    conn.execute(
        "INSERT INTO learned_answers (question, answer, created_at) VALUES (?,?,?) "
        "ON CONFLICT(question) DO UPDATE SET answer=excluded.answer, created_at=excluded.created_at",
        (question.strip(), answer, now()),
    )
    conn.commit()


def all_learned(conn) -> dict:
    return {r["question"]: r["answer"] for r in conn.execute("SELECT question, answer FROM learned_answers")}


def resume_answered_jobs(conn, field_label: str | None = None) -> list[int]:
    """After a Telegram answer: close every other open question with the same label (the same question asked twice
    is answered once), then put back in the queue each paused posting that has no open question left. Without this
    a posting paused for a question stayed paused forever, even once answered (2026-11-23)."""
    if field_label:
        conn.execute("UPDATE pending_questions SET answered_at=?, answer=(SELECT answer FROM learned_answers WHERE "
                     "question=?) WHERE answered_at IS NULL AND kind='missing_fact' AND trim(field_label)=?",
                     (now(), field_label.strip(), field_label.strip()))
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM jobs WHERE status='paused' AND NOT EXISTS "
        "(SELECT 1 FROM pending_questions q WHERE q.job_id=jobs.id AND q.answered_at IS NULL)")]
    for i in ids:
        conn.execute("UPDATE jobs SET status='queued' WHERE id=?", (i,))
    conn.commit()
    return ids
