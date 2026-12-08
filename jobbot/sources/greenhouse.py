"""Greenhouse company boards (boards-api.greenhouse.io). See companyboards.py for why and how."""

import datetime as dt

from jobbot.sources import companyboards as cb
from jobbot.sources.common import get_json

BOARD = "greenhouse"
# slug -> display name. Validated live 2026-12-08 (encora10 34 on-track LatAm postings, sezzle 14, power digital 13).
# Companies with 0 today stay listed: they hire remote in LatAm and post on-track roles now and then.
COMPANIES = {
    "encora10": "Encora", "sezzle": "Sezzle", "powerdigitalmarketing": "Power Digital Marketing",
    "wizeline": "Wizeline", "canonical": "Canonical", "nimblegravity": "Nimble Gravity", "scaleai": "Scale AI",
    "turing": "Turing", "make": "Make", "gitlab": "GitLab", "gruns": "Grüns",
}


def _ts(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None
    except ValueError:
        return None


def load_company(slug, name):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", pause=0.3)
    for j in data.get("jobs", []):
        yield {"id": j["id"], "slug": slug, "company": j.get("company_name") or name, "title": j["title"],
               "location": (j.get("location") or {}).get("name", ""), "workplace": None,
               "url": j["absolute_url"],
               # the hosted form always works, even when absolute_url points at the company's own careers page
               "apply_url": f"https://job-boards.greenhouse.io/{slug}/jobs/{j['id']}",
               "published": _ts(j.get("first_published") or j.get("updated_at")),
               "description": cb.strip_html(j.get("content"))}


def fetch(query, pages=2):
    yield from cb.fetch_all(BOARD, COMPANIES, load_company)


eligibility = cb.eligibility


def normalize(raw):
    return cb.normalize(BOARD, "greenhouse", raw)


def track_text(raw):
    return [raw["title"]]
