"""Background bookings (#161): a timed event longer than 10 hours is context, like an all-day event, not a meeting."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import api.main as main
from saw import daybrief, patterns
from saw.ask import get_calendar
from saw.calendar_kind import BACKGROUND_HOURS, is_background
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.followup_rules import meetings_with
from saw.models import Event
from saw.state import set_state

ME = "pat@strantheavy.example"
SYD = ZoneInfo("Australia/Sydney")


def person(email, name=None):
    return {"email": email, "name": name or email.split("@")[0]}


def ev(start, hours, **kw):
    return Event(id=kw.pop("id", "x"), subject=kw.pop("subject", "x"), start=start, end=start + timedelta(hours=hours), **kw)


def booking(start, end, **kw):
    """The case from #161: a weekly series booked as one event running for weeks."""
    return Event(id="long", subject="M365 tenant – Weekly design sessions", start=start, end=end, show_as="busy",
                 organizer_email="sam@contoso.com", organizer_name="Sam", response="accepted",
                 attendees=[person(ME), person("sam@contoso.com", "Sam Lee")], **kw)


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(settings, "timezone", "Australia/Sydney")
    monkeypatch.setattr(settings, "llm_base_url", "")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        set_state(s, "me", {"email": ME, "given": "Pat", "name": "Pat Smith"})
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


def test_definition():
    nine = datetime(2026, 11, 3, 9, tzinfo=SYD)
    assert BACKGROUND_HOURS == 10
    assert not is_background(ev(nine, 10))                       # exactly 10 hours: still a (long) meeting
    assert is_background(ev(nine, 10 + 1 / 60))                  # a minute over
    assert is_background(ev(nine, 24 * 35))                      # five weeks
    # 11pm to 1am crosses midnight, but anything up to 10 hours stays a normal meeting.
    assert not is_background(ev(datetime(2026, 11, 3, 23, tzinfo=SYD), 2))
    assert not is_background(ev(nine, 24 * 3, all_day=True))    # all-day events are already handled as all-day
    # Naive UTC from SQLite works the same.
    assert is_background(ev(datetime(2026, 11, 3, 0), 11))


def test_today_counts(db, monkeypatch, today_clock):
    # In UTC: SQLite keeps naive datetimes and would drop the zone.
    day0 = datetime.combine(date(2026, 11, 12), time.min, main.TZ).astimezone(timezone.utc)
    now = day0 + timedelta(hours=10)
    monkeypatch.setattr(main, "_now", lambda: now.astimezone(timezone.utc))
    db.add_all([
        booking(day0 - timedelta(days=13) + timedelta(hours=9), day0 + timedelta(days=22, hours=17)),
        Event(id="m1", subject="Steering", start=day0 + timedelta(hours=11), end=day0 + timedelta(hours=12),
              organizer_email="kim@contoso.com", attendees=[person(ME), person("kim@contoso.com")]),
        Event(id="m2", subject="Design review", start=day0 + timedelta(hours=14), end=day0 + timedelta(hours=15),
              organizer_email="kim@contoso.com", attendees=[person(ME), person("kim@contoso.com")]),
        Event(id="t1", subject="Retro", start=day0 + timedelta(days=1, hours=9), end=day0 + timedelta(days=1, hours=10),
              organizer_email="kim@contoso.com", attendees=[person(ME), person("kim@contoso.com")]),
    ])
    db.commit()
    today = TestClient(main.app).get("/api/today").json()
    c = today["counts"]
    assert c["meetings"] == 2 and c["meetings_left"] == 2 and c["meeting_minutes_left"] == 120
    agenda = {e["id"]: e for e in today["agenda"]}
    assert agenda["long"]["background"] and not agenda["m1"]["background"]
    # still listed under tomorrow, with its dates, but not counted
    assert [(e["id"], e["background"]) for e in today["tomorrow"]] == [("long", True), ("t1", False)]
    assert c["tomorrow"] == 1


def test_search_marks_it(db):
    day0 = datetime(2026, 11, 2, 9, tzinfo=SYD)
    db.add_all([booking(day0, day0 + timedelta(days=30)),
                Event(id="m1", subject="Weekly design catch-up", start=day0, end=day0 + timedelta(hours=1))])
    db.commit()
    res = TestClient(main.app).get("/api/search", params={"q": "design"}).json()
    marked = {m["event"]["id"]: m["event"]["background"] for m in res["meetings"]}
    assert marked == {"long": True, "m1": False}


def test_daybrief_ignores_booking(db):
    def at(h, days=0):
        return (datetime(2026, 11, 3, h, tzinfo=SYD) + timedelta(days=days)).astimezone(timezone.utc)

    db.add_all([
        booking(at(9, days=-5), at(17, days=30)),
        Event(id="m1", subject="Contoso steering", start=at(10), end=at(11), organizer_email="kim@contoso.com",
              attendees=[person(ME), person("kim@contoso.com")]),
    ])
    db.commit()
    start = daybrief.make(db, "start", now=at(9))["facts"]
    assert [m["subject"] for m in start["meetings"]] == ["Contoso steering"]
    assert "back to back" not in start["meetings"][0]["flags"]
    wrap = daybrief.make(db, "wrap", now=at(17))["facts"]
    assert wrap["done"]["meetings"] == 1 and wrap["tomorrow_meetings"] == []


def test_patterns_leave_booking_out(db):
    wed = date(2026, 9, 30)

    def at(d, h):
        return datetime.combine(d, time(h), SYD).astimezone(timezone.utc)

    db.add_all([
        booking(at(date(2026, 9, 20), 9), at(date(2026, 10, 20), 17)),
        Event(id="m1", subject="Sync", start=at(wed, 9), end=at(wed, 10), organizer_email="col@strantheavy.example",
              response="accepted", show_as="busy", attendees=[person(ME), person("col@strantheavy.example")]),
    ])
    db.commit()
    assert not patterns.is_meeting(db.get(Event, "long"), ME)
    p = patterns.analyse(db, 1, now=datetime(2026, 10, 7, 21, tzinfo=SYD))
    assert p["meetings"]["count"] == 1 and p["meetings"]["hours"] == 1.0
    # Five 8-6 workdays, one hour in a meeting: the booking doesn't make every day busy.
    assert p["focus"]["hours"] == 49.0


def test_ask_marks_it_and_followups_skip_it(db):
    start = datetime(2026, 11, 1, 9, tzinfo=SYD).astimezone(timezone.utc)
    db.add(booking(start, start + timedelta(days=30)))
    db.commit()
    cal = get_calendar(db, "2026-11-03", "2026-11-03")
    rows = cal if isinstance(cal, list) else cal.get("events", cal)
    assert [r["background"] for r in rows] == [True]
    assert meetings_with(db, ["sam"], start - timedelta(days=1), start + timedelta(days=1)) == []
