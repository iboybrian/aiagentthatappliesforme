"""Decide what to put in each field of an application form.

Every answer comes from candidate_facts.yaml, from a fixed rule, or from the
LLM drafting text that may only use the facts file and the chosen resume.
Nothing here touches a browser; the per-ATS fillers read the form into Field
objects, call plan(), and type what comes back.

Order of precedence for each field:
  1. Protected-attribute questions (gender, race, disability, veteran...):
     never answered, except Hispanic/Latino = the value in facts.eeo.
     Optional ones stay blank; required ones are asked to the user.
  2. Work authorization for a country the candidate is not authorized in:
     the whole application is skipped (decision 2026-10-04).
  3. Identity and link fields straight from the facts file.
  4. Salary from the floor and the posted range.
  5. Everything else: one LLM call, grounded in facts + resume + posting.
"""

import json
import re
from dataclasses import dataclass, field

import yaml

from jobbot import llm
from jobbot.facts import PLACEHOLDER

# Labels that ask about protected attributes. "pronoun" sits here because it is about gender identity.
PROTECTED = re.compile(
    r"\b(gender|sex|pronouns?|race|racial|ethnicity|ethnic|hispanic|latin[oax]|veterans?|military status|"
    r"disabled|disability|disabilities|sexual orientation|transgender|lgbtq?\+?|date of birth|birth ?date|age|"
    r"religion|religious|marital status|pregnant|pregnancy|national origin)\b", re.I)
HISPANIC = re.compile(r"hispanic|latin[oax]", re.I)

# "Are you legally authorized to work in the United States?" and friends.
WORK_AUTH = re.compile(r"(authori[sz]ed|eligible|permitted|legally able|right) to work\b", re.I)
RESIDENCE = re.compile(r"\b(reside|residing|live|living|located|based|resident)\s+(in|of)\b", re.I)
# Short forms only count in capitals ("US"), so the pronoun "us" never matches.
PLACES = [
    (re.compile(r"united states|\bamerica\b", re.I), "United States"),
    (re.compile(r"(?<![A-Za-z])(US|U\.S\.?|USA|U\.S\.A\.)(?![A-Za-z])"), "United States"),
    (re.compile(r"\bcanad(a|ian)\b", re.I), "Canada"),
    (re.compile(r"united kingdom|\bbritain\b|(?<![A-Za-z])(UK|U\.K\.)(?![A-Za-z])", re.I), "United Kingdom"),
    (re.compile(r"european union|(?<![A-Za-z])(EU|E\.U\.)(?![A-Za-z])"), "European Union"),
]
# A required pick-one location list that offers nothing matching the candidate (KDCI: 45 Philippine regions).
LOCATION_Q = re.compile(r"\b(current )?(location|region|province|state|city|country|residence)\b|"
                        r"where (are you|do you) (currently )?(based|live|located|reside)", re.I)
LOCATION_ESCAPE = re.compile(r"\b(other|outside|international|abroad|anywhere|worldwide|remote|rest of|none|"
                             r"latin america|latam|americas|central america|north america)\b", re.I)
INCLUDES_ME = re.compile(r"\b(latam|latin america|latinoam[eé]rica|central america|centroam[eé]rica|guatemala)\b", re.I)
SPONSORSHIP = re.compile(r"sponsor", re.I)
CURRENT_SALARY = re.compile(r"\b(current|recent|previous|last|present)\b.{0,30}\b(salary|pay|compensation)", re.I)
SALARY = re.compile(r"salary|compensation|pay expectation|rate expectation|desired (pay|rate)|expected (pay|rate)|"
                    r"hourly rate|monthly rate", re.I)
HEARD = re.compile(r"how did you (hear|find|learn)|where did you (hear|find|see|learn)|referral source|^source\b", re.I)
RESUME_FILE = re.compile(r"resume|r[ée]sum[ée]|\bcv\b|curriculum", re.I)
COVER_FILE = re.compile(r"cover letter", re.I)

# label regex -> how to get the value from the facts file
IDENTITY = [
    (re.compile(r"^\s*(legal )?first name|given name", re.I), "first_name"),
    (re.compile(r"^\s*preferred (first )?name", re.I), "first_name"),
    (re.compile(r"^\s*(legal )?last name|surname|family name", re.I), "last_name"),
    (re.compile(r"^\s*(full |legal )?name\b", re.I), "full_name"),
    (re.compile(r"e-?mail", re.I), "email"),
    (re.compile(r"phone|mobile|whats ?app", re.I), "phone"),
    (re.compile(r"linkedin", re.I), "links.linkedin"),
    (re.compile(r"github", re.I), "links.github"),
    (re.compile(r"portfolio|personal (web)?site|^\s*website", re.I), "links.portfolio"),
    (re.compile(r"^\s*city,? (and |& )?country|^\s*(current )?location\s*\(?city,? country", re.I), "city_country"),
    (re.compile(r"^\s*country\b|country of residence", re.I), "country"),
    (re.compile(r"^\s*(location|city|current location)\b", re.I), "city"),
    (re.compile(r"^\s*(citizenship|nationality)\b", re.I), "citizenship"),
]

BOARD_NAMES = {"himalayas": "Himalayas", "getonbrd": "Get on Board", "weworkremotely": "We Work Remotely",
               "torre": "Torre", "latojobs": "LatoJobs", "builtin": "Built In", "n8n": "n8n Community"}

# The first applications with LLM-written open answers go to the user for approval (decision 2026-10-04).
REVIEW_FIRST_N = 10


@dataclass
class Field:
    key: str                  # stable id inside the form (element id or name)
    label: str
    kind: str = "text"        # text | textarea | number | date | select | multi | checkbox | file
    required: bool = False
    options: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)  # filler-specific details (input names, option values)


@dataclass
class Answer:
    value: str | list[str] | bool | None
    source: str               # facts | facts_llm | rule | telegram | left_blank
    ref: str | None = None    # facts path(s) behind the answer
    ask: str | None = None    # set when the user must answer: the reason
    review: bool = False      # LLM-written open text, shown to the user while trust is being built


@dataclass
class Plan:
    answers: dict[str, Answer]
    knockout: str | None = None   # reason to skip the application altogether

    @property
    def asks(self) -> dict[str, Answer]:
        return {k: a for k, a in self.answers.items() if a.ask}


def known(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip()) and not PLACEHOLDER.match(value)
    return True


def lookup(facts: dict, path: str):
    node = facts
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node if known(node) else None


def identity_value(facts: dict, what: str) -> str | None:
    ident = facts.get("identity") or {}
    full = ident.get("full_name") if known(ident.get("full_name")) else None
    if what == "first_name":
        return ident.get("first_name") if known(ident.get("first_name")) else (full.split()[0] if full else None)
    if what == "last_name":
        if known(ident.get("last_name")):
            return ident["last_name"]
        return (" ".join(full.split()[1:]) or None) if full else None
    if what == "full_name":
        return full
    if what == "city_country":
        city, country = lookup(ident, "city"), lookup(ident, "country")
        return f"{city}, {country}" if city and country else None
    return lookup(ident, what)


def pick(options: list[str], *wanted: str) -> str | None:
    """The option that matches one of `wanted` (exact, then prefix, then whole word), case-insensitive."""
    low = [(o, o.strip().lower()) for o in options]
    for w in wanted:
        w = w.lower()
        for o, l in low:
            if l == w:
                return o
        for o, l in low:
            if l.startswith(w):
                return o
        for o, l in low:
            if re.search(rf"\b{re.escape(w)}\b", l):
                return o
    return None


def place_of(label: str, pattern) -> str | None:
    """The country a work-authorization or residence question names, if it is one we recognize."""
    if not pattern.search(label):
        return None
    for place_re, canon in PLACES:
        if place_re.search(label):
            return canon
    return None


def authorized_places(facts: dict) -> set[str]:
    places = (facts.get("work_authorization") or {}).get("authorized_to_work_in") or []
    out = set()
    for p in places:
        out.add(next((canon for r, canon in PLACES if r.search(str(p))), str(p)))
    return out


PRONOUNS = re.compile(r"\bpronouns?\b", re.I)


def as_kind(f: Field, choice: str) -> str | list[str]:
    return [choice] if f.kind == "multi" else choice


MONTHS = {m: i for i, names in enumerate([
    ("january", "jan", "enero", "ene"), ("february", "feb", "febrero"), ("march", "mar", "marzo"),
    ("april", "apr", "abril", "abr"), ("may", "mayo"), ("june", "jun", "junio"), ("july", "jul", "julio"),
    ("august", "aug", "agosto", "ago"), ("september", "sep", "sept", "septiembre", "setiembre"),
    ("october", "oct", "octubre"), ("november", "nov", "noviembre"), ("december", "dec", "diciembre", "dic"),
], start=1) for m in names}
FIRST_OPTION_OK = re.compile(r"\b(la primera|el primero|first one|the first|cualquiera|any of them|whichever)\b", re.I)


def iso_date(text: str, today=None) -> str | None:
    """'December 15', '15 de diciembre', '15/12/2026', '2026-12-15' -> 'YYYY-MM-DD'. A date with no year is the
    next one on or after today. None when it can't be read. Date inputs reject anything but ISO."""
    from datetime import date
    today = today or date.today()
    s = str(text).strip().lower()
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        pass
    m = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b", s)    # day/month/year (Latin American order)
    if m:
        d, mo, y = map(int, m.groups())
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    words = re.findall(r"[a-záéíóú]+|\d+", s)
    month = next((MONTHS[w] for w in words if w in MONTHS), None)
    nums = [int(w) for w in words if w.isdigit()]
    day = next((n for n in nums if 1 <= n <= 31), None)
    year = next((n for n in nums if n >= 1900), None)
    if not month or not day:
        return None
    try:
        out = date(year or today.year, month, day)
        if not year and out < today:
            out = date(today.year + 1, month, day)
        return out.isoformat()
    except ValueError:
        return None


def fit_to_field(f: Field, value, today=None):
    """Make a stored or typed-by-hand answer something the form accepts: an option copied exactly for
    select/multi, YYYY-MM-DD for a date. Returns None when it can't (the caller asks or leaves it).

    A Telegram reply is free text ('Guatemala. Si no deja elegí la primera...'); typed as-is into a
    checkbox list or a date input it made the send fail with 'COULD NOT RETYPE' (2026-11-24)."""
    if value in (None, "", []) or isinstance(value, bool):
        return value
    if f.kind == "date":
        return iso_date(value, today)
    if not f.options or f.kind not in ("select", "multi"):
        return value
    wanted = value if isinstance(value, list) else [value]
    chosen = []
    for w in wanted:
        w = str(w)
        hit = w if w in f.options else pick(f.options, w.strip())
        if hit is None:   # free text: try each sentence/clause, then each longer word
            parts = [p.strip() for p in re.split(r"[.,;:\n]| - ", w) if p.strip()]
            words = [x for x in re.findall(r"[^\W\d_]{4,}", w)]
            hit = next((h for p in parts + words if (h := pick(f.options, p))), None)
        if hit is None and FIRST_OPTION_OK.search(w):
            hit = f.options[0]
        if hit and hit not in chosen:
            chosen.append(hit)
    if not chosen:
        return None
    return chosen if f.kind == "multi" else chosen[0]


def protected_answer(f: Field, facts: dict) -> Answer:
    """Only entries the candidate put in facts.eeo themselves are used: hispanic_or_latino
    (consent 2026-10-01) and pronouns (consent 2026-10-04). Everything else is never answered."""
    eeo = facts.get("eeo") or {}
    # A race/ethnicity list that offers "Hispanic or Latino" is the same question (consent given 2026-10-01).
    asks_hispanic = HISPANIC.search(f.label) or (re.search(r"\b(race|ethnicity)\b", f.label, re.I)
                                                  and any(HISPANIC.search(o) for o in f.options))
    if asks_hispanic and known(eeo.get("hispanic_or_latino")):
        said = str(eeo["hispanic_or_latino"])
        if f.options:
            yes = said.lower() in ("yes", "true")
            choice = pick(f.options, "hispanic or latino", "hispanic/latino", "hispanic", "latino") if yes else None
            choice = choice or pick(f.options, said)
            if choice:
                return Answer(as_kind(f, choice), "facts", "eeo.hispanic_or_latino")
        else:
            return Answer(said, "facts", "eeo.hispanic_or_latino")
    elif PRONOUNS.search(f.label) and known(eeo.get("pronouns")):
        said = str(eeo["pronouns"])
        if not f.options:
            return Answer(said, "facts", "eeo.pronouns")
        first = re.split(r"[/,\s]+", said.strip())[0]
        choice = pick(f.options, said) or next((o for o in f.options if o.lower().replace(" ", "").startswith(
            said.lower().replace(" ", ""))), None) or pick(f.options, f"{first}/")
        if choice:
            return Answer(as_kind(f, choice), "facts", "eeo.pronouns")
    if f.required:
        return Answer(None, "telegram", ask="protected attribute: never answered automatically")
    return Answer(None, "left_blank", "eeo (protected attribute, left blank)")


def salary_answer(f: Field, facts: dict, job: dict) -> Answer:
    sal = facts.get("salary") or {}
    floor = sal.get("floor_per_month")
    if not known(floor):
        return Answer(None, "telegram", ask="salary floor missing in facts file")
    floor = float(floor)
    lo, hi = job.get("salary_min"), job.get("salary_max")
    period = (job.get("salary_period") or "").lower()
    per_month = {"annual": 1 / 12, "year": 1 / 12, "yearly": 1 / 12, "month": 1, "monthly": 1,
                 "hour": 160, "hourly": 160}.get(period)
    monthly = floor
    ref = "salary.floor_per_month"
    if lo and hi and per_month and (job.get("salary_currency") or "USD").upper() == "USD":
        lo_m, hi_m = lo * per_month, hi * per_month
        gap = has_gap(sal.get("known_gaps") or [], job.get("description") or "")
        target = lo_m + (hi_m - lo_m) * (0.25 if gap else 0.5)
        monthly = max(floor, target)
        ref = "salary.floor_per_month + posted range" + (" (low end: documented gap)" if gap else " (midpoint)")
    yearly = round(monthly * 12 / 1000) * 1000
    monthly = round(monthly / 50) * 50
    if f.kind in ("select", "multi"):
        return Answer(None, "telegram", ref, ask=f"salary as a choice list; target USD {monthly:,.0f}/month")
    if f.kind == "number":
        yearly_wanted = re.search(r"annual|year", f.label, re.I)
        return Answer(str(int(yearly if yearly_wanted else monthly)), "rule", ref + " (USD)")
    if re.search(r"hour", f.label, re.I):
        return Answer(f"USD {monthly / 160:,.0f} per hour", "rule", ref)
    if re.search(r"annual|year|base salary", f.label, re.I):
        return Answer(f"USD {yearly:,.0f} per year", "rule", ref)
    return Answer(f"USD {monthly:,.0f} per month (USD {yearly:,.0f} per year)", "rule", ref)


def has_gap(gaps: list, description: str) -> bool:
    text = description.lower()
    for g in gaps:
        for term in re.findall(r"\b[A-Z]{2,5}\b", str(g)) + re.findall(r"[a-z]{6,}", str(g).lower()):
            if re.search(rf"\b{re.escape(term.lower())}\b", text) and term.lower() not in ("systems", "system"):
                return True
    return False


def rule_answer(f: Field, facts: dict, job: dict, resume_file: str | None) -> Answer | None:
    """Answer from a fixed rule, or None if the field needs the LLM."""
    label = f.label.strip()
    learned = (facts.get("learned") or {}).get(label)
    if known(learned):
        fitted = fit_to_field(f, learned)
        if fitted not in (None, "", []):
            return Answer(fitted, "facts", "learned")
        # the learned reply doesn't fit this form (no matching option / unreadable date): let the LLM or Telegram handle it
    if f.kind == "file":
        if COVER_FILE.search(label):
            return Answer(None, "left_blank") if not f.required else Answer(None, "telegram", ask="cover letter file required")
        if RESUME_FILE.search(label) or f.key.lower() in ("resume", "cv"):
            return Answer(resume_file, "rule", "resumes") if resume_file else Answer(None, "telegram", ask="resume PDF not found")
        return Answer(None, "left_blank") if not f.required else Answer(None, "telegram", ask="file upload required")
    if f.kind == "checkbox":
        # A lone checkbox is a consent. Optional ones (texting, marketing) stay unticked; a required one is a
        # legal waiver: asked once per company, then remembered in facts.legal_waivers.
        if not f.required:
            return Answer(None, "left_blank", "optional consent left unticked")
        company = (job.get("company") or "").strip().lower()
        said = (facts.get("legal_waivers") or {}).get(company)
        if known(said):
            ok = said is True or str(said).lower() in ("yes", "true", "ok")
            return Answer(True, "facts", f"legal_waivers.{company}") if ok else \
                Answer(None, "telegram", f"legal_waivers.{company}", ask="you declined this company's consent before")
        return Answer(None, "telegram", ask=f"legal consent required by {job.get('company')}: {label[:300]}")
    if CURRENT_SALARY.search(label):
        cur = (facts.get("salary") or {}).get("current_per_month")
        if known(cur):
            return Answer(str(cur), "facts", "salary.current_per_month")
        return Answer(None, "telegram", ask="current salary: not in facts file (salary.current_per_month)")
    if SPONSORSHIP.search(label):
        need = (facts.get("work_authorization") or {}).get("needs_visa_sponsorship_to_relocate")
        if not known(need):
            return Answer(None, "telegram", ask="visa sponsorship: not set in facts file")
        yes = need is True or str(need).lower() in ("yes", "true")
        value = (pick(f.options, "yes") if yes else pick(f.options, "no")) if f.options else ("Yes" if yes else "No")
        return Answer(value, "facts", "work_authorization.needs_visa_sponsorship_to_relocate")
    if HEARD.search(label):
        name = BOARD_NAMES.get(job.get("board") or "", (job.get("board") or "").title())
        if f.options:
            choice = pick(f.options, name, "job board", "online job board", "other", "website", "internet")
            return Answer(choice, "rule", "board") if choice else None
        return Answer(name, "rule", "board")
    if SALARY.search(label):
        return salary_answer(f, facts, job)
    for pattern, what in IDENTITY:
        if f.kind in ("text", "select") and pattern.search(label):
            value = identity_value(facts, what) if "." not in what else lookup(facts.get("identity") or {}, what)
            if what == "country" and value and f.options:
                value = pick(f.options, value)
            if value is None:
                if what.startswith("links.") and not f.required:
                    return Answer(None, "left_blank", f"identity.{what}")
                key = "city" if what == "city_country" else what  # city_country is built from city + country
                return Answer(None, "telegram", f"identity.{key}", ask=f"missing in facts file: identity.{key}")
            return Answer(str(value), "facts", f"identity.{what}")
    return None


DRAFT_RULES = """You fill in a job application for the candidate. You get the candidate's facts file \
(the only source of truth), the resume they are applying with, the job posting, and a list of form fields.

Rules:
- Use ONLY what the facts file and the resume say. Never invent employers, dates, numbers, tools, \
certifications or outcomes. A value of TODO or CONFIRM, or an entry with confirmed: false, is UNKNOWN.
- If a field cannot be answered truthfully from those sources, return status "missing" and write \
`question` as one short question the candidate can answer to fill it.
- For a field with options, `answer` must be exactly one of the options, copied character for character.
- For kind "multi", `answer` is a JSON array with every option the sources support (possibly empty).
- For kind "date", `answer` is YYYY-MM-DD.
- Open questions: first person, plain and specific, 60-150 words unless the field obviously wants less. \
Tie the answer to this company and role using the posting. No buzzwords, no flattery.
- Yes/no questions about a skill or experience: answer Yes only if the sources show it.
- Questions about willingness, availability, schedule, time zones, travel, relocation or preferences are the candidate's decision: answer only if the facts file states it directly. Never infer a No (or a Yes) from where the candidate lives, their time zone, or what the file leaves out; return "missing" instead.
- Years of experience: use the numbers from the facts file `skills.*.since` (today is [TODAY]); never round up.
- `refs`: the facts-file paths (like employment[1], skills.sql, projects[0]) or "resume" that back the answer.
- Write in the language of the question.

Return JSON: {"answers": [{"key": "...", "status": "ok" | "missing", "answer": "...", "refs": ["..."], \
"question": "..."}]} with one entry per field, same keys."""


def facts_for_llm(facts: dict) -> str:
    """The facts file without the parts the LLM must never use (protected attributes, legal waivers)."""
    safe = {k: v for k, v in facts.items() if k not in ("eeo", "legal_waivers")}
    return yaml.safe_dump(safe, allow_unicode=True, sort_keys=False)


def draft(client, model: str, fields: list[Field], facts: dict, resume_text: str, posting: str,
          today: str, attempts: int = 2) -> dict[str, Answer]:
    system = "\n\n".join([DRAFT_RULES.replace("[TODAY]", today), "=== FACTS FILE ===\n" + facts_for_llm(facts),
                          "=== RESUME ===\n" + resume_text])
    user = "=== JOB POSTING ===\n" + posting + "\n\n=== FIELDS ===\n" + json.dumps(
        [{"key": f.key, "label": f.label, "kind": f.kind, "required": f.required, **({"options": f.options} if f.options else {})}
         for f in fields], ensure_ascii=False)
    last = None
    for _ in range(attempts):
        try:
            text, _usage = llm.complete_json(client, model, system, user)
            items = {a.get("key"): a for a in json.loads(text).get("answers", []) if isinstance(a, dict)}
            break
        except (llm.LLMError, json.JSONDecodeError, AttributeError) as e:
            last = e
    else:
        raise llm.LLMError(f"could not draft answers: {last}")
    out = {}
    for f in fields:
        a = items.get(f.key) or {}
        refs = ", ".join(a.get("refs") or []) or None
        raw = a.get("answer")
        if f.kind == "multi":
            value = [v for v in (raw if isinstance(raw, list) else []) if v in f.options]
            bad = not isinstance(raw, list) or len(value) != len(raw) or (f.required and not value)
        else:
            value = (str(raw) if raw is not None else "").strip()
            bad = not value or (f.options and value not in f.options)
        if a.get("status") != "ok" or bad:
            if f.required:
                q = a.get("question") or f"How should I answer: {f.label}"
                out[f.key] = Answer(None, "telegram", refs, ask=f"missing: {q}")
            else:
                out[f.key] = Answer(None, "left_blank", refs)
            continue
        out[f.key] = Answer(value, "facts_llm", refs, review=f.kind == "textarea" or len(str(value)) > 200)
    return out


def outside_location_list(f: Field, facts: dict) -> bool:
    if f.kind != "select" or not f.required or len(f.options) < 3 or not LOCATION_Q.search(f.label):
        return False
    ident = facts.get("identity") or {}
    mine = [str(v) for v in (lookup(ident, "country"), lookup(ident, "city")) if v]
    return not any(LOCATION_ESCAPE.search(o) or any(m.lower() in o.lower() for m in mine) for o in f.options)


def plan(fields: list[Field], facts: dict, job: dict, resume_file: str | None = None, resume_text: str = "",
         posting: str = "", client=None, model: str | None = None, today: str = "") -> Plan:
    answers: dict[str, Answer] = {}
    authorized = authorized_places(facts)
    for f in fields:
        place = place_of(f.label, WORK_AUTH) or place_of(f.label, RESIDENCE)
        # "Are you based in LATAM and able to work US hours?" names the US only for the schedule: a region
        # that includes Guatemala is never a knockout (found on Power Digital, 2026-12-08).
        if place and INCLUDES_ME.search(f.label):
            place = None
        if place and place not in authorized:
            return Plan(answers, knockout=f"form requires being authorized or based in {place}: {f.label[:80]}")
        if outside_location_list(f, facts):
            return Plan(answers, knockout=f"form only accepts these locations ({', '.join(f.options[:3])}...): {f.label[:60]}")
    rest = []
    for f in fields:
        if PROTECTED.search(f.label) and not SALARY.search(f.label):
            answers[f.key] = protected_answer(f, facts)
            continue
        a = rule_answer(f, facts, job, resume_file)
        if a is None:
            rest.append(f)
        else:
            answers[f.key] = a
    if rest:
        if client is None:
            for f in rest:
                answers[f.key] = Answer(None, "telegram" if f.required else "left_blank",
                                        ask="no LLM available to draft this" if f.required else None)
        else:
            answers.update(draft(client, model or llm.model_name(), rest, facts, resume_text, posting, today))
    return Plan(answers)
