"""Get on Board public JSON API (https://getonbrd.com/api/v0)."""

import time
from urllib.parse import quote

from jobbot.sources.common import FLOOR_USD_MONTH, MAX_AGE_DAYS, get_json, is_nearby

BOARD = "getonbrd"


def fetch(query: str, pages: int = 2, per_page: int = 50):
    for page in range(1, pages + 1):
        url = f"https://getonbrd.com/api/v0/search/jobs?query={quote(query)}&per_page={per_page}&page={page}&expand=%5B%22company%22%2C%22location_tenants%22%2C%22location_regions%22%5D"
        data = get_json(url).get("data", [])
        yield from data
        if len(data) < per_page:
            break


def eligibility(raw: dict, now: float | None = None) -> str | None:
    a = raw["attributes"]
    now = now or time.time()
    if a.get("published_at") and now - a["published_at"] > MAX_AGE_DAYS * 86400:
        return "older than 30 days"
    mode = a.get("remote_modality")
    if mode == "remote_local":
        # Remote, but only for people in the listed countries/regions. The
        # country list is under location_tenants, not `countries` (always "Remote").
        places = _places(a)
        if not ({"guatemala", "central_america"} & places) and not any(is_nearby(p) for p in places):
            shown = ", ".join(sorted(places))[:50] or "no country listed"
            return f"remote only within {shown}"
    elif mode != "fully_remote":
        return f"{mode or 'not remote'}"
    # Salaries on Get on Board are USD per month.
    top = a.get("max_salary") or a.get("min_salary")
    if top and top < FLOOR_USD_MONTH:
        return f"pay ~${top:,.0f}/mo below floor"
    return None


def _places(a: dict) -> set[str]:
    ids = set()
    for key in ("location_tenants", "location_regions"):
        for item in (a.get(key) or {}).get("data", []):
            ids.add(str(item.get("id")).lower())
    return ids


def _company(a: dict):
    c = ((a.get("company") or {}).get("data") or {}).get("attributes") or {}
    return c.get("name")


def normalize(raw: dict) -> dict:
    a = raw["attributes"]
    url = raw["links"]["public_url"]
    return dict(
        board=BOARD,
        external_id=raw["id"],
        url=url,
        apply_url=url + "/applications/new",
        ats="getonbrd",
        title=a["title"],
        company=_company(a),
        location_raw=", ".join(sorted(_places(a))) or ", ".join(a.get("countries") or []),
        remote_modality=a.get("remote_modality"),
        salary_min=a.get("min_salary"), salary_max=a.get("max_salary"),
        salary_currency="USD", salary_period="monthly",
        posted_at=str(a.get("published_at") or ""),
        description=" ".join(filter(None, [a.get("description_headline"), a.get("description"), a.get("functions"), a.get("desirable")])),
    )


def track_text(raw: dict) -> list[str]:
    a = raw["attributes"]
    return [a.get("title", ""), a.get("category_name") or ""]
