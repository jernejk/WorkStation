"""Cowork credits reported by the Edge extension: yours vs the group policy you draw from."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import cowork_usage
from saw.config import settings
from saw.db import Base, SessionLocal, engine

USAGE = {
    "user": {"consumed": 7724.64, "limit": -1.0},
    "policy": {"name": "Tokens Australia", "consumed": 11760.19, "limit": 585000.0},
    "as_of": "2026-10-05T04:57:03Z",
    "resetOn": "2026-11-01T00:00:00Z",
    "daily": {"2026-10-02": 701.85, "2026-10-05": 652.43},
    "tenant_id": "00000000-1111-4222-8333-444444444444",
}
CACHED = {"policy": {"consumed": 12000, "limit": 585000}, "resetOn": "2026-11-01T00:00:00.000Z", "cached_only": True}


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def test_nothing_reported_yet(s):
    out = TestClient(app).get("/api/cowork-usage").json()
    assert out == {"reported": False, "extension_latest": cowork_usage.extension_version(), "extension_folder": None}


def test_desktop_app_names_its_extension_folder(s, monkeypatch):
    monkeypatch.setenv("SAW_EXTENSION_FOLDER", r"C:\Users\me\AppData\Local\WorkStation\app\extension")
    c = TestClient(app)
    assert c.get("/api/cowork-usage").json()["extension_folder"].endswith(r"app\extension")
    assert c.post("/api/cowork-usage", json=USAGE).json()["extension_folder"].endswith(r"app\extension")


def test_flags_an_older_extension(s):
    c = TestClient(app)
    latest = cowork_usage.extension_version()
    assert latest and latest >= "1.3.0"
    assert c.post("/api/cowork-usage", json=USAGE).json()["extension_outdated"] is True  # before 1.3.0 it didn't say
    out = c.post("/api/cowork-usage", json={**USAGE, "extension_version": latest}).json()
    assert out["extension_version"] == latest and out["extension_outdated"] is False
    assert c.post("/api/cowork-usage", json={**USAGE, "extension_version": "1.2.9"}).json()["extension_outdated"] is True
    assert c.post("/api/cowork-usage", json={**USAGE, "extension_version": "99.0"}).json()["extension_outdated"] is False


def test_extension_download_is_a_loadable_zip():
    import io
    import json
    import zipfile

    r = TestClient(app).get("/api/extension.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert f'workstation-edge-extension-{cowork_usage.extension_version()}.zip' in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    manifest = json.loads(z.read("manifest.json"))
    # Everything the manifest refers to is at the top of the zip, so "Load unpacked" on the unzipped folder works.
    wanted = {manifest["background"]["service_worker"], *manifest["icons"].values()}
    wanted |= {js for cs in manifest["content_scripts"] for js in cs["js"]}
    assert wanted <= names
    assert manifest["host_permissions"] == ["http://127.0.0.1:8015/*"]


def test_usage_splits_me_and_group(s):
    out = TestClient(app).post("/api/cowork-usage", json=USAGE).json()
    assert out["group"] == {"name": "Tokens Australia", "consumed": 11760, "limit": 585000, "remaining": 573240}
    assert out["me"] == {"consumed": 7725, "limit": None}
    assert out["me_share"] == pytest.approx(65.7, abs=0.1)
    assert out["reset_date"] == "2026-11-01" and out["period_start"] == "2026-10-01"
    assert [d["credits"] for d in out["me_daily"]] == [701.85, 652.43]


def test_cached_fallback_updates_group_and_keeps_me(s):
    c = TestClient(app)
    c.post("/api/cowork-usage", json=USAGE)
    out = c.post("/api/cowork-usage", json=CACHED).json()
    assert out["group"]["consumed"] == 12000 and out["group"]["name"] == "Tokens Australia"
    assert out["me"]["consumed"] == 7725 and len(out["me_daily"]) == 2


def test_group_pace_flags_overspend(s):
    now = datetime(2026, 10, 5, tzinfo=timezone.utc)
    cowork_usage.ingest(s, {**USAGE, "policy": {"name": "x", "consumed": 300000, "limit": 585000}}, now=now)
    out = cowork_usage.summary(s, now=now)
    assert out["on_track"] is False and out["runs_out_on"] == "2026-10-08"


@pytest.mark.parametrize("bad", [
    {},
    {"policy": {"consumed": "lots", "limit": 10}},
    {"policy": {"consumed": 1, "limit": -1}},
    {"policy": {"consumed": 1, "limit": 10}, "resetOn": "soon"},
    {**USAGE, "daily": {"yesterday": 5}},
])
def test_rejects_anything_else(s, bad):
    assert TestClient(app).post("/api/cowork-usage", json=bad).status_code == 400


# ---- days worked out from my running total (Microsoft's per-day figures stopped mid-October 2026)

MS = {"2026-10-02": 701.85, "2026-10-05": 7211.04, "2026-10-08": 2859.78, "2026-10-15": 31.93}


def test_this_week_microsoft_left_out_becomes_one_block():
    # Totals as WorkStation saw them: 13 Oct (10,773) and 23 Oct (32,460); Microsoft only has 15 Oct after the 8th.
    days, unsplit = cowork_usage.my_days(MS, {"2026-10-13": 10773, "2026-10-23": 32460}, "2026-10-01")
    assert [(d["date"], d["source"]) for d in days] == [(d, "microsoft") for d in sorted(MS)]  # up to 13 Oct it adds up
    assert unsplit == [{"from": "2026-10-14", "to": "2026-10-23", "days": 9, "credits": 21655.07}]
    assert round(sum(d["credits"] for d in days) + sum(b["credits"] for b in unsplit)) == 32460


def test_one_missing_day_is_worked_out_exactly():
    days, unsplit = cowork_usage.my_days({}, {"2026-10-23": 32460, "2026-10-24": 33960}, "2026-10-01")
    assert days[-1] == {"date": "2026-10-24", "credits": 1500, "source": "worked_out"} and not unsplit[1:]
    # The first report of the period counts from 0 at the reset.
    assert unsplit == [{"from": "2026-10-01", "to": "2026-10-23", "days": 23, "credits": 32460}]


def test_microsoft_figures_win_when_they_add_up():
    days, unsplit = cowork_usage.my_days({"2026-10-24": 1500.4}, {"2026-10-23": 0, "2026-10-24": 1500}, "2026-10-01")
    assert days == [{"date": "2026-10-24", "credits": 1500.4, "source": "microsoft"}] and unsplit == []


def test_shortfall_with_every_day_present_goes_on_the_last_day():
    days, _ = cowork_usage.my_days({"2026-10-23": 100, "2026-10-24": 200}, {"2026-10-22": 0, "2026-10-24": 500}, "2026-10-22")
    assert days[-1] == {"date": "2026-10-24", "credits": 400, "source": "worked_out"}


def test_last_period_totals_are_ignored():
    days, unsplit = cowork_usage.my_days({}, {"2026-10-30": 90000, "2026-11-02": 700}, "2026-11-01")
    assert unsplit == [{"from": "2026-11-01", "to": "2026-11-02", "days": 2, "credits": 700}] and days == []


@pytest.fixture()
def sydney_time(monkeypatch):
    monkeypatch.setattr(settings, "timezone", "Australia/Sydney")


def test_reports_record_my_total_by_local_day(s, sydney_time):
    late = datetime(2026, 10, 23, 13, 30, tzinfo=timezone.utc)  # 00:30 on 24 Oct in Sydney
    cowork_usage.ingest(s, {**USAGE, "daily": {}}, now=datetime(2026, 10, 22, 21, 0, tzinfo=timezone.utc))
    cowork_usage.ingest(s, {**USAGE, "daily": {}, "user": {"consumed": 9000, "limit": -1}}, now=late)
    cowork_usage.ingest(s, CACHED, now=late)  # group-only reports don't touch my totals
    from saw.state import get_state

    assert get_state(s, cowork_usage.ME_TOTALS_KEY) == {"2026-10-23": 7725, "2026-10-24": 9000}
    out = cowork_usage.summary(s, now=late)
    assert {d["date"]: d["source"] for d in out["me_daily"]}["2026-10-24"] == "worked_out"
    assert out["me_unsplit"][0]["to"] == "2026-10-23"


def test_starts_from_the_last_total_before_totals_were_kept(s, sydney_time):
    from saw.state import get_state, set_state

    set_state(s, cowork_usage.KEY, {"group": {"name": "x", "consumed": 1, "limit": 10, "remaining": 9},
                                    "me": {"consumed": 10773, "limit": None}, "me_received_at": "2026-10-12T21:49:25+00:00"})
    s.flush()
    cowork_usage.ingest(s, {**USAGE, "daily": {}, "user": {"consumed": 32460, "limit": -1}}, now=datetime(2026, 10, 22, 21, 12, tzinfo=timezone.utc))
    assert get_state(s, cowork_usage.ME_TOTALS_KEY) == {"2026-10-13": 10773, "2026-10-23": 32460}


def test_works_from_the_current_total_before_the_next_report(s, sydney_time):
    from saw.state import set_state

    set_state(s, cowork_usage.KEY, {"group": {"name": "x", "consumed": 271625, "limit": 726000, "remaining": 454375},
                                    "me": {"consumed": 32460, "limit": None}, "reset_date": "2026-11-01",
                                    "me_received_at": "2026-10-22T21:12:30+00:00"})
    set_state(s, cowork_usage.ME_DAILY_KEY, MS)
    s.flush()
    out = cowork_usage.summary(s, now=datetime(2026, 10, 22, 22, 0, tzinfo=timezone.utc))
    assert out["me_unsplit"] == [{"from": "2026-10-01", "to": "2026-10-23", "days": 19, "credits": 21655.4}]


def test_the_extension_says_hello_and_setup_sees_it(s, monkeypatch):
    c = TestClient(app)
    monkeypatch.setattr(cowork_usage, "SET_UP", None)
    first = c.get("/api/extension").json()
    assert first["seen"] is None and first["can_set_up"] is False and first["latest"]
    assert c.post("/api/extension/set-up").status_code == 409  # only the desktop app can open Edge

    opened = []
    monkeypatch.setattr(cowork_usage, "SET_UP", lambda: opened.append(True))
    assert c.post("/api/extension/set-up").json()["can_set_up"] is True and opened == [True]

    c.post("/api/extension/hello", json={"extension_version": "1.7.0"})
    seen = c.get("/api/extension").json()["seen"]
    assert seen["version"] == "1.7.0" and seen["at"]


def test_an_older_extension_counts_once_it_reports(s):
    c = TestClient(app)
    assert c.post("/api/cowork-usage", json={**USAGE, "extension_version": "1.6.0"}).status_code == 200
    assert c.get("/api/extension").json()["seen"]["version"] == "1.6.0"
