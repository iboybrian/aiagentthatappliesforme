"""Recruitee filler against a local copy of the markup seen on grid.recruitee.com (2026-10-04)."""
import http.server
import threading

import pytest

from jobbot import answers as A
from jobbot.fillers import recruitee
from tests.test_answers import FACTS

FORM = """<html><head><meta charset="utf-8"></head><body><form>
<label for="n">Full name<span>&nbsp;<span>*</span></span></label><input id="n" name="candidate.name" required>
<label for="e">Email address *</label><input id="e" type="email" name="candidate.email" required>
<span id="cvl">CV or resume *</span><input id="cv" type="file" name="candidate.cv" aria-labelledby="cvl" required>
<label for="t">I consent to be contacted via text messages</label><input id="t" type="checkbox" name="candidate.textingConsent">
<input type="hidden" name="candidate.openQuestionAnswers.1.openQuestionId" value="1">
<label for="c">Citizenship *</label><input id="c" name="candidate.openQuestionAnswers.1.content" required>
<fieldset><legend>Your Pronouns: *</legend>
 <input type="checkbox" id="p0" name="candidate.openQuestionAnswers.2.multiContent" value="Prefer Not to Answer" required><label for="p0"><span>Prefer Not to Answer</span></label>
 <input type="checkbox" id="p1" name="candidate.openQuestionAnswers.2.multiContent" value="He/Him/His" required><label for="p1"><span>He/Him/His</span></label></fieldset>
<fieldset><legend>Are you able to work on a B2B contract? *</legend>
 <input type="radio" id="b0" name="candidate.openQuestionAnswers.3.flag" value="true" required><label for="b0"><span>Yes</span></label>
 <input type="radio" id="b1" name="candidate.openQuestionAnswers.3.flag" value="false" required><label for="b1"><span>No</span></label></fieldset>
<fieldset><legend>Which platforms are you proficient in? *</legend>
 <input type="checkbox" id="m0" name="candidate.openQuestionAnswers.4.multiContent" value="n8n" required><label for="m0">n8n</label>
 <input type="checkbox" id="m1" name="candidate.openQuestionAnswers.4.multiContent" value="Zapier" required><label for="m1">Zapier</label>
 <input type="checkbox" id="m2" name="candidate.openQuestionAnswers.4.multiContent" value="Make (Integromat)" required><label for="m2">Make (Integromat)</label></fieldset>
<label for="s">What is your expected monthly salary? *</label><input id="s" type="number" name="candidate.openQuestionAnswers.5.content" required>
<label for="x">At ACME we protect your personal data. I agree.</label><input id="x" type="checkbox" name="candidate.openQuestionAnswers.6.flag" required>
<button type="submit">Write it here instead</button><button type="submit">Send</button>
</form></body></html>"""


@pytest.fixture(scope="module")
def page():
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
            self.wfile.write(FORM.encode())
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    import os
    exe = "/opt/pw-browsers/chromium-1194/chrome-linux/chrome"
    if not os.path.exists(exe):
        pytest.skip("sandbox chromium not available")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe)
        pg = b.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_port}/")
        yield pg
        b.close()
    srv.shutdown()


def test_reads_labels_kinds_and_options(page):
    f = {x.key.split(".")[-2] if "openQuestion" in x.key else x.key: x for x in recruitee.read_fields(page)}
    assert f["candidate.name"].label == "Full name" and f["candidate.name"].required
    assert f["candidate.cv"].kind == "file" and f["candidate.cv"].label == "CV or resume"
    assert f["candidate.textingConsent"].kind == "checkbox" and not f["candidate.textingConsent"].required
    assert f["2"].kind == "multi" and f["2"].label == "Your Pronouns:" and f["2"].options == ["Prefer Not to Answer", "He/Him/His"]
    assert f["3"].kind == "select" and f["3"].options == ["Yes", "No"]
    assert f["5"].kind == "number" and f["6"].kind == "checkbox" and f["6"].required


def test_fills_and_never_touches_protected_or_optional_consent(page, tmp_path):
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    fields = recruitee.read_fields(page)
    facts = dict(FACTS, identity=dict(FACTS["identity"], citizenship="Guatemalan"), legal_waivers={"acme": "yes"})
    plan = A.plan(fields, facts, {"board": "himalayas", "company": "ACME", "description": ""}, resume_file=str(pdf))
    by = {f.key: f for f in fields}
    q = lambda n: next(k for k in by if f".{n}." in k)
    plan.answers[q(3)] = A.Answer("Yes", "facts_llm")
    plan.answers[q(4)] = A.Answer(["n8n", "Make (Integromat)"], "facts_llm")
    assert recruitee.fill(page, fields, plan.answers) == []
    checked = page.eval_on_selector_all("input:checked", "els => els.map(e => e.id)")
    assert sorted(checked) == ["b0", "m0", "m2", "x"]  # no pronoun box, no texting consent
    assert page.input_value("#n") == "Brian Iboy Ramos" and page.input_value("#c") == "Guatemalan"
    assert page.input_value("#s") == "2500"
    assert page.eval_on_selector("#cv", "e => e.files[0].name") == "cv.pdf"
    assert recruitee.submit_button(page).inner_text() == "Send"


def test_kdci_style_location_list_without_your_country_skips():
    regions = ["Ilocos Region (Region I)", "NCR-Manila", "Cavite", "Laguna"]
    p = A.plan([A.Field("loc", "Current Location", "select", True, regions)], FACTS, {})
    assert p.knockout and "only accepts these locations" in p.knockout
    ok = A.plan([A.Field("loc", "Current Location", "select", True, regions + ["Outside the Philippines"])], FACTS, {})
    assert ok.knockout is None
    edu = A.plan([A.Field("e", "What is your highest educational attainment?", "select", True, ["A", "B", "C"])], FACTS, {})
    assert edu.knockout is None


def test_consent_current_salary_and_unknown_waiver():
    fields = [A.Field("x", "We process your data. I agree.", "checkbox", True),
              A.Field("cur", "What was your most recent monthly salary?", "number", True),
              A.Field("exp", "What is your expected monthly salary?", "number", True)]
    p = A.plan(fields, FACTS, {"company": "Unknown Co"})
    assert p.answers["x"].ask and "legal consent" in p.answers["x"].ask
    assert p.answers["cur"].ask and p.answers["exp"].value == "2500"


def test_send_waits_for_form_to_go_away():
    from playwright.sync_api import sync_playwright
    from jobbot.apply import send
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except Exception:
            pytest.skip("Chrome not installed")
        pg = b.new_page()
        pg.set_content('<form onsubmit="event.preventDefault(); setTimeout(() => this.remove(), 300)">'
                       '<button type="submit">Send</button></form>')
        assert send(pg, recruitee, timeout=5)
        pg.set_content('<form onsubmit="event.preventDefault()"><button type="submit">Send</button></form>')
        assert not send(pg, recruitee, timeout=1)
        b.close()
