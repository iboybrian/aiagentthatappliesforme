"""Recon (read-only) of the Himalayas Easy Apply modal. Never submits."""
import json
import sys

from playwright.sync_api import sync_playwright

from jobbot import resolve
from jobbot.browser import start

URL = sys.argv[1] if len(sys.argv) > 1 else "https://himalayas.app/companies/micro1/jobs/procurement-clerk"
OUT = "C:/Users/brian/AppData/Local/hermes/cache/scratch/"

JS = """() => { const m=document.querySelector('[role=dialog]')||document.body;
  return {dlg:!!document.querySelector('[role=dialog]'), text:m.innerText.slice(0,3500),
  inputs:[...m.querySelectorAll('input,textarea,select,button,[role=combobox],[role=radio],[role=checkbox]')].map(e=>({
    tag:e.tagName, role:e.getAttribute('role'), type:e.type, name:e.name, id:e.id, ph:e.placeholder, req:e.required,
    txt:(e.innerText||'').slice(0,50), vis:e.offsetParent!==null, aria:e.getAttribute('aria-label'),
    label:(e.labels&&e.labels[0]?e.labels[0].innerText.slice(0,80):null)}))}}"""

with sync_playwright() as p:
    s = start(p)
    try:
        pg = resolve.open_page(s, URL, wait=5, human_wait=120, out=print)
        if pg is None:
            sys.exit("human check not solved")
        print("title", pg.title(), pg.url)
        btn, _ = resolve.wait_for_apply(pg, 0, print)
        print("apply btn:", btn and btn.inner_text()[:40], btn and btn.get_attribute("href"))
        btn.click()
        pg.wait_for_timeout(4000)
        d = pg.evaluate(JS)
        print("dialog:", d["dlg"])
        print(d["text"])
        print(json.dumps(d["inputs"], ensure_ascii=False, indent=0)[:7000])
        pg.screenshot(path="data/screenshots/recon_himalayas_easyapply.png")
        html = pg.evaluate("()=>(document.querySelector('[role=dialog]')||document.body).outerHTML")
        open(OUT + "him_modal.html", "w", encoding="utf-8").write(html)
    finally:
        s.close()
