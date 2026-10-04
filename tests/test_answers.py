import json

import pytest

from jobbot import answers as A
from jobbot.answers import Field
from tests.test_scoring import FakeClient, reply

FACTS = {
    "identity": {"full_name": "Brian Iboy Ramos", "email": "b@example.com", "phone": "+502 5555 5555",
                 "city": "Guatemala City", "country": "Guatemala",
                 "links": {"linkedin": "https://linkedin.com/in/b", "github": "TODO", "portfolio": "TODO"}},
    "work_authorization": {"authorized_to_work_in": ["Guatemala"], "needs_visa_sponsorship_to_relocate": "CONFIRM"},
    "salary": {"currency": "USD", "floor_per_month": 2500, "known_gaps": ["transportation / logistics systems (TMS, WMS)"]},
    "eeo": {"hispanic_or_latino": "Yes"},
    "legal_waivers": {"acme": "yes"},
}
JOB = {"board": "himalayas", "salary_min": None, "salary_max": None, "description": "Own S&OP."}

# The required fields of the Grüns Greenhouse form (job-boards.greenhouse.io/gruns/jobs/5416722008), minus the US questions.
GRUNS = [
    Field("first_name", "First Name*", required=True), Field("last_name", "Last Name*", required=True),
    Field("email", "Email*", required=True), Field("country", "Country*", "select", True, ["Guatemala", "Germany"]),
    Field("phone", "Phone*", required=True), Field("candidate-location", "Location (City)*", "select", True),
    Field("resume", "Attach", "file"), Field("q1", "LinkedIn Profile*", required=True),
    Field("q2", "Where did you hear about this role?*", "textarea", True),
    Field("q3", "What excites you about joining the BizOps team at Grüns specifically?*", "textarea", True),
    Field("q4", "Please share your base salary expectations.*", required=True),
]


def test_identity_links_source_and_salary_come_from_rules_not_the_llm():
    client = FakeClient(reply({"answers": [{"key": "q3", "status": "ok", "answer": "Because of X.", "refs": ["employment[2]"]}]}))
    p = A.plan(GRUNS, FACTS, JOB, resume_file="resumes/dp.pdf", client=client, model="m", today="2026-10-04")
    v = {k: a.value for k, a in p.answers.items()}
    assert v["first_name"] == "Brian" and v["last_name"] == "Iboy Ramos" and v["country"] == "Guatemala"
    assert v["candidate-location"] == "Guatemala City" and v["resume"] == "resumes/dp.pdf"
    assert v["q1"] == "https://linkedin.com/in/b" and v["q2"] == "Himalayas"
    assert v["q4"] == "USD 30,000 per year"
    assert p.answers["q3"].source == "facts_llm" and p.answers["q3"].review
    sent = json.loads(client.calls[0]["messages"][1]["content"].split("=== FIELDS ===\n")[1])
    assert [f["key"] for f in sent] == ["q3"]  # only the open question went to the LLM


def test_llm_never_sees_protected_or_waiver_sections():
    client = FakeClient(reply({"answers": [{"key": "q3", "status": "ok", "answer": "x", "refs": []}]}))
    A.plan([GRUNS[9]], FACTS, JOB, client=client, model="m")
    system = client.calls[0]["messages"][0]["content"]
    assert "hispanic" not in system and "legal_waivers" not in system


@pytest.mark.parametrize("label", ["Are you legally authorized to work in the United States?*",
                                   "Are you authorized to work for any employer in the US?",
                                   "Do you currently reside in the U.S.?", "Are you eligible to work in Canada?"])
def test_work_authorization_elsewhere_skips_the_application(label):
    p = A.plan(GRUNS + [Field("x", label, "select", True, ["Yes", "No"])], FACTS, JOB)
    assert p.knockout and "authorized or based in" in p.knockout


def test_unrelated_questions_mentioning_us_are_not_knockouts():
    p = A.plan([Field("x", "Tell us why you want to work with us", "textarea")], FACTS, JOB)
    assert p.knockout is None
    p = A.plan([Field("x", "Are you authorized to work in Guatemala?", "select", True, ["Yes", "No"])], FACTS, JOB)
    assert p.knockout is None


def test_protected_questions_are_blank_or_asked_except_hispanic():
    fields = [Field("g", "Gender", "select", False, ["Male", "Female", "Decline to self-identify"]),
              Field("v", "Veteran Status", "select", True, ["I am not a protected veteran", "I am a veteran"]),
              Field("h", "Are you Hispanic/Latino?", "select", False, ["Yes", "No", "Decline to self-identify"]),
              Field("r", "Race/Ethnicity", "select", False, ["White", "Hispanic or Latino", "Asian"]),
              Field("d", "Disability status", "select", False, ["Yes", "No"]),
              Field("a", "Which agency referred you?", "text")]
    p = A.plan(fields, FACTS, JOB)
    a = p.answers
    assert a["g"].value is None and a["g"].source == "left_blank"
    assert a["v"].value is None and a["v"].ask  # required: the user decides, never the bot
    assert a["h"].value == "Yes" and a["r"].value == "Hispanic or Latino"
    assert a["d"].value is None
    assert not A.PROTECTED.search("Which agency referred you?") and not A.PROTECTED.search("Average order size")
    no_latino_option = A.plan([Field("r", "Race", "select", True, ["White", "Asian"])], FACTS, JOB).answers["r"]
    assert no_latino_option.value is None and no_latino_option.ask


def test_unconfirmed_facts_are_asked_not_guessed():
    p = A.plan([Field("s", "Will you now or in the future require visa sponsorship?*", "select", True, ["Yes", "No"]),
                Field("gh", "GitHub", "text", True), Field("pf", "Portfolio", "text", False)], FACTS, JOB)
    assert p.answers["s"].ask and p.answers["gh"].ask
    assert p.answers["pf"].source == "left_blank" and not p.answers["pf"].ask


def test_salary_uses_posted_range_low_end_with_gap_and_never_below_floor():
    f = Field("s", "Desired salary (monthly)", "text", True)
    mid = A.salary_answer(f, FACTS, {"salary_min": 48000, "salary_max": 72000, "salary_period": "annual",
                                     "salary_currency": "USD", "description": "Own S&OP"})
    assert mid.value.startswith("USD 5,000 per month")
    low = A.salary_answer(f, FACTS, {"salary_min": 48000, "salary_max": 72000, "salary_period": "annual",
                                     "salary_currency": "USD", "description": "Experience with a WMS is a plus"})
    assert low.value.startswith("USD 4,500 per month")
    floor = A.salary_answer(f, FACTS, {"salary_min": 12000, "salary_max": 18000, "salary_period": "annual",
                                       "salary_currency": "USD", "description": ""})
    assert floor.value.startswith("USD 2,500 per month")


def test_llm_missing_or_invalid_option_goes_to_the_user_when_required():
    fields = [Field("e", "Rate your Excel", "select", True, ["Basic", "Advanced"]),
              Field("w", "Describe a project with no direction", "textarea", True),
              Field("o", "Anything else?", "textarea", False)]
    client = FakeClient(reply({"answers": [
        {"key": "e", "status": "ok", "answer": "Expert", "refs": []},
        {"key": "w", "status": "missing", "question": "Which project had no direction?"},
        {"key": "o", "status": "missing"}]}))
    p = A.plan(fields, FACTS, JOB, client=client, model="m")
    assert p.answers["e"].ask and p.answers["w"].ask == "missing: Which project had no direction?"
    assert p.answers["o"].source == "left_blank" and not p.answers["o"].ask


def test_willingness_questions_are_never_inferred_from_location():
    client = FakeClient(reply({"answers": [{"key": "eu", "status": "missing", "question": "Can you work European hours?"}]}))
    A.plan([Field("eu", "Are you able to work in the European timezone?", "select", True, ["Yes", "No"])],
           FACTS, JOB, client=client, model="m")
    rules = client.calls[0]["messages"][0]["content"]
    assert "Never infer a No" in rules and "time zones" in rules


def test_pronouns_only_from_facts_and_matched_to_the_form_wording():
    opts = ["Prefer Not to Answer", "She/Her/Hers", "He/Him/His", "They/Them/Their"]
    multi = Field("p", "Your Pronouns:", "multi", True, opts)
    assert A.plan([multi], FACTS, JOB).answers["p"].ask  # not in facts: asked, never guessed
    facts = dict(FACTS, eeo={"hispanic_or_latino": "Yes", "pronouns": "He/Him/His"})
    assert A.plan([multi], facts, JOB).answers["p"].value == ["He/Him/His"]
    short = Field("p", "Pronouns", "select", False, ["she/her", "he/him", "they/them"])
    assert A.plan([short], facts, JOB).answers["p"].value == "he/him"
    assert A.plan([Field("p", "Pronouns", "text")], facts, JOB).answers["p"].value == "He/Him/His"
    gender = Field("g", "Gender", "select", True, ["Male", "Female"])
    assert A.plan([gender], facts, JOB).answers["g"].ask  # pronouns never stand in for gender
