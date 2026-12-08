import time

from jobbot.sources import ashby, companyboards as cb, greenhouse, lever

NOW = 1_800_000_000.0


def raw(**kw):
    base = {"id": "abc12345", "slug": "acme", "company": "Acme", "title": "Data Analyst", "location": "LATAM",
            "workplace": None, "url": "https://x", "apply_url": "https://x/apply", "published": NOW - 86400,
            "description": "", "salary_min": None, "salary_max": None, "salary_currency": None, "salary_period": None}
    base.update(kw)
    return base


def test_location_latam_and_nearby_kept_us_dropped():
    assert cb.eligibility(raw(location="Remote - Latin America"), NOW) is None
    assert cb.eligibility(raw(location="Guatemala City"), NOW) is None
    assert cb.eligibility(raw(location="Colombia / Mexico"), NOW) is None
    assert cb.eligibility(raw(location="Anywhere"), NOW) is None
    assert "location" in cb.eligibility(raw(location="New York, NY"), NOW)
    assert "location" in cb.eligibility(raw(location=""), NOW)


def test_not_remote_age_and_pay():
    assert "not remote" in cb.eligibility(raw(workplace="hybrid"), NOW)
    assert "not remote" in cb.eligibility(raw(location="Bogotá, Colombia (Hybrid)"), NOW)
    assert cb.eligibility(raw(published=NOW - 40 * 86400), NOW) == "older than 30 days"
    assert "below floor" in cb.eligibility(raw(salary_max=10, salary_period="hourly", salary_currency="USD"), NOW)


def test_normalize_sets_form_and_ats_so_resolve_is_skipped():
    for mod, name in ((greenhouse, "greenhouse"), (lever, "lever"), (ashby, "ashby")):
        job = mod.normalize(raw())
        assert job["board"] == name and job["ats"] == name
        assert job["apply_url"] == "https://x/apply"
        assert job["external_id"] == "acme:abc12345"


def test_fetch_yields_only_on_track_titles_and_caches(monkeypatch):
    calls = []

    def load(slug, name):
        calls.append(slug)
        yield raw(title="Senior Data Engineer")
        yield raw(title="Office Manager")

    cb._CACHE.pop("test", None)
    got = cb.fetch_all("test", {"acme": "Acme"}, load)
    again = cb.fetch_all("test", {"acme": "Acme"}, load)
    assert [r["title"] for r in got] == ["Senior Data Engineer"]
    assert again is got and calls == ["acme"]
    cb._CACHE.pop("test", None)


def test_strip_html():
    assert cb.strip_html("&lt;p&gt;Hi &amp; bye&lt;/p&gt;<br>x") .startswith("Hi & bye")
