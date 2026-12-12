import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-today-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Client, Event, Item, Thread  # noqa: E402
from saw.state import set_state  # noqa: E402

NOW = datetime.now(timezone.utc)
ME = "me@strantheavy.example"


def person(email, name=None):
    return {"name": name or email.split("@")[0], "email": email, "response": "none", "type": "required"}


@pytest.fixture()
def client():
    # Register the API's tables before creating them, even when this module runs alone.
    from api.main import app

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        set_state(s, "me", {"email": ME, "name": "Me", "given": "Me"})
        s.add(Client(id=1, name="Kestrel", domains=["kestrel.example"], keywords=[]))
        start = NOW + timedelta(minutes=30)
        s.add_all([
            # Just me (organiser and only attendee): travel, reminders, focus time.
            Event(id="solo", subject="Book travel", start=start, end=start + timedelta(minutes=30),
                  organizer_email=ME, response="none", attendees=[person(ME)]),
            Event(id="empty", subject="Canberra?", start=start, end=start + timedelta(minutes=30),
                  organizer_email=ME, response="none", attendees=[]),
            Event(id="meet", subject="Cowork stand-up", start=start, end=start + timedelta(hours=1),
                  organizer_email="anika@strantheavy.example", response="none", attendees=[
                      person(ME), person("anika@strantheavy.example"), person("theo@strantheavy.example"), person("ravi@kestrel.example"),
                      person("x@au.tailspin.example"), person("a@microsoft.com"), person("b@microsoft.com"),
                      person("c@avepoint.com"), {"name": "Room 4", "email": None}]),
        ])
        for key, status, hours in [("a", "waiting_on_me", 2), ("b", "waiting_on_others", 3), ("c", "acknowledged", 1),
                                   ("d", "done", 1), ("e", "fyi", 5)]:
            s.add(Thread(key=key, source="mail", title=key, last_ts=NOW - timedelta(hours=hours), status=status,
                         asks=[{"text": "Review the SOW"}] if key == "a" else [],
                         my_commitments=[{"text": "Send deck"}, {"text": "Book room"}] if key == "b" else []))
            s.add(Item(id=key, source="mail", thread_key=key, title=key, sender_email="x@y.com",
                       ts=NOW - timedelta(hours=hours), participants=[]))
        s.commit()
    yield TestClient(app)
    Base.metadata.drop_all(engine)


def test_events_solo_and_organisations(client):
    today = client.get("/api/today").json()
    ev = {e["id"]: e for e in today["agenda"]}
    assert ev["solo"]["solo"] and ev["solo"]["organised_by_me"] and ev["solo"]["attendee_orgs"] == []
    assert ev["empty"]["solo"]
    m = ev["meet"]
    assert not m["solo"] and not m["organised_by_me"] and m["others_count"] == 7
    # Nothing set up: only my own domain is internal, and nobody's name is built in.
    assert m["attendee_orgs"] == [
        {"name": "Microsoft", "count": 2, "internal": False, "partner": False},
        {"name": "Avepoint", "count": 1, "internal": False, "partner": False},
        {"name": "Kestrel", "count": 1, "internal": False, "partner": False},
        {"name": "Tailspin", "count": 1, "internal": False, "partner": False},
        {"name": "Strantheavy", "count": 2, "internal": True, "partner": False},
    ]


def test_organisations_follow_my_settings(client):
    with SessionLocal() as s:
        set_state(s, "org.config", {"name": "Strant Heavy", "internal_domains": ["tailspin.example"],
                                    "partners": [{"name": "AvePoint", "domains": ["avepoint.com"]}]})
        s.commit()
    m = {e["id"]: e for e in client.get("/api/today").json()["agenda"]}["meet"]
    assert m["attendee_orgs"] == [
        {"name": "Microsoft", "count": 2, "internal": False, "partner": False},
        {"name": "Kestrel", "count": 1, "internal": False, "partner": False},
        {"name": "AvePoint", "count": 1, "internal": False, "partner": True},
        {"name": "Strant Heavy", "count": 2, "internal": True, "partner": False},
        {"name": "Tailspin", "count": 1, "internal": True, "partner": False},
    ]


def test_counts_and_acknowledged(client):
    today = client.get("/api/today").json()
    c = today["counts"]
    assert (c["needs_me"], c["waiting_on_others"], c["asks_of_me"], c["my_commitments"]) == (1, 1, 1, 2)
    assert (c["meetings"], c["meetings_left"]) == (1, 1) and 55 <= c["meeting_minutes_left"] <= 60
    # Handled conversations (done, acknowledged) drop out of the last 24 hours.
    assert {t["key"] for t in today["recent"]} == {"a", "b", "e"}

    r = client.patch("/api/threads/e", json={"status": "acknowledged"}).json()
    assert r["status"] == "acknowledged" and r["status_locked"]
    assert client.post("/api/threads/bulk", json={"keys": ["a"], "status": "acknowledged"}).json() == {"updated": 1}
    c = client.get("/api/today").json()["counts"]
    assert (c["needs_me"], c["asks_of_me"], c["recent"]) == (0, 0, 1)
    assert client.patch("/api/threads/e", json={"status": "bogus"}).status_code == 422


def test_calendar_instants_do_not_shift_with_the_host_clock():
    from api.main import _iso

    # The same stored instant before and after SQLite strips the timezone, just across local midnight.
    stored = datetime(2026, 12, 11, 14, 5)
    local = datetime(2026, 12, 12, 0, 5, tzinfo=timezone(timedelta(hours=10)))
    assert _iso(stored) == _iso(local) == "2026-12-11T14:05:00+00:00"
    assert _iso(None) is None
