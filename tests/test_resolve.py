import http.server
import threading

import pytest

from jobbot import ats, db, resolve


def test_ats_detect():
    assert ats.detect("https://job-boards.greenhouse.io/acme/jobs/1") == "greenhouse"
    assert ats.detect("https://jobs.lever.co/acme/abc/apply") == "lever"
    assert ats.detect("https://jobs.ashbyhq.com/x/1/application") == "ashby"
    assert ats.detect("https://acme.wd5.myworkdayjobs.com/en/x") == "workday"
    assert ats.detect("https://www.linkedin.com/jobs/view/1") == "linkedin"
    assert ats.detect("https://careers.example.com/job/1") is None
    assert ats.detect("https://notgreenhouse.io/x") is None


@pytest.fixture(autouse=True)
def _shots_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(resolve, "SHOTS", tmp_path / "shots")   # never litter data/screenshots from tests


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    for i in range(5):
        db.add_job(c, board="himalayas", external_id=str(i), url=f"u{i}", title=f"J{i}", company="Co")
        c.execute("UPDATE jobs SET status='queued' WHERE id=?", (i + 1,))
    c.commit()
    return c


def row(conn, i):
    return conn.execute("SELECT status, ats, apply_url, skip_reason, note FROM jobs WHERE id=?", (i,)).fetchone()


def test_apply_result_supported_unsupported_forbidden_unresolved(conn):
    assert resolve.apply_result(conn, 1, "https://jobs.lever.co/a/b/apply", "direct link").startswith("OK")
    assert row(conn, 1)["status"] == "queued" and row(conn, 1)["ats"] == "lever"
    assert "no filler" in resolve.apply_result(conn, 2, "https://acme.myworkdayjobs.com/x", "clicked")
    assert row(conn, 2)["status"] == "skipped" and "workday" in row(conn, 2)["skip_reason"]
    assert "never automated" in resolve.apply_result(conn, 3, "https://www.linkedin.com/jobs/view/9", "clicked")
    assert row(conn, 3)["status"] == "skipped"
    assert "RETRY LATER" in resolve.apply_result(conn, 4, None, "no Apply button found")
    assert row(conn, 4)["status"] == "queued" and "not resolved" in row(conn, 4)["note"] and row(conn, 4)["skip_reason"] is None
    resolve.apply_result(conn, 5, "https://careers.example.com/j", "x")
    assert "careers.example.com" in row(conn, 5)["skip_reason"]


def test_a_chrome_internal_page_is_never_taken_for_the_employer_form(conn):
    assert "RETRY LATER" in resolve.apply_result(conn, 1, "chrome://history/", "clicked")
    assert row(conn, 1)["status"] == "queued" and row(conn, 1)["apply_url"] is None


def test_captcha_pauses_and_asks_then_success_clears_it(conn):
    assert "PAUSED" in resolve.apply_result(conn, 1, None, "captcha")
    assert "PAUSED" in resolve.apply_result(conn, 1, None, "captcha")  # a second run must not add a second question
    assert conn.execute("SELECT count(*) FROM pending_questions WHERE job_id=1 AND kind='captcha'").fetchone()[0] == 1
    assert row(conn, 1)["status"] == "paused"
    assert resolve.apply_result(conn, 1, "https://jobs.lever.co/a/b/apply", "clicked").startswith("OK")
    assert row(conn, 1)["status"] == "queued"
    assert conn.execute("SELECT answered_at FROM pending_questions WHERE job_id=1").fetchone()[0]


def test_old_database_gets_note_column(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA.replace("    note TEXT,\n", ""))
    old.close()
    c = db.connect(path)
    assert "note" in {r[1] for r in c.execute("PRAGMA table_info(jobs)")}


PAGES = {
    "/direct": b'<html><body><a href="https://jobs.lever.co/acme/123/apply">Apply Now</a></body></html>',
    "/popup": b'<html><body><button onclick="window.open(\'http://127.0.0.2:{port}/dest\')">Apply for this job</button></body></html>',
    "/samehost": b'<html><body><a href="/dest" target="_blank">Apply for this job</a></body></html>',
    "/click": b'<html><body><button onclick="location.href=\'http://127.0.0.2:{port}/dest\'">Apply for this job</button></body></html>',
    "/dest": b"<html><body>the company's own form</body></html>",
    "/challenge": b"<html><head><title>Just a moment...</title></head><body><h1>Performing security verification</h1><p>Verify you are human</p></body></html>",
    "/solving": b"<html><head><title>Just a moment...</title></head><body><h1>Performing security verification</h1>"
                b"<script>setTimeout(function(){document.title='Job';document.body.innerHTML="
                b"'<a href=\\'https://jobs.lever.co/acme/1/apply\\'>Apply Now</a>';},2500)</script></body></html>",
    "/challenge-es": "<html><head><title>Un momento…</title></head><body><h1>Realizando verificación de seguridad</h1>"
                     "<p>Verifica que eres humano</p></body></html>".encode(),
    "/challenge-dom": b"<html><head><title>Job</title><script>window._cf_chl_opt={cvId:1}</script></head><body><p>Loading</p></body></html>",
    "/spanish-job": "<html><head><title>Analista de datos</title></head><body><p>Espere un momento, por favor.</p>"
                    "<a href='https://jobs.lever.co/acme/1/apply'>Apply Now</a></body></html>".encode(),
    "/modal": b'<html><head><meta charset="utf-8"></head><body><button onclick="document.getElementById(\'m\').style.display=\'block\'">Apply now</button>'
              b'<div id="m" style="display:none"><h2>Don\'t let your application get lost in the pile</h2>'
              b'<button>Generate cover letter with AI</button>'
              b'<button onclick="window.open(\'http://127.0.0.2:{port}/dest\')">I\xe2\x80\x99m ready to apply</button></div></body></html>',
    "/none": b"<html><body><p>No button here</p></body></html>",
    "/slow": b"<html><body><script>setTimeout(function(){document.title='Job';document.body.innerHTML="
             b"'<a href=\\'https://jobs.lever.co/acme/9/apply\\'>Apply Now</a>';},3000)</script></body></html>",
    "/wall": b'<html><body><button onclick="document.body.innerText=\'Sign up to apply\'">Apply</button></body></html>',
}


@pytest.fixture(scope="module")
def server():
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            body = PAGES.get(self.path)
            body = body.replace(b"{port}", str(self.server.server_port).encode()) if body else body
            self.send_response(200 if body else 404); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(body or b"")
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(params=["playwright", "chrome"])
def session(request, tmp_path, monkeypatch):
    """Every browser test runs twice: Playwright-launched, and real Chrome attached over CDP."""
    import glob
    import os
    exe = next(iter(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome")), None)
    if not exe:
        pytest.skip("sandbox chromium not available")
    monkeypatch.setenv("JOBBOT_CHROME_PATH", exe)
    from playwright.sync_api import sync_playwright
    from jobbot import browser
    with sync_playwright() as p:
        if request.param == "playwright":
            s = browser.Playwright(p, headless=True, profile=str(tmp_path / "prof"))
        else:
            root = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
            s = browser.Chrome(p, exe, profile=str(tmp_path / "prof"), headless=True, extra_args=root)
        yield s
        s.close()


def current_page(session):
    return session.page if session.page else session.attach()


def test_resolve_direct_link_without_clicking(server, session):
    dest, note = resolve.resolve_url(session, server + "/direct", wait=0.2)
    assert dest == "https://jobs.lever.co/acme/123/apply" and note == "direct link"


def test_resolve_click_follows_js_redirect_to_other_host(server, session):
    dest, note = resolve.resolve_url(session, server + "/click", wait=0.2, timeout=6, retry_after=3)
    assert dest and dest.startswith("http://127.0.0.2:") and dest.endswith("/dest") and note == "clicked", (dest, note)


def test_resolve_popup_tab_is_followed_and_closed(server, session):
    dest, note = resolve.resolve_url(session, server + "/popup", wait=0.2, timeout=8, retry_after=6)
    assert dest and dest.startswith("http://127.0.0.2:") and note == "clicked", (dest, note)
    assert len(session.ctx.pages) == 1  # the popup was closed


def test_resolve_same_host_destination_counts_as_a_wall(server, session):
    dest, note = resolve.resolve_url(session, server + "/samehost", wait=0.2, timeout=2, retry_after=1)
    assert dest is None and "stayed" in note


def test_waits_for_a_blank_page_to_render_its_apply_button(server, session):
    dest, note = resolve.resolve_url(session, server + "/slow", wait=0.2)
    assert dest == "https://jobs.lever.co/acme/9/apply" and note == "direct link"


def test_resolve_no_button_and_wall(server, session):
    dest, note = resolve.resolve_url(session, server + "/none", wait=0.2)
    assert dest is None and note.startswith("no Apply button found") and "screenshot" in note
    dest, note = resolve.resolve_url(session, server + "/wall", wait=0.2, timeout=2, retry_after=1)
    assert dest is None and note.startswith("login wall")   # the page says "Sign up to apply"


def test_challenge_is_reported_not_treated_as_missing_button(server, session):
    assert resolve.resolve_url(session, server + "/challenge", wait=0.2, human_wait=0) == (None, "captcha")
    dest, note = resolve.resolve_url(session, server + "/challenge", wait=0.2, human_wait=3, out=lambda *_: None)
    assert (dest, note) == (None, "captcha")  # nobody solved it, so it stays unresolved


def test_waits_for_a_person_to_solve_the_check(server, session):
    dest, note = resolve.resolve_url(session, server + "/solving", wait=0.2, human_wait=15, out=lambda *_: None)
    assert dest == "https://jobs.lever.co/acme/1/apply" and note == "direct link"


def test_challenge_detected_in_spanish_and_by_markup_but_not_on_normal_pages(server, session):
    page = current_page(session)
    for path in ("/challenge-es", "/challenge-dom"):
        page.goto(server + path)
        assert resolve.is_challenge(page), path
    page.goto(server + "/spanish-job")
    assert not resolve.is_challenge(page)
    assert resolve.resolve_url(session, server + "/challenge-es", wait=0.2, human_wait=0) == (None, "captcha")
    dest, _ = resolve.resolve_url(session, server + "/spanish-job", wait=0.2)
    assert dest == "https://jobs.lever.co/acme/1/apply"


def test_closed_browser_stops_the_run_without_touching_the_rest(conn):
    jobs = conn.execute("SELECT id, title, company FROM jobs ORDER BY id LIMIT 3").fetchall()
    jobs = [{"id": j["id"], "title": j["title"], "company": j["company"], "url": f"u{j['id']}"} for j in jobs]
    seen, lines = [], []

    def resolver(session, url, human_wait, out):
        seen.append(url)
        raise Exception("Page.wait_for_timeout: Target page, context or browser has been closed")

    assert resolve.process(conn, None, jobs, 0, out=lines.append, resolver=resolver) is False
    assert seen == ["u1"]  # stopped at the first job, did not try the others
    assert [r[0] for r in conn.execute("SELECT status FROM jobs ORDER BY id LIMIT 3")] == ["queued"] * 3
    assert all(r[0] is None for r in conn.execute("SELECT note FROM jobs LIMIT 3"))
    assert any("window was closed" in l for l in lines)


def test_other_errors_are_per_posting_and_never_discard(conn):
    jobs = [{"id": i, "title": f"J{i}", "company": "Co", "url": f"u{i}"} for i in (1, 2)]

    def resolver(session, url, human_wait, out):
        if url == "u1":
            raise ValueError("boom")
        return "https://jobs.lever.co/a/b/apply", "direct link"

    assert resolve.process(conn, None, jobs, 0, out=lambda *_: None, resolver=resolver) is True
    assert row(conn, 1)["status"] == "queued" and "boom" in row(conn, 1)["note"]
    assert row(conn, 2)["ats"] == "lever"


def test_real_chrome_is_disconnected_while_a_person_solves_the_check(server, session):
    if not session.can_detach:
        pytest.skip("only real Chrome can detach")
    attached_during_prompt = []
    dest, note = resolve.resolve_url(session, server + "/solving", wait=0.2, human_wait=15,
                                     out=lambda *_: attached_during_prompt.append(session.browser is not None))
    assert attached_during_prompt == [False]
    assert dest == "https://jobs.lever.co/acme/1/apply" and note == "direct link"
    assert session.page.evaluate("navigator.webdriver") is False


def test_closing_real_chrome_is_reported_as_closed(server, session):
    if not session.can_detach:
        pytest.skip("only real Chrome runs as its own program")
    session.proc.terminate()
    session.proc.wait(10)
    with pytest.raises(Exception) as e:
        resolve.resolve_url(session, server + "/direct", wait=0.2)
    assert resolve.is_closed_error(e.value)


def test_sign_in_pages_are_a_login_wall_not_an_ats():
    assert ats.is_login("https://accounts.google.com/v3/signin/identifier?x=1")
    assert ats.is_login("https://github.com/login?return_to=x")
    assert not ats.is_login("https://github.com/acme/careers")
    assert not ats.is_login("https://jobs.lever.co/acme/1/apply")


def test_login_wall_keeps_posting_and_tells_you_to_log_in(conn):
    jobs = [{"id": 1, "title": "J1", "company": "Co", "url": "https://himalayas.app/companies/co/jobs/j1"}]
    lines = []
    resolve.process(conn, None, jobs, 0, out=lines.append,
                    resolver=lambda *a, **k: (None, "login wall: log in to himalayas.app first"))
    assert row(conn, 1)["status"] == "queued"
    assert any("jobbot.login https://himalayas.app" in l for l in lines)


def test_attach_picks_the_new_tab_even_right_after_closing_old_ones(server, session):
    if not session.can_detach:
        pytest.skip("only real Chrome opens tabs from outside")
    for path in ("/none", "/direct", "/spanish-job"):
        tab = session.open_tab(server + path)
        page = session.attach(tab)
        page.wait_for_load_state("domcontentloaded")
        assert page.url.endswith(path)


def test_himalayas_ready_to_apply_window_is_passed(server, session):
    dest, note = resolve.resolve_url(session, server + "/modal", wait=0.2, timeout=8, retry_after=6)
    assert dest and dest.startswith("http://127.0.0.2:") and dest.endswith("/dest") and note == "clicked", (dest, note)


def test_breezy_form_url_points_at_apply_page():
    from jobbot import ats
    assert ats.form_url("https://urrly.breezy.hr/p/52a8-ai-engineer?utm_source=himalayas.app", "breezy") == \
        "https://urrly.breezy.hr/p/52a8-ai-engineer/apply"
    assert ats.form_url("https://x.breezy.hr/p/abc/apply", "breezy") == "https://x.breezy.hr/p/abc/apply"
    assert ats.form_url("https://job-boards.greenhouse.io/x/jobs/1?a=b", "greenhouse") == \
        "https://job-boards.greenhouse.io/x/jobs/1?a=b"


def test_redirected_away_means_posting_removed():
    from jobbot.resolve import _redirected_away
    assert _redirected_away("https://himalayas.app/companies/adoreal/jobs/automation-engineer-data?utm_source=api",
                            "https://himalayas.app/jobs")
    assert _redirected_away("https://www.latojobs.com/jobs/f39b9f3d-e52b-4bc9-b2c7-5249c00a7750",
                            "https://www.latojobs.com/categories/data-science-ai?country=Paraguay#jobs")
    assert not _redirected_away("https://himalayas.app/companies/micro1/jobs/procurement-clerk?utm_source=api",
                                "https://himalayas.app/companies/micro1/jobs/procurement-clerk")


def test_himalayas_easy_apply_modal_text():
    from jobbot.resolve import EASY_APPLY
    assert EASY_APPLY.search("Some job\nApply to micro1\nProcurement Clerk\nDuring micro1's interview")
    assert not EASY_APPLY.search("Apply now to join our team")
