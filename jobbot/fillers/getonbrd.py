"""Get on Board's native apply wizard (getonbrd.com/jobs/<slug>/applications/new).

Recon 2026-11-15, logged-in session, real Interfell posting. Four screens, not the
three the earlier cloud recon saw (that pass never got past the login wall):

    1. experience   - prefilled from the saved GetOnBrd profile; just click Next.
    2. basic        - job_application[resume_id] (custom Chosen <select>, hidden
                       and needs value+change dispatched by JS, not Playwright's
                       select_option), job_application[expected_salary] (number),
                       job_application[reason_to_apply] (textarea, 50-1000 chars).
    3. questions    - 0+ per-posting open questions, each a `.question` block with
                       a <p class="size1 font-bold"> label and a sibling
                       <textarea name="text_area" id="text-area-<slug>">.
    4. preview      - lands on /applications?job_application_preview=true#<id>,
                       NOT a simple form. The real send button is a link/button
                       reading "Enviar postulación ahora". `submit_button()` finds
                       it; nothing in this module ever clicks it.

Unlike every single-page filler (recruitee), this cannot be read in one
read_fields() call because screens 2 and 3 only exist once the previous one is
submitted. apply.py calls `run_through_preview()` here instead of the generic
read_fields/fill loop, then uses the normal send()/confirm() gate on whatever
`submit_button()` returns, same safety rule as everywhere else: the bot fills,
a human presses send.
"""

from jobbot import answers as answers_mod
from jobbot.answers import Field
from jobbot.resumes import RESUMES

NEXT_SELECTOR = "#submit-btn"


def _click_next(page, timeout=20000) -> None:
    page.locator(NEXT_SELECTOR).click(timeout=timeout)
    page.wait_for_load_state("domcontentloaded", timeout=timeout)
    page.wait_for_timeout(500)


def _resume_options(page) -> list[dict]:
    return page.eval_on_selector(
        "#job_application_resume_id",
        "(el) => Array.from(el.options).map(o => ({v: o.value, t: o.text}))",
    )


def _select_resume(page, resume_key: str) -> str | None:
    """Pick the Chosen <select> option whose filename matches this resume. Returns its text, or None if no match."""
    stem = RESUMES.get(resume_key, "").lower()
    opts = _resume_options(page)
    match = next((o for o in opts if o["v"] and stem and stem in o["t"].lower()), None)
    if not match:
        return None
    page.eval_on_selector(
        "#job_application_resume_id",
        "(el, v) => { el.value = v; el.dispatchEvent(new Event('change', {bubbles:true})); "
        "el.dispatchEvent(new Event('liszt:updated', {bubbles:true})); }",
        match["v"],
    )
    return match["t"]


QUESTIONS_JS = r"""
() => [...document.querySelectorAll('.question')].map(q => {
  const p = q.querySelector('p');
  const label = (p ? p.innerText : '').replace(/\s+/g, ' ').trim();
  const ta = q.querySelector('textarea');
  if (ta) return {key: ta.id, label, kind: 'textarea', required: ta.required, options: [], ids: {}};
  const boxes = [...q.querySelectorAll('input[type=radio], input[type=checkbox]')];
  if (!boxes.length) return null;
  const ids = {};
  boxes.forEach(b => {
    const l = q.querySelector(`label[for="${CSS.escape(b.id)}"]`);
    ids[(l ? l.innerText : b.value).replace(/\s+/g, ' ').trim()] = b.id;
  });
  return {key: boxes[0].name, label, kind: boxes[0].type === 'radio' ? 'select' : 'multi',
          required: boxes.some(b => b.required) || !!q.querySelector('.required'), options: Object.keys(ids), ids};
}).filter(Boolean)
"""


def _question_rows(page) -> list[tuple[str, Field]]:
    """(css selector, Field) for every question on the 'questions' screen, in document order.

    Open questions are a <textarea>; pick-one / pick-many ones (data-type="choice") are radios or
    checkboxes whose text sits in a <label for=...>. Only textareas were read before 2026-11-24, so a
    posting with choice questions (Softserve: English level, contact channel) never got past this screen."""
    rows = page.evaluate(QUESTIONS_JS)
    return [(f"#{r['key']}" if r["kind"] == "textarea" else r["key"],
             Field(r["key"], r["label"], r["kind"], bool(r["required"]), r["options"], {"ids": r["ids"]}))
            for r in rows if r["key"]]


def _fill_question(page, sel: str, f: Field, value) -> None:
    if f.kind == "textarea":
        page.fill(sel, str(value))
        return
    for v in (value if isinstance(value, list) else [value]):
        box = page.locator(f'[id="{f.meta["ids"][v]}"]')
        if not box.is_checked():
            page.locator(f'label[for="{f.meta["ids"][v]}"]').click()


def on_preview(page) -> bool:
    return "job_application_preview=true" in page.url or page.get_by_text("Enviar postulación ahora", exact=False).count() > 0


def run_through_preview(page, job: dict, facts: dict, resume_key: str, resume_file: str | None,
                         resume_text: str, posting: str, client, model, today: str,
                         out=print) -> tuple[str | None, list[tuple[str, str, str, str | None]], list[tuple[str, str]]]:
    """Drive screens 1-3 and stop on the preview (screen 4).

    Returns (problem, logged, asks). `problem` is None on success (page is now on the
    preview) or a one-line reason nothing more happened; `logged` is a list of
    (field_label, value, source, ref) tuples ready for db.log_answer; `asks` is
    (field_label, reason) for every field that still needs a human answer.
    """
    logged: list[tuple[str, str, str, str | None]] = []
    asks: list[tuple[str, str]] = []

    if "job_application_preview=true" in page.url:
        # GetOnBrd redirects straight here, skipping the wizard, when this candidate
        # already has an application on file for this posting.
        if page.get_by_text("Enviar postulación ahora", exact=False).count():
            return None, logged, asks  # reached preview, nothing sent yet - normal success
        return "already_applied: GetOnBrd already shows a sent application for this posting", logged, asks

    if page.get_by_text("Ingresa con tu email", exact=False).count() or "/login" in page.url:
        return ("not logged in to GetOnBrd: run `python -m jobbot.login https://www.getonbrd.com/login`, "
                "log in by hand and close the window"), logged, asks

    if "step=basic" not in page.url and "step=questions" not in page.url:
        try:
            _click_next(page)  # screen 1 (experience) is prefilled; nothing to type
        except Exception as e:
            return f"stuck on the experience screen: {str(e)[:100]}", logged, asks

    if "step=basic" in page.url:
        chosen = _select_resume(page, resume_key)
        if not chosen:
            return f"no resume option on GetOnBrd matches '{RESUMES.get(resume_key, resume_key)}'", logged, asks
        logged.append(("Resume (GetOnBrd profile)", chosen, "rule", "resumes"))

        fields = [Field("job_application_expected_salary", "Expected monthly salary", "number", True),
                  Field("reason-to-apply", f"Why do you want to work at {job.get('company') or 'this company'}?",
                        "textarea", True)]
        plan = answers_mod.plan(fields, facts, job, resume_file=resume_file, resume_text=resume_text,
                                 posting=posting, client=client, model=model, today=today)
        if plan.knockout:
            return f"knockout: {plan.knockout[:90]}", logged, asks
        if plan.asks:
            for f in fields:
                a = plan.answers.get(f.key)
                if a and a.ask:
                    asks.append((f.label, a.ask))
            return f"{len(plan.asks)} question(s) for you on the basic-info screen", logged, asks
        try:
            for f in fields:
                a = plan.answers[f.key]
                page.fill(f"#{f.key}", str(a.value))
                logged.append((f.label, str(a.value), a.source, a.ref))
            _click_next(page)
        except Exception as e:
            return f"stuck on the basic-info screen: {str(e)[:100]}", logged, asks

    if "step=questions" in page.url:
        rows = _question_rows(page)
        if rows:
            qfields = [f for _, f in rows]
            plan = answers_mod.plan(qfields, facts, job, resume_file=resume_file, resume_text=resume_text,
                                     posting=posting, client=client, model=model, today=today)
            if plan.asks:
                for f in qfields:
                    a = plan.answers.get(f.key)
                    if a and a.ask:
                        asks.append((f.label, a.ask))
                return f"{len(plan.asks)} question(s) for you on this posting's own questions", logged, asks
            try:
                for sel, f in rows:
                    a = plan.answers[f.key]
                    if a.value in (None, "", []):
                        continue
                    _fill_question(page, sel, f, a.value)
                    logged.append((f.label, str(a.value), a.source, a.ref))
            except Exception as e:
                return f"stuck filling a posting question: {str(e)[:100]}", logged, asks
        try:
            _click_next(page)
        except Exception as e:
            return f"stuck leaving the questions screen: {str(e)[:100]}", logged, asks

    page.wait_for_timeout(1000)
    if not on_preview(page):   # a rejected screen reloads itself; it used to be reported as DRAFTED anyway
        return f"did not reach the preview (still on {page.url.split('?')[-1][:40]}); check the window", logged, asks
    return None, logged, asks


def submit_button(page):
    """The real, final send button on the preview screen. apply.py decides whether to click it, never this module."""
    return page.get_by_text("Enviar postulación ahora", exact=False).first
