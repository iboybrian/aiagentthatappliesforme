import time
from playwright.sync_api import sync_playwright
from jobbot.browser import start

URL = "https://www.getonbrd.com/jobs/ai-engineer-interfell-remote/applications/aafbb4d62ff7d7b10b5650fd5c93478b/edit?step=questions"

with sync_playwright() as p:
    session = start(p, headless=False)
    try:
        tab = session.open_tab(URL)
        time.sleep(3)
        page = session.attach(tab)
        html = page.eval_on_selector("textarea[name='text_area']",
            "el => { let c = el.closest('.question') || el.parentElement.parentElement; return c ? c.outerHTML : el.outerHTML; }")
        print(html[:2500])
    finally:
        session.close()
