"""Recognize which applicant-tracking system a URL belongs to."""

from urllib.parse import urlparse

# host suffix -> ats name
KNOWN = {
    "greenhouse.io": "greenhouse", "lever.co": "lever", "ashbyhq.com": "ashby", "workable.com": "workable",
    "recruitee.com": "recruitee", "teamtailor.com": "teamtailor", "breezy.hr": "breezy", "bamboohr.com": "bamboohr",
    "myworkdayjobs.com": "workday", "smartrecruiters.com": "smartrecruiters", "jazzhr.com": "jazzhr",
    "applytojob.com": "jazzhr", "personio.de": "personio", "personio.com": "personio", "pinpointhq.com": "pinpoint",
    "rippling.com": "rippling", "recruitcrm.io": "recruitcrm", "comeet.com": "comeet", "join.com": "join",
    "homerun.co": "homerun", "icims.com": "icims", "jobvite.com": "jobvite", "dover.com": "dover",
    "getonbrd.com": "getonbrd",
    # never automated, by decision
    "linkedin.com": "linkedin", "indeed.com": "indeed",
}

# ATSs that have a form filler. Anything else is logged as skipped.
SUPPORTED = {"greenhouse", "lever", "ashby", "getonbrd", "recruitee", "breezy"}
FORBIDDEN = {"linkedin", "indeed"}

# Sign-in pages. Landing here means the board wants you logged in; it is never the employer's form.
LOGIN_HOSTS = {"accounts.google.com", "appleid.apple.com", "login.microsoftonline.com", "login.live.com"}


def detect(url: str | None) -> str | None:
    host = urlparse(url or "").netloc.lower().split(":")[0]
    for suffix, name in KNOWN.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return None


def host(url: str | None) -> str:
    return urlparse(url or "").netloc.lower().removeprefix("www.")


def is_login(url: str | None) -> bool:
    return host(url) in LOGIN_HOSTS or (host(url) == "github.com" and urlparse(url).path.startswith("/login"))


def form_url(url: str, name: str | None) -> str:
    """The page the filler expects. Breezy postings resolve to the job description
    (<co>.breezy.hr/p/<id>-slug?utm...), but the form lives at .../p/<id>-slug/apply."""
    if name == "breezy" and "/p/" in url:
        base = url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
        return base if base.endswith("/apply") else base + "/apply"
    return url
