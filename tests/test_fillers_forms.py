"""Greenhouse, Lever and Ashby fillers against local pages shaped like the markup in recon/FINDINGS.md.

These pages are reconstructions, not captured copies of the live sites. They prove the reading and typing
logic; whether the real markup still matches is what the first dry run (python -m jobbot.apply) shows.
"""
import glob
import http.server
import threading

import pytest

from jobbot import answers as A
from jobbot.fillers import FILLERS, ashby, greenhouse, lever
from tests.test_answers import FACTS, JOB

sync_api = pytest.importorskip("playwright.sync_api")

GREENHOUSE = """<html><body><div hidden><div role="option">Afghanistan +93</div></div><form>
<div><label for="first_name">First Name<span>*</span></label><input id="first_name" name="first_name" required></div>
<div><label for="last_name">Last Name<span>*</span></label><input id="last_name" name="last_name" required></div>
<div><label for="email">Email<span>*</span></label><input id="email" type="email" required></div>
<div><label for="country">Country<span>*</span></label><input id="country" role="combobox" required><input required></div>
<div><label for="candidate-location">Location (City)<span>*</span></label><input id="candidate-location" role="combobox" required></div>
<div><label id="rl">Resume/CV<span>*</span></label><button type="button">Dropbox</button><button type="button">Google Drive</button>
  <button type="button">Enter manually</button><input type="file" id="resume" aria-labelledby="rl" required></div>
<div><label for="question_1">LinkedIn Profile<span>*</span></label><input id="question_1" required></div>
<div><label for="question_2">Will you now or in the future require sponsorship?<span>*</span></label>
  <select id="question_2" required><option value="">Select...</option><option>Yes</option><option>No</option></select></div>
<fieldset><legend>Which platforms are you proficient in?*</legend>
  <label><input type="checkbox" name="plat" value="n8n"> n8n</label>
  <label><input type="checkbox" name="plat" value="Zapier"> Zapier</label>
  <label><input type="checkbox" name="plat" value="Make"> Make</label></fieldset>
<div><label for="gender">Gender</label><input id="gender" role="combobox"></div>
<textarea name="g-recaptcha-response"></textarea>
<div id="lb" role="listbox" hidden></div>
<button type="button">Autofill with MyGreenhouse</button><button type="submit">Submit application</button>
</form><script>
const OPTS = {country: ["Guatemala", "Germany"], gender: ["Male", "Female", "Decline to self-identify"]};
const lb = document.getElementById('lb');
function show(i, list) { lb.innerHTML = ''; list.forEach(o => { const d = document.createElement('div'); d.setAttribute('role', 'option');
  d.textContent = o; d.onclick = () => { i.value = o; lb.innerHTML = ''; lb.hidden = true; }; lb.appendChild(d); }); lb.hidden = !list.length; }
document.querySelectorAll('input[role=combobox]').forEach(i => {
  i.addEventListener('click', () => show(i, OPTS[i.id] || []));
  i.addEventListener('keydown', e => { if (e.key === 'Escape') show(i, []); });
  if (i.id === 'candidate-location') i.addEventListener('input', () => show(i, [i.value + ', Guatemala']));
});
</script></body></html>"""

LEVER = """<html><body><form id="application-form"><ul>
<li class="application-question"><label><div class="application-label">Resume/CV<span class="required">✱</span></div>
  <div class="application-field"><input type="file" name="resume" required></div></label></li>
<li class="application-question"><label><div class="application-label">Full name<span class="required">✱</span></div>
  <div class="application-field"><input name="name" required></div></label></li>
<li class="application-question"><label><div class="application-label">Email<span class="required">✱</span></div>
  <div class="application-field"><input type="email" name="email" required></div></label></li>
<li class="application-question"><label><div class="application-label">Phone</div><div class="application-field"><input name="phone"></div></label></li>
<li class="application-question"><label><div class="application-label">LinkedIn URL</div>
  <div class="application-field"><input name="urls[LinkedIn]"></div></label></li>
<li class="application-question custom-question"><label><div class="application-label">Are you able to work on a B2B contract?<span class="required">✱</span></div>
  <div class="application-field"><ul data-qa="multiple-choice">
   <li><label><input type="radio" name="cards[a][field0]" value="Yes" required><span class="application-answer-alternative">Yes</span></label></li>
   <li><label><input type="radio" name="cards[a][field0]" value="No" required><span class="application-answer-alternative">No</span></label></li></ul></div></label></li>
<li class="application-question custom-question"><label><div class="application-label">Expected compensation<span class="required">✱</span></div>
  <div class="application-field"><select name="cards[b][field0]" required><option value="">Select…</option><option>Under 3k</option><option>3k to 5k</option></select></div></label></li>
<li class="application-question"><label><div class="application-label">Gender</div>
  <div class="application-field"><select name="eeo[gender]"><option value="">Select...</option><option>Male</option><option>Decline to self-identify</option></select></div></label></li>
<li class="application-question"><label><div class="application-label">Anything else?</div><div class="application-field"><textarea name="comments"></textarea></div></label></li>
</ul><textarea name="h-captcha-response"></textarea>
<button id="btn-submit" type="submit">Submit application</button></form>
<script>document.querySelector('input[name=resume]').addEventListener('change', () => setTimeout(() =>
  { document.querySelector('input[name=name]').value = 'PARSED'; }, 300));</script></body></html>"""

ASHBY = """<html><body><div class="ashby-application-form-container"><form>
<div class="_fieldEntry ashby-application-form-field-entry"><label class="ashby-application-form-question-title" for="_systemfield_name">Name<span>*</span></label>
  <input id="_systemfield_name" name="_systemfield_name" required></div>
<div class="_fieldEntry ashby-application-form-field-entry"><label class="ashby-application-form-question-title" for="_systemfield_email">Email<span>*</span></label>
  <input id="_systemfield_email" name="_systemfield_email" type="email" required></div>
<div class="_fieldEntry ashby-application-form-field-entry"><label class="ashby-application-form-question-title" for="_systemfield_resume">Resume<span>*</span></label>
  <input id="_systemfield_resume" name="_systemfield_resume" type="file" required></div>
<div class="_fieldEntry ashby-application-form-field-entry"><label class="ashby-application-form-question-title" for="f1">Location<span>*</span></label>
  <input id="f1" required></div>
<div class="_fieldEntry ashby-application-form-field-entry"><label class="ashby-application-form-question-title" for="f2">What agents have you built?<span>*</span></label>
  <textarea id="f2" required></textarea></div>
<div class="_fieldEntry ashby-application-form-field-entry"><label class="ashby-application-form-question-title">Are you able to work remotely?<span>*</span></label>
  <div class="_yesno_1"><button type="button" onclick="this.dataset.picked=1">Yes</button><button type="button" onclick="this.dataset.picked=1">No</button></div></div>
<button class="ashby-application-form-submit-button" type="submit"><span>Submit Application</span></button>
</form></div></body></html>"""


def _exe():
    found = glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome")
    return found[0] if found else None


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=_exe(), args=["--no-sandbox"]) if _exe() else p.chromium.launch(channel="chrome")
        except Exception:
            pytest.skip("no Chrome available")
        yield b
        b.close()


def load(browser, html):
    pg = browser.new_page()
    pg.set_content(html)
    return pg


@pytest.fixture
def pdf(tmp_path):
    f = tmp_path / "cv.pdf"
    f.write_bytes(b"%PDF-1.4\n%%EOF")
    return str(f)


def planned(filler, page, pdf):
    fields = filler.read_fields(page)
    return fields, A.plan(fields, FACTS, JOB, resume_file=pdf)


def test_all_three_are_registered_and_have_the_filler_interface():
    for name, mod in (("greenhouse", greenhouse), ("lever", lever), ("ashby", ashby)):
        assert FILLERS[name] is mod
        assert callable(mod.read_fields) and callable(mod.fill) and callable(mod.submit_button)


def test_greenhouse_reads_widgets_and_never_reads_the_cloud_pickers(browser, pdf):
    page = load(browser, GREENHOUSE)
    f = {x.key: x for x in greenhouse.read_fields(page)}
    assert "g-recaptcha-response" not in f
    assert f["first_name"].label == "First Name" and f["first_name"].required
    assert f["country"].kind == "select" and f["country"].options == ["Guatemala", "Germany"]
    assert f["candidate-location"].kind == "text"            # lists nothing until you type
    assert f["resume"].kind == "file" and f["resume"].label == "Resume/CV"
    assert f["question_2"].kind == "select" and f["question_2"].options == ["Yes", "No"]
    multi = next(x for x in f.values() if x.kind == "multi")
    assert multi.label == "Which platforms are you proficient in?" and multi.options == ["n8n", "Zapier", "Make"]
    assert f["gender"].kind == "select" and "Decline to self-identify" in f["gender"].options
    assert len(f) == 10                                       # nothing for the Dropbox/Drive/Autofill buttons


def test_greenhouse_fill_types_everything_and_leaves_eeo_alone(browser, pdf):
    page = load(browser, GREENHOUSE)
    fields, plan = planned(greenhouse, page, pdf)
    multi = next(x for x in fields if x.kind == "multi")
    plan.answers["question_2"] = A.Answer("No", "facts_llm")
    plan.answers[multi.key] = A.Answer(["n8n", "Make"], "facts_llm")
    assert greenhouse.fill(page, fields, plan.answers) == []
    v = lambda i: page.input_value(i)
    assert v("#first_name") == "Brian" and v("#last_name") == "Iboy Ramos" and v("#email") == "b@example.com"
    assert v("#country") == "Guatemala"
    assert v("#candidate-location") == "Guatemala City, Guatemala"   # typed, then first suggestion clicked
    assert v("#question_2") == "No" and v("#gender") == ""
    assert page.eval_on_selector_all("input[name=plat]:checked", "els => els.map(e => e.value)") == ["n8n", "Make"]
    assert page.eval_on_selector("#resume", "e => e.files[0].name") == "cv.pdf"
    assert greenhouse.submit_button(page).inner_text() == "Submit application"


def test_lever_reads_question_text_not_option_text_and_ignores_captcha_box(browser, pdf):
    page = load(browser, LEVER)
    f = {x.key: x for x in lever.read_fields(page)}
    assert "h-captcha-response" not in f
    assert f["name"].label == "Full name" and f["name"].required and not f["phone"].required
    assert f["resume"].kind == "file" and f["resume"].label == "Resume/CV"
    b2b = f["cards[a][field0]"]
    assert b2b.kind == "select" and b2b.options == ["Yes", "No"] and b2b.label.startswith("Are you able to work on a B2B")
    assert f["cards[b][field0]"].kind == "select" and f["cards[b][field0]"].options == ["Under 3k", "3k to 5k"]
    assert f["eeo[gender]"].label == "Gender" and f["comments"].kind == "textarea"


def test_lever_types_after_the_resume_autofill_has_run(browser, pdf):
    page = load(browser, LEVER)
    fields, plan = planned(lever, page, pdf)
    plan.answers["cards[a][field0]"] = A.Answer("Yes", "facts_llm")
    plan.answers["cards[b][field0]"] = A.Answer("3k to 5k", "facts_llm")
    assert lever.fill(page, fields, plan.answers) == []
    v = lambda n: page.input_value(f'[name="{n}"]')
    assert v("name") == "Brian Iboy Ramos"                    # the fake autofill wrote PARSED 300ms after the upload
    assert v("email") == "b@example.com" and v("urls[LinkedIn]") == "https://linkedin.com/in/b"
    assert page.eval_on_selector("input[value=Yes]", "e => e.checked") is True
    assert v("cards[b][field0]") == "3k to 5k" and v("eeo[gender]") == ""
    assert lever.submit_button(page).inner_text() == "Submit application"


def test_ashby_reads_entries_and_yes_no_buttons_and_fills_them(browser, pdf):
    page = load(browser, ASHBY)
    fields, plan = planned(ashby, page, pdf)
    f = {x.key: x for x in fields}
    assert f["_systemfield_name"].label == "Name" and f["_systemfield_name"].required
    assert f["_systemfield_resume"].kind == "file" and f["f2"].kind == "textarea"
    yn = f["yn:Are you able to work remotely?"]
    assert yn.kind == "select" and yn.options == ["Yes", "No"]
    plan.answers[yn.key] = A.Answer("Yes", "facts_llm")
    plan.answers["f2"] = A.Answer("An n8n lead router.", "facts_llm")
    assert ashby.fill(page, fields, plan.answers) == []
    assert page.input_value("#_systemfield_name") == "Brian Iboy Ramos" and page.input_value("#f1") == "Guatemala City"
    assert page.input_value("#f2") == "An n8n lead router."
    assert page.eval_on_selector_all("button[data-picked]", "els => els.map(e => e.textContent)") == ["Yes"]
    assert ashby.submit_button(page).inner_text() == "Submit Application"


def test_an_answer_that_is_not_an_option_is_reported_not_guessed(browser, pdf):
    page = load(browser, LEVER)
    fields, plan = planned(lever, page, pdf)
    plan.answers["cards[a][field0]"] = A.Answer("Maybe", "facts_llm")
    assert lever.fill(page, fields, plan.answers) == ["cards[a][field0]"]


def test_lever_and_ashby_follow_the_posting_page_to_the_form(browser):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            body = {"/co/1": "<a href='/co/1/apply'>Apply</a>", "/co/1/apply": LEVER,
                    "/co/2": "<a href='/co/2/application'>Apply</a>", "/co/2/application": ASHBY}.get(self.path.split("?")[0], "")
            self.send_response(200 if body else 404); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
            self.wfile.write(body.encode())
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        page = browser.new_page()
        for mod, path, key in ((lever, "/co/1", "name"), (ashby, "/co/2", "_systemfield_name")):
            page.goto(f"http://127.0.0.1:{srv.server_port}{path}?utm_source=x")
            assert key in {f.key for f in mod.read_fields(page)}
    finally:
        srv.shutdown()
