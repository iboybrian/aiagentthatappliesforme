"""Diagnose the postings behind the needs_review entries: load each URL and report
what is actually on screen (title, final URL, text, inputs, apply/login controls).
Read-only: nothing is filled or submitted."""
import sys
from playwright.sync_api import sync_playwright

URLS = [
    (3425, "https://jobs.lever.co/jobgether/619bf20e-3f58-45d6-be2a-f13f9ad036d9/apply"),
    (3437, "https://jobs.lever.co/jobgether/5168a8d0-e8fe-47e3-98ba-dccc32c18ac8/apply"),
    (3489, "https://jobs.lever.co/jobgether/1a429774-b962-4216-a895-0a0a9258e693/apply"),
    (3540, "https://jobs.lever.co/jobgether/76f5536d-47a0-4c30-bf6e-7361f6bedaf8/apply"),
    (3172, "https://www.latojobs.com/jobs/d7577d7f-6c56-42a1-9e68-c280ae42d7a6"),
    (3160, "https://www.latojobs.com/jobs/3a781665-ef10-47da-ba38-f919e1bf1a78"),
    (2759, "https://www.latojobs.com/jobs/6abdce5f-4d5a-48e2-988e-01149a283f0a"),
    (2216, "https://himalayas.app/companies/micro1/jobs/category-manager"),
    (3145, "https://himalayas.app/companies/micro1/jobs/procurement-clerk"),
    (3072, "https://himalayas.app/companies/turing/jobs/ml-engineer-llm-agentic-evaluations-4873887447"),
    (3017, "https://himalayas.app/companies/adoreal/jobs/automation-engineer-data"),
    (2944, "https://himalayas.app/companies/gno-solutions/jobs/senior-supply-chain-logistics-manager"),
]

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        r"C:/Users/brian/devshit/aiagentthatappliesforme/.browser-profile",
        headless=True, channel="chrome",
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
    )
    for job_id, url in URLS:
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(6000)
            title = page.title()
            final = page.url
            text = page.evaluate("() => document.body ? document.body.innerText : ''")
            inputs = page.locator("input, textarea, select").count()
            buttons = page.locator("button, [role=button], a").all_inner_texts()
            flat = " | ".join(b.strip() for b in buttons if b and b.strip())[:600]
            low = text.lower()
            flags = []
            for kw in ("sign in", "log in", "iniciar sesión", "registro", "register", "not found", "no longer",
                      "expired", "job has been", "404", "apply", "submit", "variety of locations", "which location"):
                if kw in low:
                    flags.append(kw)
            print(f"\n===== job {job_id} =====")
            print("final:", final[:200])
            print("title:", title[:200])
            print("inputs:", inputs, "| chars:", len(text))
            print("keywords found:", sorted(set(flags)))
            print("controls:", flat[:400])
            print("text:", " ".join(text.split())[:900])
        except Exception as e:
            print(f"\n===== job {job_id} ===== ERROR {type(e).__name__}: {str(e)[:300]}")
        finally:
            page.close()
    ctx.close()