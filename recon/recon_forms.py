"""Reconnaissance: dump the structure of job application forms.

For each URL, loads the page (optionally with a persistent, logged-in browser
profile), walks every frame and every open shadow root, and records:

- form fields: tag, type, name/id, label text, required, placeholder, options
- combobox / autocomplete hints (role=combobox, aria-autocomplete, list=)
- CAPTCHA markers (reCAPTCHA, hCaptcha, Turnstile, Arkose/FunCaptcha)
- login-wall hints (password inputs, OAuth buttons, "sign in" copy)
- iframes (src + origin) and whether they are cross-origin
- closed shadow roots can't be walked; hosts with no open root are listed
- "Apply" links/buttons and where they point (same site vs external ATS)

Nothing is ever submitted. Output: recon/out/<slug>.json + <slug>.png

Usage:
    python recon/recon_forms.py URL [URL ...]
    python recon/recon_forms.py --profile ./.browser-profile --headed URL
    python recon/recon_forms.py --click-apply URL   # click Apply, then re-scan
"""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

OUT = Path(__file__).parent / "out"

# Headless Chromium announces itself as "HeadlessChrome", which Cloudflare blocks outright.
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"

KNOWN_ATS = {
    "greenhouse.io": "greenhouse",
    "lever.co": "lever",
    "ashbyhq.com": "ashby",
    "workable.com": "workable",
    "recruitcrm.io": "recruitcrm",
    "teamtailor.com": "teamtailor",
    "breezy.hr": "breezy",
    "recruitee.com": "recruitee",
    "bamboohr.com": "bamboohr",
    "myworkdayjobs.com": "workday",
    "smartrecruiters.com": "smartrecruiters",
    "jazzhr.com": "jazzhr",
    "applytojob.com": "jazzhr",
    "pinpointhq.com": "pinpoint",
    "rippling.com": "rippling",
    "dover.com": "dover",
}

# Runs inside each frame. Walks the light DOM plus every open shadow root.
SCAN_JS = r"""
() => {
  const out = {fields: [], shadow_hosts_closed: [], captcha: [], login: [], apply: [], iframes: []};
  const txt = el => (el && (el.innerText || el.textContent || '') || '').trim().replace(/\s+/g, ' ').slice(0, 200);

  function labelFor(el, root) {
    if (el.id) {
      const l = root.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) return txt(l);
    }
    const wrap = el.closest('label');
    if (wrap) return txt(wrap);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) return lb.split(/\s+/).map(id => txt(root.getElementById ? root.getElementById(id) : document.getElementById(id))).join(' ');
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    // Nearest preceding text in the same container (common in React forms)
    // Stop climbing once the container holds other fields (radio siblings are fine).
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const others = [...p.querySelectorAll('input, select, textarea')].filter(x => x !== el && !(el.name && x.name === el.name));
      if (others.length) break;
      const t = txt(p.querySelector('label, legend, [class*="label" i], [class*="question" i]'));
      if (t) return t;
    }
    return '';
  }

  function walk(root, shadowPath) {
    root.querySelectorAll('input, select, textarea, [role="combobox"], [role="radiogroup"], [contenteditable="true"]').forEach(el => {
      const type = (el.getAttribute('type') || el.tagName).toLowerCase();
      if (['hidden', 'submit', 'button', 'image', 'reset'].includes(type)) return;
      const f = {
        shadow: shadowPath || null,
        tag: el.tagName.toLowerCase(),
        type,
        name: el.getAttribute('name'),
        id: el.id || null,
        label: labelFor(el, root),
        placeholder: el.getAttribute('placeholder'),
        required: el.required || el.getAttribute('aria-required') === 'true',
        role: el.getAttribute('role'),
        autocomplete_hint: el.getAttribute('aria-autocomplete') || el.getAttribute('list') || null,
        visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
      };
      if (el.tagName === 'SELECT') {
        f.options = [...el.options].slice(0, 60).map(o => o.text.trim());
        f.option_count = el.options.length;
      }
      if (type === 'radio' || type === 'checkbox') f.value = el.value;
      if (type === 'file') f.accept = el.getAttribute('accept');
      out.fields.push(f);
    });

    root.querySelectorAll('*').forEach(el => {
      if (el.shadowRoot) walk(el.shadowRoot, (shadowPath ? shadowPath + ' > ' : '') + el.tagName.toLowerCase());
      else if (el.tagName.includes('-') && customElements.get(el.tagName.toLowerCase())) {
        // Defined custom element with no open root: possibly a closed shadow root.
        out.shadow_hosts_closed.push(el.tagName.toLowerCase());
      }
    });

    root.querySelectorAll('iframe').forEach(f => out.iframes.push({src: f.src || f.getAttribute('src'), title: f.title || null, shadow: shadowPath || null}));

    const html = (root === document ? document.documentElement.outerHTML : root.innerHTML) || '';
    [['recaptcha', /g-recaptcha|recaptcha\/(api|enterprise)|grecaptcha/i],
     ['hcaptcha', /h-captcha|hcaptcha\.com/i],
     ['turnstile', /cf-turnstile|challenges\.cloudflare\.com/i],
     ['arkose', /arkoselabs|funcaptcha/i]].forEach(([n, re]) => { if (re.test(html)) out.captcha.push(n); });

    root.querySelectorAll('input[type="password"]').forEach(() => out.login.push('password_input'));
    root.querySelectorAll('a, button').forEach(el => {
      const t = txt(el);
      if (/sign in|log in|iniciar sesi|ingresa|continue with (google|linkedin)|login/i.test(t)) out.login.push(t.slice(0, 60));
      if (/^(easy |quick )?apply|postular|aplicar|apply (now|for this|here|on)/i.test(t)) {
        out.apply.push({text: t.slice(0, 80), href: el.getAttribute('href'), tag: el.tagName.toLowerCase()});
      }
    });
  }

  walk(document, '');
  out.scripts = [...document.scripts].map(s => s.src).filter(Boolean).filter(s => /captcha|turnstile|arkose/i.test(s));
  if (out.scripts.length) out.captcha.push('captcha_script');
  out.captcha = [...new Set(out.captcha)];
  out.login = [...new Set(out.login)].slice(0, 15);
  out.shadow_hosts_closed = [...new Set(out.shadow_hosts_closed)].slice(0, 30);
  return out;
}
"""


def ats_for(url):
    host = urlparse(url or "").netloc.lower()
    for dom, name in KNOWN_ATS.items():
        if host == dom or host.endswith("." + dom):
            return name
    return None


def slugify(url):
    p = urlparse(url)
    return re.sub(r"[^a-zA-Z0-9]+", "_", p.netloc + p.path).strip("_")[:120]


def scan_page(page):
    top_origin = urlparse(page.url).netloc
    frames = []
    for fr in page.frames:
        entry = {"url": fr.url, "cross_origin": urlparse(fr.url).netloc not in ("", top_origin)}
        try:
            entry.update(fr.evaluate(SCAN_JS))
        except Exception as e:  # detached or blocked frames
            entry["error"] = str(e)[:300]
        frames.append(entry)
    return frames


def summarize(url, final_url, frames):
    fields = [f for fr in frames for f in fr.get("fields", [])]
    apply_links = [a for fr in frames for a in fr.get("apply", [])]
    for a in apply_links:
        a["ats"] = ats_for(a.get("href"))
        href = a.get("href") or ""
        a["external"] = href.startswith("http") and urlparse(href).netloc != urlparse(final_url).netloc
    return {
        "input_url": url,
        "final_url": final_url,
        "ats_detected": ats_for(final_url),
        "field_count": len(fields),
        "required_count": sum(1 for f in fields if f.get("required")),
        "file_inputs": sum(1 for f in fields if f.get("type") == "file"),
        "comboboxes": sum(1 for f in fields if f.get("role") == "combobox" or f.get("autocomplete_hint")),
        "radios": sum(1 for f in fields if f.get("type") == "radio"),
        "selects": sum(1 for f in fields if f.get("tag") == "select"),
        "fields_in_shadow_dom": sum(1 for f in fields if f.get("shadow")),
        "fields_in_cross_origin_iframes": sum(len(fr.get("fields", [])) for fr in frames if fr.get("cross_origin")),
        "closed_shadow_hosts": sorted({h for fr in frames for h in fr.get("shadow_hosts_closed", [])}),
        "captcha": sorted({c for fr in frames for c in fr.get("captcha", [])}),
        "login_hints": sorted({l for fr in frames for l in fr.get("login", [])})[:15],
        "apply_links": apply_links[:10],
        "iframes": [i for fr in frames for i in fr.get("iframes", [])][:20],
    }


def snap(page, path):
    # Screenshots wait on web fonts; a blocked font CDN would hang forever.
    try:
        page.screenshot(path=str(path), full_page=True, timeout=15000)
    except Exception as e:
        print(f"   screenshot skipped: {str(e)[:80]}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--profile", help="Persistent browser profile dir (log in once with --headed, reuse after)")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--click-apply", action="store_true", help="Click the first same-site Apply button and re-scan")
    ap.add_argument("--wait", type=float, default=4.0, help="Seconds to wait after load for SPA rendering")
    ap.add_argument("--executable", help="Chromium executable path override")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        launch = {"headless": not args.headed}
        if args.executable:
            launch["executable_path"] = args.executable
        if args.profile:
            ctx = p.chromium.launch_persistent_context(args.profile, user_agent=UA, **launch)
        else:
            ctx = p.chromium.launch(**launch).new_context(user_agent=UA)
        page = ctx.new_page()

        for url in args.urls:
            slug = slugify(url)
            print(f"-> {url}", file=sys.stderr)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(args.wait * 1000)
                frames = scan_page(page)
                report = {"before_apply": summarize(url, page.url, frames), "frames": frames}

                if args.click_apply:
                    btn = page.get_by_role("button", name=re.compile(r"apply|postular|aplicar", re.I)).first
                    if not btn.count():
                        btn = page.get_by_role("link", name=re.compile(r"apply|postular|aplicar", re.I)).first
                    if btn.count():
                        n_pages = len(ctx.pages)
                        try:
                            btn.click(timeout=5000)
                        except Exception as e:
                            report["click_error"] = str(e)[:300]
                        page.wait_for_timeout(1500)
                        target = ctx.pages[-1] if len(ctx.pages) > n_pages else page
                        target.wait_for_load_state("domcontentloaded")
                        target.wait_for_timeout(args.wait * 1000)
                        frames2 = scan_page(target)
                        report["after_apply"] = summarize(url, target.url, frames2)
                        report["frames_after_apply"] = frames2
                        snap(target, OUT / f"{slug}_after_apply.png")

                snap(page, OUT / f"{slug}.png")
            except Exception as e:
                report = {"input_url": url, "error": str(e)[:500]}

            (OUT / f"{slug}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
            print(json.dumps(report.get("after_apply") or report.get("before_apply") or report, indent=2, ensure_ascii=False))
        ctx.close()


if __name__ == "__main__":
    main()
