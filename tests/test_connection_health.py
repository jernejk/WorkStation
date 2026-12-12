"""Collection that has stopped working is said out loud (GH#27): signed out of Microsoft 365, or failing another way."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-health-test.db")

from datetime import datetime, timedelta, timezone  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from saw import connection_health as ch, pipeline  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Run  # noqa: E402

NOW = datetime(2026, 12, 11, 1, 0, tzinfo=timezone.utc)
SIGNED_OUT = ("me.tools/call: connector Failed 401: {'error': {'code': 401, 'source': 'logic-apis-australiaeast.azure-apim.net', "
              "'clientRequestId': '00000000-0000-0000-0000-000000000000', 'message': 'The response is not in a JSON format.'}}")
OFFLINE = "proxy HTTP 503: Service Unavailable"


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(settings, "proxy_url", "https://demo.example/workflows/x/triggers/manual/paths/invoke")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def runs(s, *spec):
    """(minutes before NOW, status, error), oldest first."""
    for mins, status, error in spec:
        at = NOW - timedelta(minutes=mins)
        s.add(Run(status=status, requested_at=at, started_at=at, finished_at=at + timedelta(seconds=20), error=error))
    s.commit()


def test_nothing_to_say(s, monkeypatch):
    assert ch.health(s, NOW) is None  # no runs yet
    runs(s, (30, "error", SIGNED_OUT), (15, "error", SIGNED_OUT), (0, "ok", None))
    assert ch.health(s, NOW) is None  # it worked again
    monkeypatch.setattr(settings, "proxy_url", "")
    runs(s, (-1, "error", SIGNED_OUT), (-2, "error", SIGNED_OUT))
    assert ch.health(s, NOW) is None  # not set up: setup says what to do


def test_signed_out_after_two_in_a_row(s):
    runs(s, (60, "ok", None), (30, "error", SIGNED_OUT))
    assert ch.health(s, NOW) is None  # one could be a blip
    runs(s, (15, "error", SIGNED_OUT))
    h = ch.health(s, NOW)
    assert h["kind"] == "signin" and h["failed_runs"] == 2 and h["portal"] == ch.PORTAL
    from saw.state import set_state

    set_state(s, ch.TARGET, {"subscription": "00000000-0000-0000-0000-000000000001", "resource_group": "WorkStation"})
    s.commit()
    assert ch.health(s, NOW)["portal"].endswith("/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/WorkStation/overview")
    assert datetime.fromisoformat(h["since"]) == NOW - timedelta(minutes=30)
    assert datetime.fromisoformat(h["last_success"]) == NOW - timedelta(minutes=60) + timedelta(seconds=20)
    assert "401" in h["error"] and "clientRequestId" not in h["error"]


def test_other_failures_wait_for_three_and_an_hour(s):
    runs(s, (50, "ok", None), (45, "error", OFFLINE), (30, "error", OFFLINE), (15, "error", OFFLINE))
    assert ch.health(s, NOW) is None  # three, but it worked 50 minutes ago
    h = ch.health(s, NOW + timedelta(minutes=15))
    assert h["kind"] == "failing" and h["failed_runs"] == 3 and h["portal"] is None and h["error"] == OFFLINE


def test_never_worked(s):
    runs(s, (30, "error", OFFLINE), (15, "error", OFFLINE), (0, "error", OFFLINE))
    h = ch.health(s, NOW)
    assert h["kind"] == "failing" and h["last_success"] is None


def test_the_start_stays_put_however_long_it_lasts(s):
    runs(s, (60 * 72, "ok", None), *[(60 * 72 - 15 * i, "error", SIGNED_OUT) for i in range(1, 280)])
    h = ch.health(s, NOW)
    assert h["failed_runs"] == 279
    assert datetime.fromisoformat(h["since"]) == NOW - timedelta(minutes=60 * 72 - 15)


def test_tray_wording():
    assert "signing in again" in ch.notification({"kind": "signin"})[0]
    assert "isn't collecting" in ch.notification({"kind": "failing"})[0]


def test_status_says_so(s):
    from api.main import app

    runs(s, (30, "error", SIGNED_OUT), (15, "error", SIGNED_OUT))
    body = TestClient(app).get("/api/status").json()
    assert body["collection"]["kind"] == "signin"


def test_collection_distinguishes_queue_and_worker_and_names_missed_sources(s):
    from api.main import app

    api = TestClient(app)
    runs(s, (20, "partial", "teams: timeout\nmore detail\ncalendar: service unavailable\nanalysis: offline"))
    last = api.get("/api/status").json()["last_run"]
    assert last["failed_sources"] == ["Teams", "Calendar", "Analysis"]
    api.post("/api/run")
    status = api.get("/api/status").json()
    assert status["queued_run"]["trigger"] == "manual" and status["running_run"] is None
    queued = s.get(Run, status["queued_run"]["id"])
    queued.status = "running"
    queued.started_at = NOW
    s.commit()
    status = api.get("/api/status").json()
    assert status["running_run"]["id"] == queued.id and status["queued_run"] is None
    queued.status = "error"
    queued.error = SIGNED_OUT
    queued.finished_at = NOW
    s.commit()
    status = api.get("/api/status").json()
    assert status["last_run"]["sign_in_required"]
    assert not status["running_run"] and not status["queued_run"]


def test_worker_names_failed_calendar_planner_and_to_do_reads(s, monkeypatch):
    from api.main import app
    from saw.collect.base import Me
    from saw.mcp import McpError

    class Offline:
        calls = 0

        def call(self, server, tool, args):
            assert server == "calendar"
            return {"error": {"message": "Unavailable"}}

        def rest(self, server, path):
            raise McpError(f"{server} unavailable")

        def close(self):
            pass

    monkeypatch.setattr(pipeline, "McpClient", lambda url: Offline())
    monkeypatch.setattr(pipeline, "load_identity", lambda *_: Me("1", "alex@kestrel.example", "Alex", "Alex"))
    monkeypatch.setattr(pipeline, "STEPS", [("calendar", pipeline.collect_calendar), ("tasks", pipeline.collect_tasks)])
    for name in ("analyse_threads", "run_followup_rules", "run_followup_check", "suggest_topics", "reflect",
                 "refresh_copilot_usage", "refresh_azure_usage", "refresh_updates", "refresh_ai_model"):
        monkeypatch.setattr(pipeline, name, lambda *_: {})
    monkeypatch.setattr(pipeline, "scan_crimes", lambda *_: {"crimes_found": 0})
    run = Run(trigger="manual")
    s.add(run)
    s.commit()
    pipeline.run_once(run.id)
    last = TestClient(app).get("/api/status").json()["last_run"]
    assert last["status"] == "partial"
    assert set(last["failed_sources"]) == {"Calendar", "Planner", "To Do"}
