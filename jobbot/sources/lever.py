"""Lever company boards (api.lever.co/v0/postings). See companyboards.py for why and how."""

from jobbot.sources import companyboards as cb
from jobbot.sources.common import get_json

BOARD = "lever"
# Validated live 2026-12-08: ciandt 19 on-track LatAm postings, jobgether 18 (a remote-jobs matcher that
# posts partner companies' roles on its own Lever board), RyzLabs 3, oowlish 2.
COMPANIES = {"ciandt": "CI&T", "jobgether": "Jobgether", "RyzLabs": "Ryz Labs", "oowlish": "Oowlish", "toptal": "Toptal"}

PERIOD = {"per-year-salary": "annual", "per-month-salary": "monthly", "per-hour-wage": "hourly", "per-week-salary": "weekly"}


def load_company(slug, name):
    data = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json", pause=0.3)
    for j in data if isinstance(data, list) else []:
        cat = j.get("categories") or {}
        locs = [cat.get("location") or ""] + list(cat.get("allLocations") or [])
        sal = j.get("salaryRange") or {}
        desc = " ".join(filter(None, [j.get("descriptionPlain"), *[cb.strip_html(l.get("content")) for l in j.get("lists") or []],
                                      j.get("additionalPlain")]))
        yield {"id": j["id"], "slug": slug, "company": name, "title": j["text"],
               "location": " / ".join(dict.fromkeys(l for l in locs if l)), "workplace": j.get("workplaceType"),
               "url": j["hostedUrl"], "apply_url": j.get("applyUrl") or j["hostedUrl"].rstrip("/") + "/apply",
               "published": (j.get("createdAt") or 0) / 1000 or None, "description": desc,
               "salary_min": sal.get("min"), "salary_max": sal.get("max"), "salary_currency": sal.get("currency"),
               "salary_period": PERIOD.get(sal.get("interval") or "")}


def fetch(query, pages=2):
    yield from cb.fetch_all(BOARD, COMPANIES, load_company)


eligibility = cb.eligibility


def normalize(raw):
    return cb.normalize(BOARD, "lever", raw)


def track_text(raw):
    return [raw["title"]]
