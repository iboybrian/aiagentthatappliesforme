import sqlite3
import pytest
from jobbot import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def job(**kw):
    base = dict(board="getonbrd", external_id="abc", url="https://x/y", title="Data Analyst")
    return {**base, **kw}


def test_dedupe_same_board_and_external_id(conn):
    assert db.add_job(conn, **job()) is not None
    assert db.add_job(conn, **job()) is None
    assert db.add_job(conn, **job(board="himalayas")) is not None


def test_add_job_requires_fields(conn):
    with pytest.raises(ValueError):
        db.add_job(conn, board="x", external_id="1", url="u")


def test_audit_trail_round_trip(conn):
    jid = db.add_job(conn, **job(company="Niuro"))
    db.record_scores(conn, jid, {"data_analyst": (82, "bi match"), "ai_automation": (71, "")})
    app = db.start_application(conn, jid, "data_analyst", 82, "dry_run")
    db.log_answer(conn, app, "Expected salary", 2500, "rule", "salary.floor_usd_month")
    db.log_answer(conn, app, "Gender", None, "left_blank")
    db.mark_submitted(conn, app)
    row = conn.execute("SELECT j.company, j.status, a.resume_used, a.fit_score, a.submitted_at "
                       "FROM applications a JOIN jobs j ON j.id=a.job_id").fetchone()
    assert tuple(row)[:4] == ("Niuro", "submitted", "data_analyst", 82) and row["submitted_at"]
    assert conn.execute("SELECT count(*) FROM application_answers").fetchone()[0] == 2


def test_rejects_unknown_answer_source_and_mode(conn):
    jid = db.add_job(conn, **job())
    with pytest.raises(ValueError):
        db.start_application(conn, jid, "r", 70, "yolo")
    app = db.start_application(conn, jid, "r", 70, "live")
    with pytest.raises(ValueError):
        db.log_answer(conn, app, "q", "a", "guess")


def test_ask_user_pauses_job(conn):
    jid = db.add_job(conn, **job())
    db.ask_user(conn, jid, "missing_fact", "Years of Kubernetes?", options=["0", "1-2", "3+"])
    assert conn.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0] == "paused"


def test_an_answered_question_puts_its_posting_back_in_the_queue(conn):
    a = db.add_job(conn, **job(external_id="a"))
    b = db.add_job(conn, **job(external_id="b"))
    q1 = db.ask_user(conn, a, "missing_fact", "missing: start?", field_label="Start date")
    db.ask_user(conn, a, "missing_fact", "missing: start? (asked again)", field_label="Start date ")
    db.ask_user(conn, b, "missing_fact", "missing: salary?", field_label="Salary")
    db.answer_pending(conn, q1, "December 15")
    db.save_learned(conn, "Start date", "December 15")
    assert db.resume_answered_jobs(conn, "Start date") == [a]       # the duplicate question closes with it
    status = lambda i: conn.execute("SELECT status FROM jobs WHERE id=?", (i,)).fetchone()[0]
    assert status(a) == "queued" and status(b) == "paused"          # b still waits for its own answer


def test_connect_creates_missing_folder(tmp_path):
    c = db.connect(tmp_path / "nested" / "data" / "t.db")
    assert (tmp_path / "nested" / "data" / "t.db").exists()
    c.close()
