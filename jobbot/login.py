"""Log in to a site by hand, once, and keep the session.

    python -m jobbot.login https://www.getonbrd.com

A browser window opens. Log in yourself (the bot never types passwords or
touches OAuth buttons), then close the window. Cookies stay in .browser-profile.
"""

import sys

from playwright.sync_api import sync_playwright

from jobbot.browser import launch


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "https://www.getonbrd.com"
    with sync_playwright() as p:
        ctx = launch(p, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(url)
        print("Log in in the browser window. Close the window when you're done; the session is saved.")
        try:
            ctx.wait_for_event("close", timeout=0)
        except KeyboardInterrupt:
            pass
        try:
            ctx.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
