"""Reader and typist shared by the single-page ATS fillers (greenhouse, lever, ashby).

Each of those modules only says where the form lives and how its questions are
wrapped (a small config dict) and where the Submit button is. This module turns
the live form into Field objects and types the answers back in. Nothing here
decides what to answer; that is jobbot.answers.

Every control gets a data-jb tag while it is read, and the selectors stored in
Field.meta point at those tags, so read_fields() and fill() must run on the same
page load (apply.py and decide.py do). Field.key is the control's id or name,
which is stable across loads, because decide.py replays stored answers by key.

Kinds produced: text, textarea, number, date, select, multi, checkbox, file.
Pick-one questions come from native <select>, radio groups, Yes/No button pairs
and combobox widgets (Greenhouse). A combobox that lists no options until you
type (location autocomplete) is returned as text and its first suggestion is
clicked after typing.
"""

from jobbot.answers import Field

# cfg: scope (CSS of the form), holder (CSS of the element wrapping one question),
#      question (CSS, inside the holder, of the question text), yesno (optional CSS of Yes/No button groups).
READ_JS = r"""
(cfg) => {
  const root = document.querySelector(cfg.scope) || document;
  const clean = t => (t || '').replace(/ /g, ' ').replace(/[\s*✱]+$/, '').replace(/\s+/g, ' ').trim();
  const raw = el => el ? (el.innerText || el.textContent || '') : '';
  const txt = el => clean(raw(el));
  const forLabel = e => e.id ? root.querySelector(`label[for="${CSS.escape(e.id)}"]`) : null;
  const holder = e => e.closest(cfg.holder);
  const aria = e => (e && e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => txt(document.getElementById(i))).join(' ').trim();
  const question = e => { const h = holder(e); return h ? (txt(h.querySelector(cfg.question)) || aria(h)) : ''; };
  const optLabel = e => { const l = forLabel(e) || e.closest('label');
    return l ? txt(l) : clean((e.nextSibling && e.nextSibling.textContent) || e.value); };
  let n = 0;
  const tag = e => { e.setAttribute('data-jb', String(++n)); return `[data-jb="${n}"]`; };
  const star = s => /[*✱]\s*$/.test((s || '').trim());

  const nameless = e => e.tagName === 'INPUT' && e.type === 'text' && !e.id && !e.name && !e.labels.length
    && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.placeholder;   // Greenhouse's bare required shadow input
  const els = [...root.querySelectorAll('input, textarea, select')].filter(e =>
    !['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(e.type) && !/captcha/i.test(e.name + e.id + e.className) && !nameless(e));
  const groups = new Map(), holders = new Map();
  els.forEach((e, i) => {
    let g = e.id || e.name || 'x' + i;
    if (e.type === 'radio' || e.type === 'checkbox') {
      const h = holder(e);
      if (!h && !e.name) g = 'x' + i;
      else g = 'g:' + (e.name || (holders.has(h) ? holders.get(h) : (holders.set(h, holders.size), holders.size - 1)));
    }
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(e);
  });

  const out = [];
  for (const [g, list] of groups) {
    const first = list[0], type = (first.type || first.tagName).toLowerCase();
    const lab = forLabel(first);
    let label = '', kind = 'text', options = [], meta = {};
    let required = list.some(e => e.required || e.getAttribute('aria-required') === 'true');
    if (type === 'radio' || (type === 'checkbox' && list.length > 1)) {
      kind = type === 'radio' ? 'select' : 'multi';
      const fs = first.closest('fieldset');
      label = txt(fs && fs.querySelector('legend')) || question(first) || aria(first.closest('[role=group], [role=radiogroup]'));
      meta.opts = {};
      list.forEach(e => { const t = optLabel(e); options.push(t); meta.opts[t] = tag(e); });
    } else if (type === 'checkbox') {
      kind = 'checkbox'; label = optLabel(first) || question(first); meta.sel = tag(first);
      required = required || star(raw(lab));
    } else {
      label = txt(lab) || aria(first) || question(first) || first.getAttribute('aria-label') || first.placeholder
        || (first.name || first.id).replace(/[_\-]+/g, ' ');
      required = required || star(raw(lab)) || star(raw(holder(first) && holder(first).querySelector(cfg.question)));
      meta.sel = tag(first);
      if (type === 'file') kind = 'file';
      else if (first.tagName === 'TEXTAREA') kind = 'textarea';
      else if (first.tagName === 'SELECT') {
        kind = 'select'; meta.native = true;
        options = [...first.options].filter(o => o.value !== '' && !/^\s*(select|choose|--)/i.test(o.text)).map(o => clean(o.text));
      } else if (first.getAttribute('role') === 'combobox') { kind = 'combo'; meta.combo = true; }
      else if (type === 'number') kind = 'number';
      else if (type === 'date') kind = 'date';
    }
    out.push({key: first.id || first.name || (kind === 'select' || kind === 'multi' ? 'grp:' + label : g),
              label, kind, required, options, meta});
  }
  if (cfg.yesno) root.querySelectorAll(cfg.yesno).forEach(box => {
    const btns = [...box.querySelectorAll('button')];
    if (!btns.length) return;
    const label = question(box), meta = {opts: {}};
    btns.forEach(b => { meta.opts[txt(b)] = tag(b); });
    out.push({key: 'yn:' + label, label, kind: 'select', required: star(raw(holder(box) && holder(box).querySelector(cfg.question))),
              options: Object.keys(meta.opts), meta});
  });
  return out;
}
"""

OPTION = '[role="option"]:visible'   # the page also holds hidden option lists (Greenhouse's phone country picker)
PARSE_WAIT_MS = 2500   # ponytail: fixed wait for resume autofill, poll the DOM if Lever turns out slower

TICK_JS = """e => { if ((e.type === 'radio' || e.type === 'checkbox') && e.checked) return;
                (e.labels && e.labels[0] || e.closest('label') || e).click(); }"""


def _combo(page, sel: str):
    """Open a combobox and return ('select', options), or ('text', []) when it lists nothing until you type."""
    opts = []
    try:
        page.locator(sel).click(timeout=2000)
        page.locator(OPTION).first.wait_for(timeout=1500)
        opts = [" ".join(t.split()) for t in page.locator(OPTION).all_inner_texts()]
    except Exception:
        pass
    finally:
        page.keyboard.press("Escape")
    return ("select", opts) if opts else ("text", [])


def _read(page, cfg: dict) -> list[Field]:
    try:
        page.locator(cfg["scope"]).locator("input, textarea").first.wait_for(timeout=8000)
    except Exception:
        pass
    fields = []
    for d in page.evaluate(READ_JS, cfg):
        if d["kind"] == "combo":
            d["kind"], d["options"] = _combo(page, d["meta"]["sel"])
        fields.append(Field(d["key"], d["label"], d["kind"], d["required"], d["options"], d["meta"]))
    return fields


def read(page, cfg: dict, suffix: str | None = None) -> list[Field]:
    """Read the form. If the page has none and `suffix` is given (Lever "/apply", Ashby "/application"),
    the job posting page was opened instead of the form: go to the form and read that."""
    fields = _read(page, cfg)
    base = page.url.split("?")[0].rstrip("/")
    if not fields and suffix and not base.endswith(suffix):
        page.goto(base + suffix)
        fields = _read(page, cfg)
    return fields


def _tick(page, sel: str):
    page.locator(sel).evaluate(TICK_JS)


def _put(page, f: Field, v):
    sel, opts = f.meta.get("sel"), f.meta.get("opts", {})
    if f.kind == "file":
        page.locator(sel).set_input_files(v)
    elif f.kind == "multi":
        for x in v:
            _tick(page, opts[x])
    elif f.kind == "checkbox":
        _tick(page, sel)
    elif f.kind == "select" and opts:
        _tick(page, opts[v])
    elif f.kind == "select" and f.meta.get("native"):
        page.locator(sel).select_option(label=v)
    elif f.kind == "select":
        page.locator(sel).click()
        page.get_by_role("option", name=v, exact=True).first.click()
    else:
        if f.meta.get("combo"):   # autocomplete: only real keystrokes start the search, and the text counts once a suggestion is picked
            page.locator(sel).press_sequentially(str(v), delay=50)
            page.locator(OPTION).first.click(timeout=8000)
        else:
            page.locator(sel).fill(str(v))


def fill(page, fields: list[Field], answers: dict) -> list[str]:
    """Type every answer that has a value. Returns the keys it could not fill.
    Files go first and we wait a moment: Lever parses an uploaded resume and rewrites name/email/phone,
    so whatever we type must come after that."""
    failed, uploaded = [], False
    for f in sorted(fields, key=lambda f: f.kind != "file"):
        a = answers.get(f.key)
        if a is None or a.value in (None, "", [], False):
            continue
        if uploaded and f.kind != "file":
            page.wait_for_timeout(PARSE_WAIT_MS)
            uploaded = False
        try:
            _put(page, f, a.value)
            uploaded = uploaded or f.kind == "file"
        except Exception:
            failed.append(f.key)
    return failed
