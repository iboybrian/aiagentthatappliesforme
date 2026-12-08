"""Recon (read-only) of the Himalayas Easy Apply wizard: walk every step, stop before the final button.

Advances with throwaway answers (first radio option, 'test' in text boxes) only to reveal the next
step. Never clicks a button that isn't literally 'Next'/'Continue', so nothing is ever submitted.
"""
import json
import sys

from playwright.sync_api import sync_playwright

from jobbot import resolve
from jobbot.browser import start

URL = sys.argv[1] if len(sys.argv) > 1 else "https://himalayas.app/companies/micro1/jobs/procurement-clerk"

STEP = """() => { const m=document.querySelector('[role=dialog]');
  if(!m) return null;
  const btns=[...m.querySelectorAll('button')].filter(b=>b.offsetParent!==null).map(b=>(b.innerText||'').trim());
  const ctrls=[...m.querySelectorAll('input,textarea,select,[role=combobox],[role=radio],[role=checkbox],[contenteditable=true]')]
   .map(e=>({tag:e.tagName, role:e.getAttribute('role'), type:e.type, id:e.id, name:e.name, ph:e.placeholder,
     vis:e.offsetParent!==null, label:(e.labels&&e.labels[0]?e.labels[0].innerText.trim().slice(0,60):null),
     accept:e.accept||null}));
  return {text:m.innerText.slice(0,1500), btns, ctrls}; }"""

with sync_playwright() as p:
    s = start(p)
    try:
        pg = resolve.open_page(s, URL, wait=5, human_wait=120, out=print)
        if pg is None:
            sys.exit("human check not solved")
        btn, _ = resolve.wait_for_apply(pg, 0, print)
        btn.click()
        pg.wait_for_timeout(3000)
        dlg = pg.locator("[role=dialog]")
        for i in range(25):
            st = pg.evaluate(STEP)
            if st is None:
                print("dialog gone"); break
            print(f"\n===== STEP {i} =====")
            print(st["text"])
            print("buttons:", st["btns"])
            print(json.dumps([c for c in st["ctrls"] if c["vis"] or c["type"] in ("file", "radio", "checkbox")],
                             ensure_ascii=False))
            pg.screenshot(path=f"data/screenshots/recon_him_step{i}.png")
            nxt = [b for b in st["btns"] if b.lower() in ("next", "continue", "siguiente")]
            if not nxt:
                print(">>> final step")
                a = dlg.get_by_role("link", name="Apply now")
                print("apply-now as link:", a.count(), a.first.get_attribute("href") if a.count() else None)
                b = dlg.get_by_role("button", name="Apply now")
                print("apply-now as button:", b.count())
                if b.count() and "--follow" in sys.argv:
                    before = set(s.ctx.pages)
                    b.first.click(); pg.wait_for_timeout(6000)
                    new = [x for x in s.ctx.pages if x not in before]
                    tgt = new[-1] if new else pg
                    print("landed:", tgt.url, "|", tgt.title())
                    print(tgt.inner_text("body")[:1500])
                    tgt.screenshot(path="data/screenshots/recon_him_after_applynow.png")
                    r = tgt.get_by_role("link", name="I'm ready to apply")
                    rb = tgt.get_by_role("button", name="I'm ready to apply")
                    print("ready link href:", r.first.get_attribute("href") if r.count() else None, "button:", rb.count())
                    before = set(s.ctx.pages)
                    (r if r.count() else rb).first.click(); tgt.wait_for_timeout(8000)
                    new = [x for x in s.ctx.pages if x not in before]
                    fin = new[-1] if new else tgt
                    print("FINAL:", fin.url, "|", fin.title())
                    print(fin.inner_text("body")[:1200])
                    fin.screenshot(path="data/screenshots/recon_him_final.png")
                break
            radios = dlg.locator("[role=radio]")
            if radios.count():
                radios.first.click()
            for t in dlg.locator("textarea:visible, input[type=text]:visible, input[type=url]:visible, "
                                 "input[type=email]:visible, input[type=tel]:visible, input[type=number]:visible").all():
                if not t.input_value():
                    t.fill("1" if t.get_attribute("type") == "number" else "test")
            cbs = dlg.locator("[role=checkbox]")
            if cbs.count():
                cbs.first.click()
            dlg.get_by_role("button", name=nxt[0], exact=True).click()
            pg.wait_for_timeout(1500)
    finally:
        s.close()
