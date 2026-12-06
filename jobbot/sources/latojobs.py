"""LatoJobs (https://www.latojobs.com) — LATAM job board, no public JSON API.

The board has no documented API, but `/jobs?search=<query>&page=N` is server-rendered:
curl gets the full job list in the HTML (BeautifulSoup is enough, no browser needed).
Each card already shows location, remote/on-site/hybrid, seniority and a relative
posting date, so discover never has to hit a job's detail page. `url` points at the
LatoJobs job page itself (not the company's ATS) — resolve.py's browser step follows
the page's own "Apply on Company Website" link, same as it does for himalayas postings.
"""

import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from bs4 import BeautifulSoup

from jobbot.sources.common import MAX_AGE_DAYS, get_html

BOARD = "latojobs"
BASE = "https://www.latojobs.com"
PER_PAGE = 12
# LatoJobs lists local AND remote roles across all of LATAM; only "Remote" cards
# are open to a Guatemala-based contractor regardless of which country they're tagged to.
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def fetch(query: str, pages: int = 2, per_page: int = PER_PAGE):
    for page in range(1, pages + 1):
        url = f"{BASE}/jobs?search={quote(query)}&page={page}"
        html = get_html(url, pause=1.2)
        cards = _parse_cards(html)
        yield from cards
        if len(cards) < per_page:
            break


def _parse_cards(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    uuid_re = re.compile(r"^/jobs/[0-9a-f-]{36}$")
    out = []
    for h3 in soup.select("h3"):
        a = h3.find_parent("a") or h3.find_next("a")
        link = a if a and uuid_re.match(a.get("href") or "") else None
        if link is None:
            # title and link are usually siblings inside the same card div
            card = h3.find_parent("div")
            link = card.find("a", href=uuid_re) if card else None
        if link is None:
            continue
        card = link.find_parent("div", class_=re.compile(r"flex-1"))
        if card is None:
            continue
        company_a = card.select_one('a[href^="/companies/"]')
        badges = [sp.get_text(" ", strip=True) for sp in card.select("div.flex-wrap span")]
        bottom = card.select("div.justify-between span")
        location = badges[0] if badges else ""
        modality = next((b for b in badges[1:] if b.lower() in ("remote", "on-site", "hybrid")), "")
        posted = bottom[0].get_text(" ", strip=True) if bottom else ""
        seniority = bottom[1].get_text(" ", strip=True) if len(bottom) > 1 else ""
        out.append(dict(
            external_id=link["href"].rsplit("/", 1)[-1],
            url=BASE + link["href"],
            title=h3.get_text(" ", strip=True),
            company=company_a.get_text(strip=True) if company_a else None,
            location=location,
            modality=modality,
            posted=posted,
            seniority=seniority,
        ))
    return out


def _posted_days_ago(text: str, now: float | None = None) -> float | None:
    """Parse LatoJobs' relative/absolute posting date into days-since-posted."""
    now = now or time.time()
    t = (text or "").strip().lower()
    if not t:
        return None
    if t == "today":
        return 0.0
    if t == "yesterday":
        return 1.0
    m = re.match(r"(\d+)\s*day", t)
    if m:
        return float(m.group(1))
    m = re.match(r"(\d+)\s*week", t)
    if m:
        return float(m.group(1)) * 7
    m = re.match(r"(\d+)\s*month", t)
    if m:
        return float(m.group(1)) * 30
    m = re.match(r"([a-z]{3})\w* (\d{1,2}),? (\d{4})", t)
    if m and m.group(1).title() in MONTHS:
        posted = datetime(int(m.group(3)), MONTHS[m.group(1).title()], int(m.group(2)), tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - posted).total_seconds() / 86400
    return None


def eligibility(raw: dict, now: float | None = None) -> str | None:
    """None if the posting is open to a Guatemala-based contractor, else the reason."""
    age = _posted_days_ago(raw.get("posted"), now)
    if age is not None and age > MAX_AGE_DAYS:
        return "older than 30 days"
    mode = (raw.get("modality") or "").strip().lower()
    if mode != "remote":
        return mode or "no remote badge"
    return None


def normalize(raw: dict) -> dict:
    return dict(
        board=BOARD,
        external_id=raw["external_id"],
        url=raw["url"],
        title=raw["title"],
        company=raw.get("company"),
        location_raw=raw.get("location"),
        remote_modality=(raw.get("modality") or "").lower() or None,
        posted_at=raw.get("posted"),
        description=None,   # not shown on the list card; resolve's browser step sees the real posting
    )


def track_text(raw: dict) -> list[str]:
    return [raw.get("title", ""), raw.get("seniority") or ""]
