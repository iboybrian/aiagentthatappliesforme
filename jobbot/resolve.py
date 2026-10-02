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
import time

from playwright.sync_api import sync_playwright

from jobbot import ats, db
from jobbot.browser import launch

APPLY = re.compile(r"^\s*(easy\s+|quick\s+)?apply\b|apply\s+(now|for|here|on)", re.I)


def find_apply(page):
    for role in ("link", "button"):
        loc = page.get_by_role(role, name=APPLY)
        if loc.count():
            return loc.first
    return None


def resolve_url(ctx, page, url: str, wait: float = 4.0, timeout: float = 12.0, retry_after: float = 5.0):
    """Returns (destination_url or None, note). Never submits anything."""
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(wait * 1000)
    btn = find_apply(page)
    if btn is None:
        return None, "no Apply button found"
    href = btn.get_attribute("href")
    here = ats.host(page.url)
    if href and href.startswith("http") and ats.host(href) != here:
        return href, "direct link"
    before = len(ctx.pages)
    try:
        btn.click(timeout=8000)
    except Exception as e:
        return None, f"click failed: {str(e)[:80]}"
    started = time.time()
    retried = False
    target = page
    while time.time() - started < timeout:
        page.wait_for_timeout(500)
        if len(ctx.pages) > before:
            target = ctx.pages[-1]
        if ats.host(target.url) not in (here, "", "about:blank"):
            break
        # Nothing happened yet (popups and slow handlers sometimes swallow the first click): click once more.
        if not retried and time.time() - started > retry_after and target is page:
            retried = True
            try:
                btn.click(timeout=3000)
            except Exception:
                pass
    target.wait_for_timeout(1000)
    dest = target.url
    if target is not page:
        target.close()
    if ats.host(dest) == here:
        return None, "stayed on the directory (sign-up or login wall?)"
    return dest, "clicked"


def apply_result(conn, job_id: int, dest: str | None, note: str) -> str:
    """Record the outcome and return a one-line label."""
    if dest is None:
        db.skip_job(conn, job_id, f"apply link not resolved: {note}")
        return f"SKIPPED ({note})"
    name = ats.detect(dest)
    conn.execute("UPDATE jobs SET apply_url=?, ats=? WHERE id=?", (dest, name, job_id))
    conn.commit()
    if name in ats.FORBIDDEN:
        db.skip_job(conn, job_id, f"leads to {name}, which is never automated")
        return f"SKIPPED ({name}, never automated)"
    if name not in ats.SUPPORTED:
        db.skip_job(conn, job_id, f"unsupported ATS: {name or ats.host(dest)}")
        return f"SKIPPED (no filler yet for {name or ats.host(dest)})"
    return f"OK -> {name}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/jobbot.db")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--headless", action="store_true")
    args = ap.parse_args()
    conn = db.connect(args.db)
    jobs = conn.execute("SELECT id, board, title, company, url FROM jobs WHERE status='queued' AND apply_url IS NULL "
                        "AND board != 'getonbrd' ORDER BY id LIMIT ?", (args.limit,)).fetchall()
    if not jobs:
        print("Nothing to resolve (no queued postings without an apply link).")
        return
    with sync_playwright() as p:
        ctx = launch(p, headless=args.headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for job in jobs:
            try:
                dest, note = resolve_url(ctx, page, job["url"])
            except Exception as e:
                dest, note = None, f"error: {str(e)[:80]}"
            label = apply_result(conn, job["id"], dest, note)
            print(f"{label:48s} {job['title'][:40]} - {job['company']}\n      {dest or job['url']}")
        ctx.close()


if __name__ == "__main__":
    main()
