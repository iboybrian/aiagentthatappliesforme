"""Company job boards read straight from the ATS public APIs (Greenhouse, Lever, Ashby).

Chosen 2026-12-08 as the next sources after measuring the options live: the big remote
aggregators (Remotive, Remote OK, We Work Remotely, Working Nomads, Jobicy) gave 0-7 on-track
postings open to Guatemala/LatAm per day, and every one of them needs `resolve` (Cloudflare,
Apply buttons, redirects). Going to the ATS of companies that hire remote in LatAm gave ~110
on-track postings on day one, and the form is one the bot already fills (greenhouse/lever/ashby
fillers), so `apply_url` and `ats` are set here and `resolve` is skipped entirely.

Each board module (greenhouse.py, lever.py, ashby.py) lists its companies and parses its API
into the common `raw` shape below; this module holds the shared fetch/eligibility/normalize.

    raw = {"id", "slug", "company", "title", "location", "workplace", "url", "apply_url",
           "published" (unix seconds or None), "description", "salary_min", "salary_max",
           "salary_currency", "salary_period"}

Only on-track titles are yielded: Jobgether alone lists ~3,600 postings, and storing every
off-track one as a skipped row would bloat the DB for nothing.
"""

import html
import re
import time

from jobbot.sources.common import FLOOR_USD_MONTH, MAX_AGE_DAYS, is_nearby, monthly_usd
from jobbot.tracks import match_tracks

# Location text that includes a Guatemala-based contractor. Other LatAm countries are kept too
# (decision 2026-11-24, same as getonbrd/latojobs): nearshore companies listing "Colombia" or
# "Mexico" often take anyone in the region, and here no platform blocks the Apply button.
REGION = re.compile(r"\b(latam|latin america|latinoam[eé]rica|am[eé]rica latina|americas|guatemala|central america|"
                    r"centroam[eé]rica|south america|worldwide|anywhere|global)\b", re.I)
NOT_REMOTE = re.compile(r"\b(hybrid|h[ií]brido|on-?site|presencial|in[- ]office)\b", re.I)

_CACHE: dict[str, list[dict]] = {}


def strip_html(s: str | None) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def fetch_all(board: str, companies: dict, load_company, out=print) -> list[dict]:
    """Every on-track posting of every company, once per run (discover calls fetch() per query)."""
    if board in _CACHE:
        return _CACHE[board]
    jobs = []
    for slug, name in companies.items():
        try:
            for raw in load_company(slug, name):
                if match_tracks(raw["title"]):
                    jobs.append(raw)
        except Exception as e:   # one company's board down or renamed must not stop the rest
            out(f"  [{board}] {slug}: {str(e)[:80]}")
    _CACHE[board] = jobs
    return jobs


def location_ok(text: str) -> bool:
    if REGION.search(text or ""):
        return True
    parts = re.split(r"[,;/|()\-–]+| or | and ", (text or "").lower())
    return any(is_nearby(p) for p in parts)


def eligibility(raw: dict, now: float | None = None) -> str | None:
    now = now or time.time()
    if re.search(r"\b(intern|internship|pasant[ií]a|est[aá]gio|estagi[aá]ri[oa]|trainee)\b", raw.get("title") or "", re.I):
        return "internship"
    if raw.get("published") and now - raw["published"] > MAX_AGE_DAYS * 86400:
        return "older than 30 days"
    loc = raw.get("location") or ""
    wp = (raw.get("workplace") or "").lower()
    if wp in ("onsite", "on-site", "hybrid") or NOT_REMOTE.search(loc):
        return f"not remote: {wp or loc[:40]}"
    if not location_ok(loc):
        return f"location: {loc[:60] or 'not listed'} only"
    pay = monthly_usd(raw.get("salary_min"), raw.get("salary_max"), raw.get("salary_period"), raw.get("salary_currency"))
    if pay is not None and pay < FLOOR_USD_MONTH:
        return f"pay ~${pay:,.0f}/mo below floor"
    return None


def normalize(board: str, ats_name: str, raw: dict) -> dict:
    return dict(
        board=board,
        external_id=f"{raw['slug']}:{raw['id']}",
        url=raw["url"],
        apply_url=raw["apply_url"],
        ats=ats_name,
        title=raw["title"],
        company=raw["company"],
        location_raw=raw.get("location"),
        remote_modality=raw.get("workplace") or "remote",
        salary_min=raw.get("salary_min"), salary_max=raw.get("salary_max"),
        salary_currency=raw.get("salary_currency"), salary_period=raw.get("salary_period"),
        posted_at=str(int(raw["published"])) if raw.get("published") else "",
        description=raw.get("description"),
    )


def raw_from_row(row) -> dict:
    """Enough of `raw` to re-run eligibility() on a stored job (discover --recheck-titles)."""
    try:
        published = float(row["posted_at"]) if row["posted_at"] else None
    except ValueError:
        published = None
    return {"title": row["title"], "location": row["location_raw"], "workplace": row["remote_modality"],
            "published": published, "salary_min": row["salary_min"], "salary_max": row["salary_max"],
            "salary_currency": row["salary_currency"], "salary_period": row["salary_period"]}
