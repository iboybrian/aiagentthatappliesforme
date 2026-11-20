"""Lever application forms (jobs.lever.co/<company>/<id>/apply).

Recon 2026-09-27 (recon/FINDINGS.md): no login, native <select>s, no visible captcha until
Submit is pressed (then an hCaptcha may show: solve it in the window). Every question is an
<li class="application-question"> with its text in .application-label; the required star is
the "✱" glyph. Standard fields are named name, email, phone, org, urls[...], comments and
resume; custom questions are cards[<id>][fieldN]; the EEO block is eeo[...] selects.
The posting page itself only has an "Apply" link, so if no form is found we go to /apply.
"""

from jobbot.fillers import generic

CFG = {"scope": "form", "holder": ".application-question", "question": ".application-label"}


def read_fields(page):
    return generic.read(page, CFG, suffix="/apply")


fill = generic.fill


def submit_button(page):
    return page.locator('#btn-submit, form button[type="submit"]').first
