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
    assert "within chile" in getonbrd.eligibility(local("chile"), NOW)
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
