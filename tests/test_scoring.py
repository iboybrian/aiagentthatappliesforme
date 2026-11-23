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
    client = FakeClient(reply(scores(40, 82, 55)), reply(scores(30, 20, 10)), reply(scores(51, 49, 0)))
    t = score.run(conn, client, RES, out=lambda *_: None)
    assert (t["queued"], t["skipped"], t["errors"]) == (2, 1, 0)
    statuses = [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id")]
    assert statuses == ["queued", "skipped", "queued"]
    assert conn.execute("SELECT count(*) FROM scores").fetchone()[0] == 9
    assert "fit 30 (demand_planning) below 50" == conn.execute("SELECT skip_reason FROM jobs WHERE id=2").fetchone()[0]


def test_threshold_is_inclusive_at_50(conn):
    t = score.run(conn, FakeClient(reply(scores(50, 0, 0)), reply(scores(49, 0, 0)), reply(scores(0, 0, 0))), RES, out=lambda *_: None)
    assert t["queued"] == 1


def test_rescore_requeues_only_low_fit_skips(conn):
    db.skip_job(conn, 1, "fit 40 (ai_automation) below 60")
    db.skip_job(conn, 2, "location: United States only")
    assert score.requeue_low_fit(conn) == 1
    assert [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id")] == ["new", "skipped", "new"]


def test_rubric_treats_missing_tools_as_gaps_not_caps():
    prompt = scoring.system_prompt(RES)
    assert "Never cap a score because of a missing tool" in prompt and "dbt" in prompt
    assert "only these, cap that resume at 40" in prompt


def test_postings_that_aged_past_30_days_while_waiting_are_skipped(conn):
    import time
    now = time.time()
    conn.execute("UPDATE jobs SET posted_at=? WHERE id=1", (str(int(now - 40 * 86400)),))
    conn.execute("UPDATE jobs SET posted_at=?, status='queued' WHERE id=2", (str(int(now - 31 * 86400)),))
    conn.execute("UPDATE jobs SET posted_at=? WHERE id=3", (str(int(now - 5 * 86400)),))
    conn.commit()
    assert score.expire_stale(conn, now=now) == 2
    assert [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id")] == ["skipped", "skipped", "new"]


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


def _write_min_pdf(path, text):
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    path.write_bytes(out)


def test_find_accepts_updated_suffix_and_prefers_md(tmp_path):
    (tmp_path / "brian_iboy_demand_planning_updated.pdf").write_bytes(b"x")
    assert resumes.find("demand_planning", "pdf", tmp_path).name == "brian_iboy_demand_planning_updated.pdf"
    (tmp_path / "brian_iboy_demand_planning.md").write_text("Demand planner " * 60, encoding="utf-8")
    text, source = resumes.load_one("demand_planning", tmp_path)
    assert source == "brian_iboy_demand_planning.md" and text.startswith("Demand planner")


def test_pdf_fallback_extracts_text(tmp_path):
    _write_min_pdf(tmp_path / "brian_iboy_cv_data_analyst.pdf", "Power BI and SQL " * 1 + "x" * 600)
    text, source = resumes.load_one("data_analyst", tmp_path)
    assert "Power BI and SQL" in text and "extracted from PDF" in source


def test_missing_resume_has_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="ai_automation"):
        resumes.load_one("ai_automation", tmp_path)


def test_clean_survives_split_emoji_and_collapses_spaces():
    broken = "Award \ud83c\udfc6 and a lone half \ud83d end.   Two   spaces"
    out = resumes.clean(broken)
    out.encode("utf-8")  # must not raise
    assert "\U0001f3c6" in out and "  " not in out


def test_line_quality_prefers_prose_over_fragments():
    fragments = "\n\n".join("word " * 1 for _ in range(30))
    prose = "Led demand planning for Guatemala while supporting the region.\n" * 5
    assert resumes.line_quality(prose) > 25 > resumes.line_quality(fragments)


def test_facts_summary_uses_only_confirmed_years():
    from datetime import date
    f = {"skills": {"sql": {"since": "2022-01", "confirmed": True}, "python": {"since": "CONFIRM", "confirmed": False}},
         "claimed_years": {"ai": {"years": 3, "confirmed": False}, "automation": {"years": 6, "confirmed": True}}}
    text = scoring.facts_summary(f)
    assert "SQL" in text and "automation: 6 years" in text
    assert "Python" not in text and "ai:" not in text
    assert scoring.facts_summary({}) == ""


def test_facts_summary_shows_the_newest_roles_the_resumes_lack():
    f = {"employment": [
        {"company": "Office Depot", "title": "Regional Category Buyer", "start": "2026-10", "end": "present",
         "bullets": ["Negotiates with suppliers", "TODO"]},
        {"company": "Office Depot", "title": "Analytics Specialist", "start": "2026-05", "end": "2026-10", "bullets": []},
        {"company": "Danone", "title": "Demand Planning Coordinator", "start": "2022-01", "end": "2025-01"}]}
    text = scoring.facts_summary(f)
    assert "Regional Category Buyer at Office Depot (2026-10 to present)" in text and "Negotiates with suppliers" in text
    assert "TODO" not in text and "Danone" not in text   # only the newest RECENT_ROLES entries


def test_system_prompt_has_today_and_no_hardcoded_years():
    from datetime import date
    prompt = scoring.system_prompt(RES, "Verified experience:\n- SQL: about 4 years", today=date(2026, 10, 9))
    assert "2026-10-09" in prompt and "about 1 year in AI" not in prompt and "[TODAY]" not in prompt
    assert prompt.rstrip().endswith("- SQL: about 4 years")


def test_facts_summary_lists_any_confirmed_skill_and_skips_unconfirmed():
    f = {"skills": {"sql": {"since": "2022-01", "confirmed": True},
                    "zoho_crm": {"since": "2024-01", "confirmed": True},
                    "wordpress": {"since": "2025-01", "confirmed": False}}}
    text = scoring.facts_summary(f)
    assert "SQL: about" in text and "zoho crm: about" in text
    assert "wordpress" not in text
