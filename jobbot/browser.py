"""One place that decides how the bot launches its browser.

Login sessions live in a persistent profile (.browser-profile). A profile made
with installed Chrome should keep being opened with installed Chrome, so every
caller goes through this module instead of calling Playwright directly.

Two ways to run it:

- start(): the normal, visible mode. Starts your installed Chrome as an ordinary
  program (no automation flags) and lets the bot take control only while it has
  work to do. Cloudflare's "verify you are human" check loops forever when
  Chrome is driven by Playwright; with this mode the bot opens each page while
  disconnected and stays disconnected while you solve the check.
- launch(): Playwright's own persistent context. Used for headless runs and tests.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote

PROFILE = ".browser-profile"
UA = None  # real Chrome already sends a normal user agent; set only for bundled Chromium

# Talks to Chrome on this computer only, never through a proxy.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class BrowserClosed(Exception):
    def __init__(self, msg="Chrome window has been closed"):
        super().__init__(msg)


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


def find_chrome() -> str | None:
    exe = os.environ.get("JOBBOT_CHROME_PATH")
    if exe:
        return exe
    candidates = []
    if sys.platform == "win32":
        for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(var):
                candidates.append(Path(os.environ[var]) / "Google" / "Chrome" / "Application" / "chrome.exe")
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    for c in candidates:
        if c.exists():
            return str(c)
    for name in ("google-chrome", "google-chrome-stable", "chrome", "chromium"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Session:
    """What the bot drives. `ctx` and `page` are only valid while attached."""
    can_detach = False
    ctx = page = None

    def close(self):
        pass


class Playwright(Session):
    """Playwright launches and controls the browser the whole time."""

    def __init__(self, p, headless: bool, profile: str):
        self.ctx = launch(p, headless=headless, profile=profile)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def close(self):
        try:
            self.ctx.close()
        except Exception:
            pass


class Chrome(Session):
    """Installed Chrome started as a normal program. The bot connects only when it needs to act."""
    can_detach = True

    def __init__(self, p, exe: str, profile: str = PROFILE, headless: bool = False, extra_args=(), url: str = "about:blank"):
        self.p, self.port, self.browser = p, _free_port(), None
        args = [exe, f"--remote-debugging-port={self.port}", f"--user-data-dir={Path(profile).resolve()}",
                "--no-first-run", "--no-default-browser-check", *extra_args]
        if headless:
            args.append("--headless=new")
        self.proc = subprocess.Popen(args + [url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 20
        while True:
            try:
                self._get("/json/version")
                break
            except Exception:
                if self.proc.poll() is not None or time.time() > deadline:
                    if self.proc.poll() is None:
                        self.proc.kill()
                    raise RuntimeError("Chrome did not start. If a Chrome window that the bot opened is still open, "
                                       "close it and run again.")
                time.sleep(0.3)

    def _get(self, path: str, method: str = "GET"):
        try:
            with _LOCAL.open(urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method), timeout=5) as r:
                body = r.read()
        except Exception as e:
            if self.proc.poll() is not None:
                raise BrowserClosed() from e
            raise
        return json.loads(body) if body.strip().startswith((b"{", b"[")) else body

    def tabs(self) -> list[dict]:
        return [t for t in self._get("/json/list") if t.get("type") == "page"]

    def tab(self, tab_id: str) -> dict | None:
        return next((t for t in self.tabs() if t["id"] == tab_id), None)

    def open_tab(self, url: str) -> str:
        """Open url in a fresh tab without the bot attached, and close the bot's older tabs."""
        self.detach()
        old = self.tabs()
        new = self._get("/json/new?" + quote(url, safe=""), method="PUT")
        for t in old:
            try:
                self._get(f"/json/close/{t['id']}")
            except BrowserClosed:
                raise
            except Exception:
                pass
        # Closing is asynchronous; wait so a dying tab is never mistaken for the new one.
        gone = {t["id"] for t in old}
        deadline = time.time() + 5
        while time.time() < deadline and gone & {t["id"] for t in self.tabs()}:
            time.sleep(0.2)
        return new["id"]

    def _target_id(self, page) -> str | None:
        try:
            cdp = self.ctx.new_cdp_session(page)
            try:
                return cdp.send("Target.getTargetInfo")["targetInfo"]["targetId"]
            finally:
                cdp.detach()
        except Exception:
            return None

    def attach(self, tab_id: str | None = None):
        """Connect, and point `page` at the given tab."""
        if self.browser is None:
            try:
                self.browser = self.p.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
            except Exception as e:
                if self.proc.poll() is not None:
                    raise BrowserClosed() from e
                raise
            self.ctx = self.browser.contexts[0]
        pages = self.ctx.pages or [self.ctx.new_page()]
        match = [pg for pg in pages if tab_id and self._target_id(pg) == tab_id]
        if tab_id and not match:
            raise BrowserClosed("the posting's tab has been closed")
        self.page = match[0] if match else pages[-1]
        return self.page

    def detach(self):
        """Disconnect. Chrome and its tabs stay open; the page can no longer see the bot."""
        if self.browser is not None:
            try:
                self.browser.close()
            except Exception:
                pass
        self.browser = self.ctx = self.page = None

    def wait_closed(self):
        """Block until the person closes every Chrome window."""
        while self.proc.poll() is None:
            try:
                if not self.tabs():
                    break
            except Exception:
                pass
            time.sleep(1)

    def close(self):
        self.detach()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def start(p, headless: bool = False, profile: str = PROFILE, url: str = "about:blank") -> Session:
    """Visible runs use installed Chrome as a normal program; headless runs (or no Chrome found) use Playwright."""
    exe = None if headless or os.environ.get("JOBBOT_BROWSER") == "playwright" else find_chrome()
    if exe:
        return Chrome(p, exe, profile=profile, url=url)
    s = Playwright(p, headless, profile)
    if url != "about:blank":
        s.page.goto(url)
    return s
