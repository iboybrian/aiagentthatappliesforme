"""One place that decides how the bot launches its browser.

Login sessions live in a persistent profile (.browser-profile). A profile made
with installed Chrome should keep being opened with installed Chrome, so every
caller goes through launch() instead of calling Playwright directly.
"""

import os

PROFILE = ".browser-profile"
UA = None  # real Chrome already sends a normal user agent; set only for bundled Chromium


def launch(p, headless: bool = False, profile: str = PROFILE):
    """Return a persistent context. Prefers installed Chrome, falls back to bundled Chromium."""
    exe = os.environ.get("JOBBOT_CHROME_PATH")  # testing override
    if exe:
        return p.chromium.launch_persistent_context(profile, executable_path=exe, headless=headless)
    try:
        return p.chromium.launch_persistent_context(profile, channel="chrome", headless=headless)
    except Exception:
        from_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
        return p.chromium.launch_persistent_context(profile, headless=headless, user_agent=UA or from_ua)
