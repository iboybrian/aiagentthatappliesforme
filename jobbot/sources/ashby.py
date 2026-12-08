"""Ashby company boards (api.ashbyhq.com/posting-api/job-board). See companyboards.py for why and how."""

import datetime as dt

from jobbot.sources import companyboards as cb
from jobbot.sources.common import get_json

BOARD = "ashby"
# Validated live 2026-12-08: truelogic 11 on-track LatAm postings, nubank 3, addi 2. n8n and mercor post
# AI-automation roles now and then.
COMPANIES = {"truelogic": "Truelogic", "nubank": "Nubank", "addi": "Addi", "n8n": "n8n", "mercor": "Mercor",
             "thoughtworks": "Thoughtworks", "g2i": "G2i"}

WORKPLACE = {"OnSite": "onsite", "Hybrid": "hybrid", "Remote": "remote"}


def _ts(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None
    except ValueError:
        return None


def load_company(slug, name):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=false", pause=0.3)
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        wp = WORKPLACE.get(j.get("workplaceType") or "") or ("remote" if j.get("isRemote") else None)
        yield {"id": j["id"], "slug": slug, "company": name, "title": j["title"],
               "location": " / ".join(dict.fromkeys(l for l in locs if l)), "workplace": wp,
               "url": j["jobUrl"], "apply_url": j.get("applyUrl") or j["jobUrl"].rstrip("/") + "/application",
               "published": _ts(j.get("publishedAt")), "description": j.get("descriptionPlain") or cb.strip_html(j.get("descriptionHtml"))}


def fetch(query, pages=2):
    yield from cb.fetch_all(BOARD, COMPANIES, load_company)


eligibility = cb.eligibility


def normalize(raw):
    return cb.normalize(BOARD, "ashby", raw)


def track_text(raw):
    return [raw["title"]]
