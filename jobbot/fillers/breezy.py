"""Breezy application forms (<company>.breezy.hr/p/<id>/apply).

Recon 2026-11-24 (real posting, ourassistants.breezy.hr, read-only, nothing sent):
AngularJS SPA. The job data (including every custom question) is embedded in a
hidden `#questions` field at page load, and Breezy uses `ng-show` (not `ng-if`)
to flip between its four sections - application, the questionnaire, gdpr,
submission - so every field already exists in the DOM from the first paint,
just hidden behind CSS until its section is current. That means this can stay
a normal single-page FILLERS entry (not MULTISTEP like getonbrd): read_fields()
reads the whole form in one pass, and fill() clicks through the hidden
"Continuar"/"Next" button (`ng-click="nextSection()"`, locale-proof) between
batches on its own, stopping once the real send button (`ng-click="apply()"`)
is visible. Some postings show every section at once instead (flag
`formSections.onlyOneSection`): fill() handles that for free since the next/
apply visibility checks still work unchanged.

Fixed field names, independent of the form's display language: `cResume`
(file), `cName`, `cEmail`, `cPhoneNumber`, `cAddress`, `cSalary` (free text,
paired with a `candidate.salary.period` dropdown that has no `name` attribute
and is left at its default "Yearly" - not worth fighting), `cSummary` and
`cCoverLetter` (optional textareas), `smsConsent` / `gdprAgreement`
(checkboxes). Hidden inputs `work_required` / `education_required` /
`summary_required` / `resume_required` say whether each block is required;
when work or education is required, Breezy likely renders a structured
job-history sub-form this module has never seen filled, so read_fields()
bails with an empty list (handled upstream exactly like "no form found")
rather than guess.

Custom questions are `name="section_<id>_question_<n>"`; the label is the
question's own `<li class="question"><h3>` (strip the trailing `*`). Dropdown
options include a bogus Angular placeholder (`"? undefined:undefined ?"`),
filtered out. Radio and checkbox-group options have no stable `id` to click by
label (recruitee's trick), so each option is addressed by its position among
same-name elements and checked directly with Playwright's `.check()`.

Anti-bot honeypot: a hidden text input (name like `hp_7f2b`, changes per
posting) sits inside a `div.apply-field-extra` pushed off-screen - detected by
that class, never read or filled, regardless of its name.
"""

from jobbot.answers import Field

GUARD_JS = r"""
() => {
  const v = id => { const el = document.getElementById(id); return el ? el.value : null; };
  return {work: v('work_required'), edu: v('education_required')};
}
"""

READ_JS = r"""
() => {
  const clean = t => (t || '').replace(/\u00a0/g, ' ').replace(/\s*\*\s*$/, '').replace(/\s+/g, ' ').trim();
  const STANDARD = {
    cResume: 'Resume', cName: 'Full name', cEmail: 'Email', cPhoneNumber: 'Phone number',
    cAddress: 'Address', cSalary: 'Desired annual salary (USD)', cSummary: 'Experience summary',
    cCoverLetter: 'Cover letter', smsConsent: 'SMS consent to be contacted',
    gdprAgreement: 'Privacy notice consent',
  };
  const groups = new Map();
  document.querySelectorAll('form input, form textarea, form select').forEach(el => {
    if (!el.name || el.type === 'hidden') return;
    if (el.closest('.apply-field-extra')) return;  // honeypot, never touch
    if (!groups.has(el.name)) groups.set(el.name, []);
    groups.get(el.name).push(el);
  });
  const out = [];
  for (const [name, els] of groups) {
    const first = els[0];
    const type = (first.type || first.tagName).toLowerCase();
    const required = els.some(e => e.required);
    const li = first.closest('li.question');
    const h3 = li ? li.querySelector('h3') : null;
    const label = STANDARD[name] || (h3 ? clean(h3.innerText) : name);
    let kind = 'text', widget = 'text', options = [], index = {};
    if (type === 'radio') {
      kind = 'select'; widget = 'radio';
      els.forEach((e, i) => { const t = clean((e.closest('li.option') || {}).innerText || e.value); options.push(t); index[t] = i; });
    } else if (type === 'checkbox' && els.length > 1) {
      kind = 'multi'; widget = 'checkboxgroup';
      els.forEach((e, i) => { const t = clean((e.closest('li.option') || {}).innerText || e.value); options.push(t); index[t] = i; });
    } else if (type === 'checkbox') {
      kind = 'checkbox'; widget = 'checkbox';
    } else if (type === 'file') {
      kind = 'file'; widget = 'file';
    } else if (first.tagName === 'TEXTAREA') {
      kind = 'textarea';
    } else if (type === 'select-one') {
      kind = 'select'; widget = 'dropdown';
      [...first.options].forEach(o => { if (o.value && !o.value.startsWith('?')) options.push(o.text || o.value); });
    } else if (type === 'date') {
      kind = 'date';
    } else if (type === 'number') {
      kind = 'number';
    }
    out.push({key: name, label, kind, required, options, widget, index});
  }
  return out;
}
"""

NEXT_SEL = 'form button[ng-click="nextSection()"]'
# Older postings use ng-click="apply()"; newer ones (2026-12, urrly / there-is-talent) render a plain
# submit button reading "Enviar solicitud" / "Submit application" with no ng-click at all.
APPLY_SEL = ('form button[ng-click="apply()"], '
             'form button:has-text("Enviar solicitud"), form button:has-text("Submit application"), '
             'form button:has-text("Submit Application")')


def read_fields(page) -> list[Field]:
    guard = page.evaluate(GUARD_JS)
    if guard.get("work") == "required" or guard.get("edu") == "required":
        return []  # structured work-history/education sub-form: not supported yet, leave for manual review
    return [Field(d["key"], d["label"], d["kind"], d["required"], d["options"], {"widget": d["widget"], "index": d["index"]})
            for d in page.evaluate(READ_JS)]


def _visible(page, selector: str) -> bool:
    loc = page.locator(selector)
    return loc.count() > 0 and loc.first.is_visible()


def _type(page, f: Field, value) -> None:
    loc = page.locator(f'[name="{f.key}"]')
    widget = f.meta.get("widget")
    if widget == "file":
        loc.first.set_input_files(value)
    elif widget == "dropdown":
        loc.first.select_option(label=str(value))
    elif widget == "radio":
        idx = f.meta["index"].get(value)
        if idx is None:
            raise ValueError(f"option not found: {value}")
        loc.nth(idx).check()
    elif widget == "checkboxgroup":
        for v in value:
            idx = f.meta["index"].get(v)
            if idx is None:
                raise ValueError(f"option not found: {v}")
            loc.nth(idx).check()
    elif widget == "checkbox":
        if value:
            loc.first.check()
    else:
        loc.first.fill(str(value))


def fill(page, fields: list[Field], answers: dict) -> list[str]:
    """Type every answer that has a value, clicking through hidden sections as needed.

    Returns the keys it could not fill (also anything still hidden/unreachable
    when there is no more "Continuar"/apply button to click).
    """
    failed: list[str] = []
    by_key = {f.key: f for f in fields}
    pending = {f.key for f in fields
               if answers.get(f.key) is not None and answers[f.key].value not in (None, "", [], False)}
    for _ in range(8):
        progressed = False
        for key in list(pending):
            f = by_key[key]
            loc = page.locator(f'[name="{key}"]')
            if loc.count() == 0:
                continue
            # file inputs are deliberately display:none (a styled link triggers the OS picker);
            # set_input_files works on a hidden input, so skip the visibility gate just for those.
            if f.meta.get("widget") != "file" and not loc.first.is_visible():
                continue
            try:
                _type(page, f, answers[key].value)
            except Exception:
                failed.append(key)
            pending.discard(key)
            progressed = True
        if _visible(page, APPLY_SEL):
            break
        if _visible(page, NEXT_SEL):
            page.locator(NEXT_SEL).first.click()
            page.wait_for_timeout(500)
            continue
        if not progressed:
            break
    failed.extend(pending)
    return failed


def submit_button(page):
    return page.locator(APPLY_SEL).first
