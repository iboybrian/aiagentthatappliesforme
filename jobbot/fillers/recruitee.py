"""Recruitee application forms (<company>.recruitee.com/o/<slug>/c/new).

Recon 2026-10-04 (GRID, KDCI): plain React form, no iframes. Standard fields are
candidate.name/email/phone/cv/coverLetterFile; every custom question is a group of
inputs named candidate.openQuestionAnswers.<id>.(content|flag|multiContent), with
the question in a <label> or a <fieldset><legend>. Pick-one and pick-many answers
are radio buttons and checkboxes whose visible text sits in their <label>.
"Send" submits; "Write it here instead" (also type=submit) swaps the CV upload for
a text box and must never be pressed. hCaptcha is loaded for the submit step.
"""

from jobbot.answers import Field

READ_JS = r"""
() => {
  const clean = t => (t || '').replace(/ /g, ' ').replace(/\s*\*\s*$/, '').replace(/\s+/g, ' ').trim();
  const labelOf = el => {
    const byFor = el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
    if (byFor) return clean(byFor.innerText);
    const by = el.getAttribute('aria-labelledby');
    if (by) return clean(by.split(/\s+/).map(i => (document.getElementById(i) || {}).innerText || '').join(' '));
    return '';
  };
  const groups = new Map();
  document.querySelectorAll('form input, form textarea, form select').forEach(el => {
    if (!el.name || el.type === 'hidden' || !el.name.startsWith('candidate.')) return;
    if (!groups.has(el.name)) groups.set(el.name, []);
    groups.get(el.name).push(el);
  });
  const out = [];
  for (const [name, els] of groups) {
    const first = els[0];
    const type = (first.type || first.tagName).toLowerCase();
    const fs = first.closest('fieldset');
    const legend = fs && fs.querySelector('legend') ? clean(fs.querySelector('legend').innerText) : '';
    const required = els.some(e => e.required);
    let kind = 'text', label = labelOf(first), options = [], values = {};
    if (type === 'radio' || (type === 'checkbox' && (els.length > 1 || legend))) {
      kind = type === 'radio' ? 'select' : 'multi';
      label = legend || label;
      els.forEach(e => { const t = labelOf(e) || e.value; options.push(t); values[t] = e.id; });
    } else if (type === 'checkbox') {
      kind = 'checkbox'; values = {on: first.id};
    } else if (type === 'file') kind = 'file';
    else if (first.tagName === 'TEXTAREA') kind = 'textarea';
    else if (type === 'number') kind = 'number';
    else if (type === 'date') kind = 'date';
    out.push({key: name, label, kind, required, options, values});
  }
  return out;
}
"""


def read_fields(page) -> list[Field]:
    return [Field(d["key"], d["label"], d["kind"], d["required"], d["options"], {"ids": d["values"]})
            for d in page.evaluate(READ_JS)]


def _click_label(page, input_id: str):
    page.locator(f'label[for="{input_id}"]').click()


def fill(page, fields: list[Field], answers: dict) -> list[str]:
    """Type every answer that has a value. Returns the keys it could not fill."""
    failed = []
    for f in fields:
        a = answers.get(f.key)
        if a is None or a.value in (None, "", [], False):
            continue
        try:
            sel = f'[name="{f.key}"]'
            if f.kind == "file":
                page.locator(sel).set_input_files(a.value)
            elif f.kind == "select":
                _click_label(page, f.meta["ids"][a.value])
            elif f.kind == "multi":
                for v in a.value:
                    _click_label(page, f.meta["ids"][v])
            elif f.kind == "checkbox":
                if not page.locator(sel).is_checked():
                    _click_label(page, f.meta["ids"]["on"])
            else:
                page.locator(sel).fill(str(a.value))
        except Exception:
            failed.append(f.key)
    return failed


def submit_button(page):
    return page.locator('form button[type="submit"]', has_text="Send").first
