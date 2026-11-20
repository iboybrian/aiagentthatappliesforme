"""Ashby application forms (jobs.ashbyhq.com/<company>/<id>/application).

Recon 2026-09-27 (recon/FINDINGS.md): client-rendered React form, no login, native file input
for the resume, plain inputs. Each question sits in an element whose class contains
"ashby-application-form-field-entry"; Yes/No questions are a pair of buttons in an element whose
class contains "yesno". The posting page only has an "Apply for this Job" tab, so if no form
is found we go to /application. A reCAPTCHA may appear after Submit: solve it in the window.
"""

from jobbot.fillers import generic

CFG = {"scope": "body", "holder": "[class*='ashby-application-form-field-entry']",
       "question": "label, legend, [class*='question-title']", "yesno": "[class*='yesno']"}


def read_fields(page):
    return generic.read(page, CFG, suffix="/application")


fill = generic.fill


def submit_button(page):
    return page.locator('button[type="submit"]:has-text("Submit"), [class*="ashby-application-form-submit-button"]').first
