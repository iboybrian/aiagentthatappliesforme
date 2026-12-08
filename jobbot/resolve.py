"""Find where each queued posting's Apply button really leads.

    python -m jobbot.resolve             # up to 10 queued postings, visible Chrome
    python -m jobbot.resolve --limit 3 --headless

Directory boards (Himalayas, We Work Remotely, LatoJobs) only link out to the
company's own applicant-tracking system. This opens each posting in the saved
browser profile, follows the Apply link, and records the destination URL and
ATS. It never fills or submits anything. Postings that lead to an ATS with no
filler yet, or to LinkedIn/Indeed, are marked skipped with the reason.
"""

import argparse
import re
from urllib.parse import urlparse
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from jobbot import ats, db, review
from jobbot.browser import BrowserClosed, start

# Cloudflare shows its check in the browser's language, so match the title in several languages,
# and also look for markup that only the challenge page has (language independent).
CHALLENGE_TITLE = re.compile(r"^\s*(just a moment|un momento|um momento|un instant|einen moment|un attimo)", re.I)
CHALLENGE_BODY = re.compile(
    r"performing security verification|verify you are (a )?human|checking your browser|"
    r"realizando verificaci[oó]n de seguridad|verificaci[oó]n de seguridad en curso|verifique que es un ser humano|"
    r"verifica que eres (un )?humano|verificando que eres (un )?humano|"
    r"verifique se voc[eê] [eé] humano|v[eé]rifiez que vous [eê]tes humain|v[eé]rification de s[eé]curit[eé]|"
    r"best[aä]tigen sie, dass sie ein mensch|sicherheits[uü]berpr[uü]fung", re.I)
CHALLENGE_DOM = "() => !!(window._cf_chl_opt || document.querySelector('#challenge-form, #challenge-running, #challenge-stage, #cf-challenge-running'))"
# Interstitials that sit between a board's Apply button and the employer's form (Himalayas: "I'm ready to apply").
CONTINUE = re.compile(r"i['\u2019]?m ready to apply|continue to (apply|application)|apply on (the )?company|"
                      r"go to (the )?application|proceed to (apply|application)", re.I)
APPLY = re.compile(r"^\s*(easy\s+|quick\s+)?apply\b|apply\s+(now|for|here|on)", re.I)
# What a board shows when its Apply button wants an account first.
LOGIN_TEXT = re.compile(r"(sign up|log ?in|sign in|create (a free |an )?account|register) to (apply|continue|view)|"
                        r"(inicia sesi[oó]n|reg[ií]strate|crea una cuenta) para (postular|aplicar|continuar)", re.I)

FIND_BUDGET = 15.0          # seconds to wait for an Apply button to show up on a loaded page
SHOTS = Path("data/screenshots")


def _title(page) -> str:
    """The page title, with a time limit. page.title() has none, and a frozen tab froze the whole run (2026-11-22)."""
    try:
        return page.locator("title").first.text_content(timeout=500) or ""
    except Exception as e:
        if is_closed_error(e):
            raise
        return ""


def is_challenge(page) -> bool:
    """Cloudflare-style human check. The bot never touches it; a person solves it. Every read has a time limit."""
    try:
        page.wait_for_function(CHALLENGE_DOM, timeout=500)
        return True
    except Exception as e:
        if is_closed_error(e):
            raise
    if CHALLENGE_TITLE.search(_title(page)):
        return True
    try:
        return bool(CHALLENGE_BODY.search(page.inner_text("body", timeout=2000)[:1500]))
    except Exception as e:
        if is_closed_error(e):
            raise
        return False


def human_prompt(url: str, seconds: float) -> str:
    return (f"   >>> Human check on {ats.host(url)}. Click the checkbox in the browser window and LEAVE THE WINDOW OPEN: "
            f"the program continues by itself (waiting up to {seconds:.0f}s)...")


def wait_for_human(page, seconds: float, out=print) -> bool:
    """True once the check is gone. Waits up to `seconds` for a person to solve it in the visible window."""
    if not is_challenge(page):
        return True
    if seconds <= 0:
        return False
    out(human_prompt(page.url, seconds))
    deadline = time.time() + seconds
    while time.time() < deadline:
        page.wait_for_timeout(1500)
        if not is_challenge(page):
            page.wait_for_timeout(1500)
            return True
    return False


def tab_in_challenge(session, tab_id: str) -> bool:
    tab = session.tab(tab_id)
    if tab is None:
        raise BrowserClosed("the posting's tab has been closed")
    return bool(CHALLENGE_TITLE.search(tab.get("title") or ""))


def wait_tab_titled(session, tab_id: str, seconds: float = 6.0) -> None:
    """Wait (still disconnected) until the tab shows a real title. While a page loads, Chrome reports its URL as the
    title; attaching that early can land in the middle of Cloudflare's own check, which then never finishes."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        tab = session.tab(tab_id)
        if tab is None:
            raise BrowserClosed("the posting's tab has been closed")
        title, url = (tab.get("title") or "").strip(), tab.get("url") or ""
        if title and title not in url:
            return
        time.sleep(0.5)


def open_page(session, url: str, wait: float, human_wait: float, out=print):
    """Load url and get past any human check. Returns the page, or None while the check is unsolved.

    With real Chrome the bot opens the page while disconnected and stays disconnected until
    the check is gone, so the check sees an ordinary browser and stops looping.
    """
    if session.can_detach:
        tab = session.open_tab(url)
        time.sleep(wait)
        wait_tab_titled(session, tab)
        if tab_in_challenge(session, tab):
            if human_wait <= 0:
                return None
            out(human_prompt(url, human_wait))
            deadline = time.time() + human_wait
            while tab_in_challenge(session, tab):
                if time.time() > deadline:
                    return None
                time.sleep(1.5)
            time.sleep(2)
        page = session.attach(tab)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception as e:
            if is_closed_error(e):
                raise
    else:
        page = session.page
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(wait * 1000)
    return page if wait_for_human(page, human_wait, out) else None


def find_continue(page):
    for role in ("button", "link"):
        loc = page.get_by_role(role, name=CONTINUE)
        try:
            if loc.count() and loc.first.is_visible():
                return loc.first
        except Exception:
            pass
    return None


def find_apply(page):
    """The first VISIBLE Apply link/button, or None. Hidden copies (mobile menus, templates) are skipped, and every
    lookup has a time limit so a stuck page cannot hang the run."""
    for role in ("link", "button"):
        loc = page.get_by_role(role, name=APPLY).filter(visible=True).first
        try:
            loc.wait_for(state="attached", timeout=500)
            return loc
        except Exception as e:
            if is_closed_error(e):
                raise
    return None


def wait_for_apply(page, human_wait: float, out, budget: float = FIND_BUDGET):
    """(button or None, captcha_unsolved). Waits up to `budget` seconds: pages often render the button late."""
    deadline = time.time() + budget
    while True:
        btn = find_apply(page)
        if btn is not None:
            return btn, False
        if is_challenge(page) and not wait_for_human(page, human_wait, out):
            return None, True
        if time.time() > deadline:
            return None, False
        page.wait_for_timeout(1500)


def _snapshot(page, url: str) -> str:
    """Screenshot of what the bot saw when it gave up, so the next fix is based on evidence, not guesses."""
    path = SHOTS / ("resolve_" + re.sub(r"[^a-zA-Z0-9]+", "_", url.split("?")[0].split("//")[-1])[-80:] + ".png")
    try:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(path), timeout=5000)
        return str(path)
    except Exception as e:
        if is_closed_error(e):
            raise
        return "screenshot failed"


EASY_APPLY = re.compile(r"^\s*Apply to .+$", re.M)


def _redirected_away(asked: str, landed: str) -> bool:
    """True when the board sent us somewhere that no longer names the posting (its slug/id is gone from the URL)."""
    slug = urlparse(asked).path.rstrip("/").rsplit("/", 1)[-1]
    if not slug or len(slug) < 6:
        return False
    return ats.host(asked) == ats.host(landed) and slug not in landed


def _body(page) -> str:
    try:
        return page.inner_text("body", timeout=2000)[:4000]
    except Exception as e:
        if is_closed_error(e):
            raise
        return ""


def resolve_url(session, url: str, wait: float = 4.0, timeout: float = 12.0, retry_after: float = 5.0,
                human_wait: float = 0.0, out=print):
    """Returns (destination_url or None, note). Never submits anything."""
    page = open_page(session, url, wait, human_wait, out)
    if page is None:
        return None, "captcha"
    ctx = session.ctx
    btn, captcha = wait_for_apply(page, human_wait, out)
    if captcha:
        return None, "captcha"
    if btn is None:
        # The tab stayed blank or half-built (Ryz Labs 2026-11-22: empty title, URL right, no button for 15s):
        # open the posting once more in a fresh tab before giving up.
        page = open_page(session, url, wait, human_wait, out)
        if page is None:
            return None, "captcha"
        ctx = session.ctx
        btn, captcha = wait_for_apply(page, human_wait, out)
        if captcha:
            return None, "captcha"
    if btn is None and _redirected_away(url, page.url):
        # Himalayas sends a removed posting to /jobs, LatoJobs to a category page (2026-12-08): the posting is
        # gone, not hidden behind a login. Saying "log in" here sent Brian to re-login while he already was.
        return None, f"posting removed: {ats.host(url)} redirected to {page.url[:80]}"
    if btn is None:
        shot = _snapshot(page, url)
        return None, f"no Apply button found (page title: {_title(page)[:50]!r}, url: {page.url[:80]}, screenshot: {shot})"
    href = btn.get_attribute("href", timeout=5000)
    here = ats.host(page.url)
    if href and href.startswith("http") and ats.host(href) != here:
        return href, "direct link"
    before = set(ctx.pages)
    try:
        btn.click(timeout=8000)
    except Exception as e:
        return None, f"click failed: {str(e)[:80]}"
    started = time.time()
    retried = continued = False
    target = page
    while time.time() - started < timeout:
        page.wait_for_timeout(500)
        # Only a tab this click opened counts, and only a web page: Chrome's own pages (chrome://history, a new-tab
        # page) or a tab the person opened meanwhile are not the employer's form (G2i 2026-11-23 -> chrome://history/).
        new = [p for p in ctx.pages if p not in before and not p.url.startswith(("chrome:", "chrome-", "devtools:", "edge:"))]
        if new:
            target = new[-1]
        if ats.host(target.url) not in (here, "", "about:blank"):
            break
        # The board put a "ready to apply?" window in the way: press its continue button (it submits nothing).
        if not continued and target is page:
            nxt = find_continue(page)
            if nxt is not None:
                continued = True
                try:
                    nxt.click(timeout=5000)
                except Exception:
                    pass
                continue
        # Nothing happened yet (popups and slow handlers sometimes swallow the first click): click once more.
        if not retried and not continued and time.time() - started > retry_after and target is page:
            retried = True
            try:
                btn.click(timeout=3000)
            except Exception:
                pass
    target.wait_for_timeout(1000)
    dest = target.url
    stayed = ats.host(dest) == here
    text = _body(target) if stayed else ""
    shot = _snapshot(target, url) if stayed else ""
    if target is not page:
        target.close()
    if stayed and here == "himalayas.app" and EASY_APPLY.search(text):
        # micro1 & co. take the application inside Himalayas itself: a modal "Apply to <company>" with the
        # company's screening questions. Brian IS logged in; there's just no filler for this modal yet.
        return None, f"himalayas easy apply: the form is a Himalayas modal, no filler yet (screenshot: {shot})"
    if ats.is_login(dest) or LOGIN_TEXT.search(text):
        return None, f"login wall: log in to {here} first (screenshot: {shot or '-'})"
    if stayed:
        return None, f"stayed on {here}: probably wants you logged in (screenshot: {shot})"
    return dest, "clicked"


def apply_result(conn, job_id: int, dest: str | None, note: str) -> str:
    """Record the outcome and return a one-line label.

    Only a definite answer discards a posting (an ATS with no filler, LinkedIn/Indeed).
    A human check pauses it and asks the user; any technical failure leaves it queued to retry.
    """
    if dest is None and note == "captcha":
        open_q = conn.execute("SELECT 1 FROM pending_questions WHERE job_id=? AND kind='captcha' AND answered_at IS NULL",
                              (job_id,)).fetchone()
        if not open_q:
            url = conn.execute("SELECT url FROM jobs WHERE id=?", (job_id,)).fetchone()["url"]
            db.ask_user(conn, job_id, "captcha", f"Human check blocked this posting. Open it, solve the check by hand: {url}")
        return "PAUSED (human check: solve it by hand)"
    if dest is None and note.startswith(("posting removed", "himalayas easy apply")):
        reason = "posting removed" if note.startswith("posting removed") else "unsupported ATS: himalayas easy apply"
        db.skip_job(conn, job_id, reason)
        return f"SKIPPED ({note[:70]})"
    if dest is None:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        review.log_failure(dict(row) if row else {"id": job_id}, "resolve", note)
        conn.execute("UPDATE jobs SET note=? WHERE id=?", (f"apply link not resolved: {note}", job_id))
        conn.commit()
        return f"RETRY LATER ({note})"
    if not dest.startswith(("http://", "https://")):
        conn.execute("UPDATE jobs SET note=? WHERE id=?", (f"apply link not resolved: landed on {dest[:60]}", job_id))
        conn.commit()
        return f"RETRY LATER (landed on {dest[:60]}, not a web page)"
    name = ats.detect(dest)
    dest = ats.form_url(dest, name)
    conn.execute("UPDATE jobs SET apply_url=?, ats=?, note=NULL WHERE id=?", (dest, name, job_id))
    conn.execute("UPDATE jobs SET status='queued' WHERE id=? AND status='paused'", (job_id,))
    conn.execute("UPDATE pending_questions SET answered_at=?, answer='solved' WHERE job_id=? AND kind='captcha' AND answered_at IS NULL",
                 (db.now(), job_id))
    conn.commit()
    if name in ats.FORBIDDEN:
        db.skip_job(conn, job_id, f"leads to {name}, which is never automated")
        return f"SKIPPED ({name}, never automated)"
    if name not in ats.SUPPORTED:
        db.skip_job(conn, job_id, f"unsupported ATS: {name or ats.host(dest)}")
        return f"SKIPPED (no filler yet for {name or ats.host(dest)})"
    return f"OK -> {name}"


def is_closed_error(e: Exception) -> bool:
    return isinstance(e, BrowserClosed) or "has been closed" in str(e) or "Target closed" in str(e)


def process(conn, session, jobs, human_wait: float, out=print, resolver=None) -> bool:
    """Resolve each posting. Returns False if the run stopped early (window closed or Ctrl+C); the rest stays queued."""
    resolver = resolver or resolve_url
    walls = set()
    for job in jobs:
        try:
            dest, note = resolver(session, job["url"], human_wait=human_wait, out=out)
        except KeyboardInterrupt:
            out("\nStopped with Ctrl+C. Nothing was discarded; the postings not done yet are still queued.")
            return False
        except Exception as e:
            if is_closed_error(e):
                out("\nThe browser window was closed, so the run stopped. Nothing was discarded; "
                    "the remaining postings are still queued. Run it again and leave the window open.")
                return False
            dest, note = None, f"error: {str(e)[:80]}"
        label = apply_result(conn, job["id"], dest, note)
        out(f"{label:48s} {job['title'][:40]} - {job['company']}\n      {dest or job['url']}")
        if "logged in" in note or note.startswith("login wall"):
            walls.add(ats.host(job["url"]))
    for site in sorted(walls):
        out(f"\n>>> {site} wants you logged in before it shows the Apply link. Log in once, by hand:\n"
            f"      python -m jobbot.login https://{site}\n"
            f"    then run this again.")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--board", default=None, help="only postings from this board (e.g. latojobs) — after logging in to just one")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--human-wait", type=float, default=150, help="seconds to wait for you to solve a human check (0 = don't wait)")
    ap.add_argument("--retry", action="store_true", help="re-queue postings an earlier version wrongly skipped as unresolved")
    args = ap.parse_args()
    conn = db.connect(args.db)
    if args.retry:
        n = conn.execute("UPDATE jobs SET status='queued', skip_reason=NULL, apply_url=NULL, ats=NULL "
                         "WHERE status='skipped' AND (skip_reason LIKE 'apply link not resolved%' "
                         "OR skip_reason LIKE 'unsupported ATS: accounts.%' "
                         "OR skip_reason LIKE 'unsupported ATS: login.%' OR skip_reason LIKE 'unsupported ATS: appleid.%')").rowcount
        conn.commit()
        print(f"Re-queued {n} posting(s).")
    jobs = conn.execute("SELECT id, board, title, company, url FROM jobs WHERE apply_url IS NULL AND board != 'getonbrd' AND "
                        "(? IS NULL OR board = ?) AND "
                        "(status='queued' OR (status='paused' AND id IN (SELECT job_id FROM pending_questions "
                        "WHERE kind='captcha' AND answered_at IS NULL))) ORDER BY id DESC LIMIT ?",
                        (args.board, args.board, args.limit)).fetchall()
    if not jobs:
        print("Nothing to resolve (no queued postings without an apply link).")
        return
    with sync_playwright() as p:
        session = start(p, headless=args.headless)
        try:
            process(conn, session, jobs, args.human_wait)
        finally:
            try:
                session.close()
            except BaseException:   # a Ctrl+C mid-call can leave Playwright half-closed; nothing left to save
                pass


if __name__ == "__main__":
    main()
