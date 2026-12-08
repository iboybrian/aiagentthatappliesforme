import time

from jobbot.sources import getonbrd, himalayas
from jobbot.sources.common import monthly_usd
from jobbot.tracks import match_tracks

NOW = 1_800_000_000


def him(**kw):
    base = dict(guid="g", applicationLink="u", title="Data Analyst", pubDate=NOW - 86400, expiryDate=NOW + 86400 * 20,
                locationRestrictions=[], timezoneRestrictions=[], employmentType="Full Time")
    return {**base, **kw}


def gob(**kw):
    a = dict(title="Data Analyst", published_at=NOW - 86400, remote_modality="fully_remote", countries=["Remote"],
             min_salary=None, max_salary=None)
    return {"id": "x", "attributes": {**a, **kw}}


def test_himalayas_worldwide_and_latam_ok():
    assert himalayas.eligibility(him(), NOW) is None
    assert himalayas.eligibility(him(locationRestrictions=["Latin America"]), NOW) is None
    assert himalayas.eligibility(him(locationRestrictions=["Brazil", "Guatemala"]), NOW) is None


def test_himalayas_country_only_and_us_only_skipped():
    assert "location" in himalayas.eligibility(him(locationRestrictions=["United States"]), NOW)
    assert "location" in himalayas.eligibility(him(locationRestrictions=["Hungary"]), NOW)


def test_himalayas_other_latam_country_dropped():
    # 2026-12-07: Himalayas itself blocks Apply ("Location not eligible") unless Guatemala is listed,
    # so the 2026-11-24 "apply anyway to nearby LatAm" rule can't work on this board.
    assert "location" in himalayas.eligibility(him(locationRestrictions=["Brazil"]), NOW)
    assert "location" in himalayas.eligibility(him(locationRestrictions=["Mexico"]), NOW)
    assert "location" in himalayas.eligibility(him(locationRestrictions=["India"]), NOW)
    assert himalayas.eligibility(him(locationRestrictions=["Mexico", "Guatemala"]), NOW) is None
    assert himalayas.eligibility(him(locationRestrictions=["LATAM"]), NOW) is None


def test_himalayas_timezone_expiry_age_pay():
    assert "timezone" in himalayas.eligibility(him(timezoneRestrictions=[1, 2]), NOW)
    assert himalayas.eligibility(him(timezoneRestrictions=[-5]), NOW) is None
    assert himalayas.eligibility(him(expiryDate=NOW - 1), NOW) == "expired"
    assert "30 days" in himalayas.eligibility(him(pubDate=NOW - 40 * 86400), NOW)
    assert "below floor" in himalayas.eligibility(him(maxSalary=12, salaryPeriod="hourly", currency="USD"), NOW)
    assert himalayas.eligibility(him(maxSalary=40, salaryPeriod="hourly", currency="USD"), NOW) is None
    assert himalayas.eligibility(him(maxSalary=900, salaryPeriod="monthly", currency="EUR"), NOW) is None  # unknown fx: keep


def test_getonbrd_modalities():
    assert getonbrd.eligibility(gob(), NOW) is None
    assert getonbrd.eligibility(gob(remote_modality="hybrid"), NOW) == "hybrid"
    local = lambda *ids: gob(remote_modality="remote_local", location_tenants={"data": [{"id": i} for i in ids]},
                             location_regions={"data": []})
    assert getonbrd.eligibility(local("chile"), NOW) is None            # other LATAM country: kept (2026-11-24)
    assert getonbrd.eligibility(local("costa_rica"), NOW) is None
    assert "within spain" in getonbrd.eligibility(local("spain"), NOW)
    assert "no country listed" in getonbrd.eligibility(local(), NOW)
    assert getonbrd.eligibility(local("mexico", "guatemala"), NOW) is None
    region = gob(remote_modality="remote_local", location_tenants={"data": []},
                 location_regions={"data": [{"id": "central_america"}, {"id": "south_america"}]})
    assert getonbrd.eligibility(region, NOW) is None
    assert "below floor" in getonbrd.eligibility(gob(max_salary=1800), NOW)


def test_monthly_usd():
    assert monthly_usd(None, 60000, "annual", "USD") == 5000
    assert monthly_usd(None, 20, "hourly", "USD") == 3460
    assert monthly_usd(None, 20, "hourly", "EUR") is None


def test_tracks():
    assert match_tracks("Senior Demand Planner") == ["demand_planning"]
    assert "ai_automation" in match_tracks("n8n Automation Engineer")
    assert "data_analyst" in match_tracks("BI Analyst")
    assert match_tracks("Account Executive") == []


def test_tracks_read_spanish_titles_and_the_buying_track():
    # All of these were thrown away as "off-track title" before 2026-11-23.
    assert "data_analyst" in match_tracks("Analista de Datos Senior")
    assert "ai_automation" in match_tracks("Desarrollador Semi Senior · Automatizaciones e Integraciones")
    assert "demand_planning" in match_tracks("Analista de Planificación de Demanda")
    assert "data_analyst" in match_tracks("Data Quality Analyst")
    assert "buying_category" in match_tracks("Category Manager - Home & Office")
    assert "buying_category" in match_tracks("Comprador Regional")
    assert "demand_planning" in match_tracks("Global Buyer Planner")
    assert match_tracks("UX/UI Designer") == [] and match_tracks("Finance Manager") == []
    assert match_tracks("Social Media Manager") == []   # "media" must not count as the Spanish "IA"


def test_recheck_titles_requeues_on_track_postings_that_are_still_eligible(tmp_path):
    import json
    from jobbot import db, discover
    conn = db.connect(tmp_path / "t.db")
    now = time.time()
    loc = lambda *r: json.dumps({"restrictions": list(r), "tz": []})
    rows = [("1", "Analista de Datos", loc(), now - 86400),               # on-track now, eligible -> new
            ("2", "Comprador Regional", loc("United States"), now - 86400),  # on-track now, US only -> real reason
            ("3", "UX Designer", loc(), now - 86400),                      # still off-track
            ("4", "Category Manager", loc(), now - 60 * 86400)]            # on-track now, too old
    for ext, title, lr, posted in rows:
        jid = db.add_job(conn, board="himalayas", external_id=ext, url="u" + ext, title=title, location_raw=lr,
                         posted_at=str(int(posted)))
        db.skip_job(conn, jid, "off-track title")
    discover.recheck_titles(conn, out=lambda *_: None)
    got = {r["title"]: (r["status"], r["skip_reason"]) for r in conn.execute("SELECT title, status, skip_reason FROM jobs")}
    assert got["Analista de Datos"] == ("new", None)
    assert got["Comprador Regional"][1].startswith("location: United States")
    assert got["UX Designer"] == ("skipped", "off-track title")
    assert got["Category Manager"] == ("skipped", "older than 30 days")
