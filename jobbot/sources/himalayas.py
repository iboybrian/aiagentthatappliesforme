"""Himalayas public JSON API (https://himalayas.app/jobs/api/search)."""

import json
import time
from urllib.parse import quote

from jobbot.sources.common import FLOOR_USD_MONTH, MAX_AGE_DAYS, TZ_OK, get_json, monthly_usd
from jobbot.tracks import match_tracks

BOARD = "himalayas"
# A restriction list that names any of these includes Guatemala.
REGION_OK = {"worldwide", "anywhere", "global", "latin america", "latam", "americas", "central america", "north america", "guatemala"}


def fetch(query: str, pages: int = 2, limit: int = 20):
    for page in range(1, pages + 1):   # the API ignores `offset`: every offset returns the first page again
        url = f"https://himalayas.app/jobs/api/search?q={quote(query)}&limit={limit}&page={page}"
        jobs = get_json(url, pause=1.5).get("jobs", [])   # Himalayas rate-limits (HTTP 429) quickly
        yield from jobs
        if len(jobs) < limit:
            break


def eligibility(raw: dict, now: float | None = None) -> str | None:
    """None if the posting is open to a Guatemala-based contractor, else the reason."""
    now = now or time.time()
    if raw.get("expiryDate") and raw["expiryDate"] < now:
        return "expired"
    if raw.get("pubDate") and now - raw["pubDate"] > MAX_AGE_DAYS * 86400:
        return "older than 30 days"
    restr = raw.get("locationRestrictions") or []
    # No is_nearby() here (unlike other boards): Himalayas itself refuses the Apply button with "Location
    # not eligible" when Guatemala isn't in the posting's list, so a "Mexico only" posting can't be applied
    # to at all, whatever the company would accept. Seen on Ciena, Helpware, Talent Sam (2026-12-07).
    if restr and not ({r.lower() for r in restr} & REGION_OK):
        return f"location: {', '.join(restr)[:60]} only"
    tz = raw.get("timezoneRestrictions") or []
    if tz and not any(int(round(t)) in TZ_OK for t in tz):
        return f"timezone: {tz}"
    if "intern" in (raw.get("employmentType") or "").lower():
        return "internship"
    pay = monthly_usd(raw.get("minSalary"), raw.get("maxSalary"), raw.get("salaryPeriod"), raw.get("currency"))
    if pay is not None and pay < FLOOR_USD_MONTH:
        return f"pay ~${pay:,.0f}/mo below floor"
    return None


def normalize(raw: dict) -> dict:
    return dict(
        board=BOARD,
        external_id=raw["guid"],
        url=raw["applicationLink"],
        title=raw["title"],
        company=raw.get("companyName"),
        location_raw=json.dumps({"restrictions": raw.get("locationRestrictions"), "tz": raw.get("timezoneRestrictions")}),
        remote_modality="remote",
        salary_min=raw.get("minSalary"), salary_max=raw.get("maxSalary"),
        salary_currency=raw.get("currency"), salary_period=raw.get("salaryPeriod"),
        posted_at=str(raw.get("pubDate") or ""), deadline=str(raw.get("expiryDate") or ""),
        description=raw.get("description") or raw.get("excerpt"),
    )


def track_text(raw: dict) -> list[str]:
    return [raw.get("title", ""), " ".join(raw.get("categories") or [])]
