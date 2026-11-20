"""Greenhouse application forms (job-boards.greenhouse.io/<company>/jobs/<id>).

Recon 2026-09-27 (recon/FINDINGS.md): a plain page with the form on it, no login. Text
inputs have <label for>; every "Select..." is a combobox widget, not a <select>, so
jobbot.fillers.generic opens each one to read its options and clicks the option to answer.
The upload box has Dropbox / Google Drive / paste buttons next to it; those are buttons,
not inputs, so they are never read and never touched: the native file input is used.
The EEO block is just more comboboxes; jobbot.answers leaves them blank or asks you.
"Submit application" sends. A reCAPTCHA may appear after the click: solve it in the window.
"""

from jobbot.fillers import generic

CFG = {"scope": "form", "holder": "fieldset, [role=group], [role=radiogroup]", "question": "legend"}


def read_fields(page):
    return generic.read(page, CFG)


fill = generic.fill


def submit_button(page):
    return page.locator('form button[type="submit"]:has-text("Submit"), form input[type="submit"]').first
