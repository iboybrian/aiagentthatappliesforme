import json
from types import SimpleNamespace as NS

import pytest

from jobbot import db, resumes, score, scoring

RES = {k: f"resume text for {k}" for k in resumes.RESUMES}


def reply(d, stop="end_turn"):
    usage = NS(input_tokens=100, output_tokens=50, cache_read_input_tokens=80)
    return NS(content=[NS(type="text", text=json.dumps(d))], stop_reason=stop, usage=usage)


def scores(dp, da, ai, blockers=()):
    return {"scores": [{"resume": "demand_planning", "score": dp, "reason": "r"},
                       {"resume": "data_analyst", "score": da, "reason": "r"},
                       {"resume": "ai_automation", "score": ai, "reason": "r"}], "blockers": list(blockers)}


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.messages = NS(create=self._create)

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


def test_bad_reply_leaves_job_new_for_retry(conn):
    bad = NS(content=[NS(type="text", text="not json")], stop_reason="end_turn", usage=NS(input_tokens=1, output_tokens=1))
    t = score.run(conn, FakeClient(bad, RuntimeError("boom"), reply(scores(70, 0, 0))), RES, out=lambda *_: None)
    assert t["errors"] == 2 and t["queued"] == 1
    assert [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id")] == ["new", "new", "queued"]


def test_incomplete_scores_rejected():
    with pytest.raises(scoring.ScoreError):
        scoring.parse(json.dumps({"scores": [{"resume": "data_analyst", "score": 90, "reason": "r"}], "blockers": []}))


def test_scores_are_clamped():
    r = scoring.parse(json.dumps(scores(150, -5, 50)))
    assert r.scores["demand_planning"][0] == 100 and r.scores["data_analyst"][0] == 0


def test_request_shape_caches_resumes_and_strips_html(conn):
    client = FakeClient(reply(scores(70, 0, 0)))
    score.run(conn, client, RES, limit=1, out=lambda *_: None)
    kw = client.calls[0]
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "resume text for ai_automation" in kw["system"][0]["text"]
    assert "Build & run dashboards" in kw["messages"][0]["content"] and "<p>" not in kw["messages"][0]["content"]
    assert kw["output_config"]["format"]["type"] == "json_schema"


def test_resume_clean_removes_images_and_phones():
    raw = "Name\n\n| ![][image1] | x |\n\nAngel (Danone): \\+502 4753-1079 | Diana: +502 5523-1018\n\n[image1]: <data:image/png;base64,AAAA>\n"
    out = resumes.clean(raw)
    assert "base64" not in out and "image1" not in out and "4753" not in out and out.count("[phone]") == 2
