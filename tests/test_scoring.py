import json
from types import SimpleNamespace as NS

import pytest

from jobbot import db, resumes, score, scoring

RES = {k: f"resume text for {k}" for k in resumes.RESUMES}


def reply(d, finish="stop", text=None):
    usage = NS(prompt_tokens=100, completion_tokens=50, prompt_cache_hit_tokens=80)
    body = json.dumps(d) if text is None else text
    return NS(choices=[NS(message=NS(content=body), finish_reason=finish)], usage=usage)


def scores(dp, da, ai, blockers=()):
    return {"scores": [{"resume": "demand_planning", "score": dp, "reason": "r"},
                       {"resume": "data_analyst", "score": da, "reason": "r"},
                       {"resume": "ai_automation", "score": ai, "reason": "r"}], "blockers": list(blockers)}


class FakeClient:
    """Shaped like openai.OpenAI: client.chat.completions.create(...)."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    for i in range(3):
        db.add_job(c, board="x", external_id=str(i), url=f"u{i}", title=f"Job {i}", company="Co",
                   description="<p>Build &amp; run dashboards</p>")
    return c


def test_picks_highest_resume_and_queues(conn):
    client = FakeClient(reply(scores(40, 82, 55)), reply(scores(30, 20, 10)), reply(scores(61, 59, 0)))
    t = score.run(conn, client, RES, out=lambda *_: None)
    assert (t["queued"], t["skipped"], t["errors"]) == (2, 1, 0)
    statuses = [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id")]
    assert statuses == ["queued", "skipped", "queued"]
    assert conn.execute("SELECT count(*) FROM scores").fetchone()[0] == 9
    assert "fit 30 (demand_planning) below 60" == conn.execute("SELECT skip_reason FROM jobs WHERE id=2").fetchone()[0]


def test_threshold_is_inclusive_at_60(conn):
    t = score.run(conn, FakeClient(reply(scores(60, 0, 0)), reply(scores(59, 0, 0)), reply(scores(0, 0, 0))), RES, out=lambda *_: None)
    assert t["queued"] == 1


def test_unreadable_reply_is_retried_once(conn):
    client = FakeClient(reply(None, text="not json"), reply(scores(70, 0, 0)), reply(scores(0, 0, 0)), reply(scores(0, 0, 0)))
    t = score.run(conn, client, RES, limit=2, out=lambda *_: None)
    assert t["errors"] == 0 and t["queued"] == 1 and t["skipped"] == 1
    assert len(client.calls) == 3


def test_job_stays_new_when_both_attempts_fail(conn):
    client = FakeClient(reply(None, text=""), reply(None, text="{"), RuntimeError("boom"), reply(scores(70, 0, 0)))
    t = score.run(conn, client, RES, limit=3, out=lambda *_: None)
    assert t["errors"] == 2 and t["queued"] == 1
    assert [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id")] == ["new", "new", "queued"]


def test_cut_off_reply_is_an_error(conn):
    client = FakeClient(reply(scores(70, 0, 0), finish="length"), reply(scores(70, 0, 0), finish="length"))
    assert score.run(conn, client, RES, limit=1, out=lambda *_: None)["errors"] == 1


def test_incomplete_scores_rejected():
    with pytest.raises(scoring.ScoreError):
        scoring.parse(json.dumps({"scores": [{"resume": "data_analyst", "score": 90, "reason": "r"}], "blockers": []}))


def test_scores_are_clamped():
    r = scoring.parse(json.dumps(scores(150, -5, 50)))
    assert r.scores["demand_planning"][0] == 100 and r.scores["data_analyst"][0] == 0


def test_request_is_json_mode_with_resumes_in_system_prompt(conn):
    client = FakeClient(reply(scores(70, 0, 0)))
    score.run(conn, client, RES, limit=1, model="deepseek-chat", out=lambda *_: None)
    kw = client.calls[0]
    assert kw["model"] == "deepseek-chat" and kw["response_format"] == {"type": "json_object"}
    system, user = kw["messages"][0], kw["messages"][1]
    assert system["role"] == "system" and "resume text for ai_automation" in system["content"]
    assert "JSON" in system["content"]  # JSON mode requires the word in the prompt
    assert "Build & run dashboards" in user["content"] and "<p>" not in user["content"]


def test_cached_tokens_are_counted(conn):
    t = score.run(conn, FakeClient(reply(scores(70, 0, 0))), RES, limit=1, out=lambda *_: None)
    assert (t["input"], t["output"], t["cache_read"]) == (100, 50, 80)


def test_resume_clean_removes_images_and_phones():
    raw = "Name\n\n| ![][image1] | x |\n\nAngel (Danone): \\+502 4753-1079 | Diana: +502 5523-1018\n\n[image1]: <data:image/png;base64,AAAA>\n"
    out = resumes.clean(raw + "\nbrian@example.com")
    assert "@" not in out and "base64" not in out and "image1" not in out and "4753" not in out and out.count("[phone]") == 2
