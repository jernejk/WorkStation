"""Saved collection intervals (#239), including the actual worker scheduling boundary."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import appconfig
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import Run
from saw.state import get_state
from worker import main as worker


@pytest.fixture()
def client(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(appconfig, "ENV", {**appconfig.ENV, "collect_interval_minutes": 15})
    for field in appconfig.FIELDS:
        monkeypatch.setattr(settings, field, appconfig.ENV[field])
    monkeypatch.setattr(settings, "collect_interval_minutes", 15)
    monkeypatch.setattr(appconfig, "_last_check", 0)
    yield TestClient(app)
    Base.metadata.drop_all(engine)


@pytest.mark.parametrize("minutes", [15, 30, 60, 120, 240])
def test_save_load_and_reset_preserve_other_settings(client, minutes):
    client.put("/api/settings/app", json={"email_drafts": True})
    saved = client.put("/api/settings/app", json={"collect_interval_minutes": minutes})
    assert saved.status_code == 200
    assert saved.json()["collect_interval_minutes"] == minutes
    assert saved.json()["collect_interval_options"] == [15, 30, 60, 120, 240]
    assert saved.json()["sources"]["collect_interval_minutes"] == "saved"
    assert client.get("/api/status").json()["interval_minutes"] == minutes
    with SessionLocal() as s:
        assert get_state(s, appconfig.KEY)["email_drafts"] is True
        settings.collect_interval_minutes = 999
        appconfig.load(s)
        assert settings.collect_interval_minutes == minutes
    assert client.get("/api/settings/app").json()["collect_interval_minutes"] == minutes
    assert client.delete("/api/settings/app/collect_interval_minutes").json()["collect_interval_minutes"] == 15
    assert settings.email_drafts is True


@pytest.mark.parametrize("bad", [0, -15, 1, 45, 241, True, False, 15.5, 15.0, "30", [], {}])
def test_bad_intervals_do_not_change_the_saved_setting(client, bad):
    client.put("/api/settings/app", json={"collect_interval_minutes": 120})
    response = client.put("/api/settings/app", json={"collect_interval_minutes": bad, "email_drafts": True})
    assert response.status_code in (400, 422)
    assert settings.collect_interval_minutes == 120
    with SessionLocal() as s:
        assert get_state(s, appconfig.KEY) == {"collect_interval_minutes": 120}
        with pytest.raises(ValueError):
            appconfig.save(s, collect_interval_minutes=bad)


def test_custom_environment_default_is_kept_until_changed(client, monkeypatch):
    monkeypatch.setitem(appconfig.ENV, "collect_interval_minutes", 10)
    assert client.get("/api/settings/app").json()["collect_interval_minutes"] == 10
    client.put("/api/settings/app", json={"email_drafts": True})
    assert settings.collect_interval_minutes == 10
    client.put("/api/settings/app", json={"collect_interval_minutes": 30})
    assert settings.collect_interval_minutes == 30
    assert client.delete("/api/settings/app/collect_interval_minutes").json()["collect_interval_minutes"] == 10


def test_worker_loads_saved_interval_in_a_separate_process(client):
    assert client.put("/api/settings/app", json={"collect_interval_minutes": 240}).status_code == 200
    env = {**os.environ, "SAW_DATABASE_URL": engine.url.render_as_string(hide_password=False), "SAW_COLLECT_INTERVAL_MINUTES": "15"}
    result = subprocess.run([sys.executable, "-c", """
import json
from saw import appconfig
from saw.config import settings
from saw.db import SessionLocal
with SessionLocal() as s:
    appconfig.refresh(s, every=0)
print(json.dumps({'interval': settings.collect_interval_minutes}))
"""], env=env, capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(result.stdout) == {"interval": 240}


@pytest.mark.parametrize("minutes", [15, 30, 60, 120, 240])
@pytest.mark.parametrize("offset,due", [(-1, False), (0, True), (1, True)])
def test_worker_obeys_the_saved_boundary(client, monkeypatch, minutes, offset, due):
    now = datetime(2026, 12, 7, 1, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(worker, "datetime", Clock)
    with SessionLocal() as s:
        s.add(Run(trigger="schedule", status="ok", requested_at=now - timedelta(minutes=minutes, seconds=offset), finished_at=now))
        appconfig.save(s, collect_interval_minutes=minutes)
        s.commit()
    # This is the worker's existing cross-process refresh step before selecting the next run.
    settings.collect_interval_minutes = 999
    with SessionLocal() as s:
        appconfig.refresh(s, every=0)
    rid = worker._next_run_id()
    assert bool(rid) is due
    if due:
        with SessionLocal() as s:
            assert s.get(Run, rid).trigger == "schedule"


def test_shorter_and_longer_intervals_and_manual_run(client):
    now = datetime.now(timezone.utc)
    with SessionLocal() as s:
        s.add(Run(trigger="schedule", status="ok", requested_at=now - timedelta(minutes=20), finished_at=now))
        appconfig.save(s, collect_interval_minutes=30)
        s.commit()
    assert worker._next_run_id() is None
    with SessionLocal() as s:
        appconfig.save(s, collect_interval_minutes=15)
        s.commit()
    assert worker._next_run_id() is not None
    with SessionLocal() as s:
        s.query(Run).filter(Run.status == "requested").delete()
        appconfig.save(s, collect_interval_minutes=240)
        s.commit()
    assert worker._next_run_id() is None
    assert client.post("/api/run").status_code == 200
    rid = worker._next_run_id()
    with SessionLocal() as s:
        assert s.get(Run, rid).trigger == "manual"


@pytest.mark.parametrize("zone", [None, timezone.utc, timezone(timedelta(hours=11))])
def test_worker_normalises_both_database_timestamp_forms(zone):
    stamp = datetime(2026, 12, 7, 1, tzinfo=zone)
    assert worker._utc(stamp).tzinfo is not None
    assert worker._utc(stamp).hour == 1
    if zone is not None:
        assert worker._utc(stamp) == stamp


def test_saving_during_a_collection_does_not_cancel_or_restart_it(client, monkeypatch):
    monkeypatch.setattr(worker, "init_db", lambda: None)
    monkeypatch.setattr(worker, "seed_projects_if_empty", lambda: None)
    monkeypatch.setattr(worker.llmconfig, "refresh", lambda s: None)
    monkeypatch.setattr(worker.org, "refresh", lambda s: None)
    monkeypatch.setattr(worker.telemetry, "tick", lambda s: None)
    monkeypatch.setitem(appconfig.ENV, "proxy_url", "https://demo.logic.azure.example/")
    with SessionLocal() as s:
        request = Run(trigger="manual", status="requested")
        s.add(request)
        s.commit()
        requested_id = request.id
    calls = []

    def collect(rid):
        calls.append(rid)
        with SessionLocal() as s:
            active = s.get(Run, rid)
            active.status = "running"
            active.started_at = datetime.now(timezone.utc)
            s.commit()
        assert client.put("/api/settings/app", json={"collect_interval_minutes": 240}).status_code == 200
        with SessionLocal() as s:
            assert s.get(Run, rid).status == "running"
            assert s.query(Run).count() == 1
            active = s.get(Run, rid)
            active.status = "ok"
            active.finished_at = datetime.now(timezone.utc)
            s.commit()

    def stop_after_one_loop(_):
        raise StopIteration

    monkeypatch.setattr(worker, "run_once", collect)
    monkeypatch.setattr(worker.time, "sleep", stop_after_one_loop)
    with pytest.raises(StopIteration):
        worker.main()
    assert calls == [requested_id]
    assert settings.collect_interval_minutes == 240
    assert worker._next_run_id() is None
