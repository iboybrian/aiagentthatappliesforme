# Form reconnaissance

Dumps the structure of job application forms (fields, labels, required flags,
comboboxes, radios, selects, file inputs, shadow DOM, iframes, CAPTCHA markers,
login walls, and where "Apply" buttons point). It never submits anything.

## Setup (Windows, PowerShell)

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt
    playwright install chromium

## Public pages

    python recon\recon_forms.py --click-apply URL1 URL2 ...

## Login-walled pages (GetOnBrd, Torre)

Log in once by hand in a persistent profile, then reuse it:

    python recon\recon_forms.py --profile .browser-profile --headed --wait 30 https://www.getonbrd.com
    # log in inside the window during those 30 seconds, then:
    python recon\recon_forms.py --profile .browser-profile --click-apply <job URL>

Output: `recon/out/<slug>.json` and screenshots (git-ignored, since they can
contain your profile data). Send back the JSON files, not the screenshots, if
they show personal info.
