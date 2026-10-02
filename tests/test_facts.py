from datetime import date

from jobbot import facts


def test_problems_finds_placeholders_and_unconfirmed():
    f = {
        "identity": {"email": "TODO", "phone": "+502 1"},
        "skills": {"sql": {"since": "2022-01", "confirmed": True}, "python": {"since": "CONFIRM", "confirmed": False}},
        "claimed_years": {"ai": {"years": 3, "confirmed": False}},
        "projects": [{"stack": ["TODO"]}],
    }
    paths = {p for p, _ in facts.problems(f)}
    assert paths == {"identity.email", "skills.python.since", "skills.python", "claimed_years.ai", "projects[0].stack[0]"}


def test_years_computed_from_since():
    f = {"skills": {"sql": {"since": "2022-01", "confirmed": True}}}
    assert facts.years(f, "sql", today=date(2026, 1, 15)) == 4.0


def test_years_none_when_unconfirmed_or_unknown():
    f = {"skills": {"python": {"since": "CONFIRM", "confirmed": False}, "x": {"since": "2020-01", "confirmed": False}}}
    assert facts.years(f, "python") is None
    assert facts.years(f, "x") is None
    assert facts.years(f, "missing") is None


def test_draft_file_parses():
    f = facts.load("facts.draft.yaml")
    assert f["eeo"]["hispanic_or_latino"] == "Yes"
    assert facts.problems(f)  # the draft ships with TODOs on purpose
