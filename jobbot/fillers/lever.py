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


# Lever's "custom pronouns" text box only appears after ticking the custom option; when the pronouns
# checkbox already carries the answer, typing there fails on a hidden input and blocks the send
# (CI&T, 2026-12-08). Drop it unless the custom option itself is being ticked.
_CUSTOM_ONLY = {"customPronounsTextField": "customPronounsOption"}


def fill(page, fields, answers):
    answers = dict(answers)
    for text_key, toggle in _CUSTOM_ONLY.items():
        tog = answers.get(toggle)
        if text_key in answers and not (tog and tog.value):
            answers.pop(text_key)
    return generic.fill(page, fields, answers)


def submit_button(page):
    """#btn-submit is the real, visible button Lever uses to submit via JS. Some postings also
    render a hidden `<button type="submit" id="hcaptchaSubmitBtn">` earlier in the DOM; matching
    on type=submit alone picks that hidden one first and `.click()` hangs waiting for it to
    become visible (seen 2026-11-25 on CI&T's posting). Prefer #btn-submit whenever it exists."""
    btn = page.locator('#btn-submit')
    if btn.count():
        return btn.first
    return page.locator('form button[type="submit"]').first
