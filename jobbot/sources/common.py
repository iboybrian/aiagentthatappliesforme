import json
import time
import urllib.error
import urllib.request

# Cloudflare-fronted sites reject Python's default user agent.
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
           "Accept": "application/json"}

FLOOR_USD_MONTH = 2500
MAX_AGE_DAYS = 30
# Guatemala is UTC-6 with no DST. The target is Canada/US overlap, so accept
# postings that pin hours anywhere from Pacific (-8, with slack) to Atlantic (-3).
TZ_OK = range(-9, -2)

# Remote postings limited to another Latin American country (or Portugal) are kept and scored anyway
# (decision 2026-11-24): companies hiring "Brazil only" or "Mexico only" for nearshore work sometimes take a
# Guatemala-based contractor, and Brian wants volume. US/UK/Canada/EU/Asia-only postings are still dropped.
NEARBY_COUNTRIES = {
    "mexico", "méxico", "brazil", "brasil", "argentina", "colombia", "costa rica", "chile", "peru", "perú",
    "ecuador", "bolivia", "uruguay", "paraguay", "venezuela", "el salvador", "honduras", "nicaragua", "panama",
    "panamá", "dominican republic", "republica dominicana", "puerto rico", "south america", "portugal",
}


def is_nearby(place: str) -> bool:
    """True for a Latin American country/region name or Get on Board slug ('costa_rica')."""
    return str(place).strip().lower().replace("_", " ") in NEARBY_COUNTRIES


def _backoff(e: urllib.error.HTTPError, attempt: int) -> float:
    """Seconds to wait before retrying: what the server asked for (Retry-After), else 3, 6, 12, 24."""
    try:
        asked = float(e.headers.get("Retry-After") or 0)
    except (ValueError, AttributeError):   # Retry-After can also be an HTTP date
        asked = 0
    return min(asked or 3 * 2 ** attempt, 60)


def get_json(url: str, retries: int = 5, pause: float = 0.8):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            time.sleep(pause)
            return data
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < retries - 1:
                time.sleep(_backoff(e, attempt))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt < retries - 1:
                time.sleep(2 ** (attempt + 1))
                continue
            raise


def get_html(url: str, retries: int = 5, pause: float = 0.8) -> str:
    """Like get_json, but for boards with no JSON API: fetch raw server-rendered HTML."""
    html_headers = {**HEADERS, "Accept": "text/html"}
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=html_headers)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read().decode("utf-8", errors="replace")
            time.sleep(pause)
            return data
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < retries - 1:
                time.sleep(_backoff(e, attempt))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt < retries - 1:
                time.sleep(2 ** (attempt + 1))
                continue
            raise


def monthly_usd(lo, hi, period, currency):
    """Top of the posted range as USD/month, or None if it can't be told."""
    top = hi or lo
    if not top or (currency and currency.upper() != "USD"):
        return None
    factor = {"hourly": 173.0, "daily": 21.0, "weekly": 4.33, "monthly": 1.0, "annual": 1 / 12, "yearly": 1 / 12}.get((period or "").lower())
    return top * factor if factor else None
