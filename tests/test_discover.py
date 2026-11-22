"""discover: how each board is paged, and that a failing page does not throw away the ones before it."""
from jobbot import db, discover
from jobbot.sources import himalayas


def test_himalayas_pages_with_page_not_offset(monkeypatch):
    urls = []

    def fake(url, **kw):
        urls.append(url)
        n = 20 if "page=3" not in url else 5
        return {"jobs": [{"guid": f"{url}-{i}"} for i in range(n)]}

    monkeypatch.setattr(himalayas, "get_json", fake)
    got = list(himalayas.fetch("data analyst", pages=5))
    assert len(got) == 45                               # stops at the short page
    assert [u.split("&")[-1] for u in urls] == ["page=1", "page=2", "page=3"]
    assert not any("offset" in u for u in urls)         # the API ignores offset and repeats page 1


class Fake:
    @staticmethod
    def fetch(query, pages=2):
        yield {"id": "1", "title": "Data Analyst"}
        yield {"id": "2", "title": "BI Analyst"}
        raise RuntimeError("HTTP Error 429: Too Many Requests")

    normalize = staticmethod(lambda raw: dict(board="fake", external_id=raw["id"], url="u" + raw["id"], title=raw["title"]))
    track_text = staticmethod(lambda raw: [raw["title"]])
    eligibility = staticmethod(lambda raw: None)


def test_a_failing_page_keeps_the_postings_already_fetched(tmp_path, monkeypatch):
    monkeypatch.setattr(discover, "SOURCES", {"fake": Fake})
    conn = db.connect(tmp_path / "t.db")
    lines = []
    summary = discover.run(conn, ["fake"], ["data analyst"], out=lines.append)
    assert summary["fake"][0]["new_candidates"] == 2
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2
    assert any("stopped after 2 postings" in l for l in lines)


def test_get_json_waits_as_asked_and_retries_on_429(monkeypatch):
    import urllib.error

    from jobbot.sources import common
    calls, sleeps = [], []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *a): return b'{"ok": 1}'

    def fake_urlopen(req, timeout=0):
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.HTTPError("u", 429, "Too Many Requests", {"Retry-After": "7"}, None)
        return Resp()

    monkeypatch.setattr(common.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(common.time, "sleep", sleeps.append)
    assert common.get_json("http://x") == {"ok": 1}
    assert sleeps[:2] == [7.0, 7.0]                       # honors Retry-After instead of giving up after 3 tries
