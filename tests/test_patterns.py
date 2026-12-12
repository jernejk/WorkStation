"""Work patterns: meetings, focus, after-hours work, replies, browser, calendar history walk."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import patterns
from saw.collect.base import Ctx, Me
from saw.collect.calendar import MAX_READS, collect_calendar
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import BrowseDay, Client, Event, Item
from saw.rules import Exclusions
from saw.state import get_state, set_state

TZ = ZoneInfo("Australia/Sydney")
ME = "me@strantheavy.example"
# A Wednesday, so the last complete week is easy to reason about.
NOW = datetime(2026, 10, 7, 21, 0, tzinfo=TZ)


def at(d: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(d, time(h, m), TZ).astimezone(timezone.utc)


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(settings, "timezone", "Australia/Sydney")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": ME, "name": "Pat Me", "given": "Pat"})
        session.commit()
        yield session


def meeting(s, id_, d, h1, h2, others=("col@strantheavy.example",), response="accepted", organiser="col@strantheavy.example", **kw):
    s.add(Event(id=id_, subject=id_, start=at(d, *h1), end=at(d, *h2), organizer_email=organiser, response=response,
                show_as=kw.pop("show_as", "busy"), attendees=[{"email": e} for e in others] + [{"email": ME}], **kw))


def test_meetings_focus_and_away(s):
    # The 1-week window ending yesterday (Tue 6 Oct) is Wed 30 Sep to Tue 6 Oct: workdays 30 Sep, 1, 2, 5, 6 Oct.
    wed = date(2026, 9, 30)
    c = Client(name="Meridian", domains=["meridian.example"], keywords=[], active=True)
    s.add(c)
    s.flush()
    meeting(s, "a", wed, (9, 0), (10, 0), others=("x@meridian.example",), client_id=c.id)
    meeting(s, "b", wed, (10, 0), (11, 0))                       # back to back with a
    meeting(s, "c", wed, (13, 0), (13, 30), response="declined")  # declined: not a meeting
    meeting(s, "d", wed, (15, 0), (15, 30), response="none")      # unanswered invite
    meeting(s, "e", wed, (19, 0), (20, 0), organiser=ME, response="organizer")  # mine, after hours
    s.add(Event(id="solo", subject="Focus", start=at(wed, 11, 0), end=at(wed, 12, 0), show_as="busy", attendees=[]))
    s.add(Event(id="leave", subject="Private appointment", start=at(date(2026, 10, 5), 0), end=at(date(2026, 10, 6), 0),
                all_day=True, show_as="oof", personal=True))
    s.add(Event(id="onsite", subject="Transport", start=at(date(2026, 10, 6), 9, 30), end=at(date(2026, 10, 6), 17, 30), show_as="oof"))
    s.commit()
    p = patterns.analyse(s, 1, now=NOW)
    k, m = p["kpis"], p["meetings"]
    assert p["period"] == {"from": "2026-09-30", "to": "2026-10-06", "weeks": 1}
    assert k["working_days"] == 4 and k["days_away"] == 1          # Monday 5 Oct off
    assert k["days_onsite"] == 1                                    # Tuesday 6 Oct at Transport: working, but no focus
    assert m["count"] == 3 and m["hours"] == 3.0 and m["unanswered_count"] == 1
    assert m["back_to_back"] == 1 and m["organised_by_me"] == 1 and m["with_external"] == 1 and m["outside_hours"] == 1
    assert m["by_client"][0] == {"name": "No client (internal, other)", "hours": 2.0}
    assert {"name": "Meridian", "hours": 1.0} in m["by_client"]
    # Wednesday 8-18: busy 9-12 (a, b, solo), 15-15:30 (d, tentative-ish). Free 8-9 (1h), 12-15 (3h), 15:30-18 (2.5h) = 6.5h.
    # Thursday and Friday are fully free: 10h each; Tuesday is onsite (not counted). 26.5h over 3 days, per 5-day week.
    assert p["focus"]["hours"] == 26.5 and k["focus_hours_per_week"] == pytest.approx(26.5 * 5 / 3, abs=0.1)
    assert k["deep_focus_blocks"] == 2 + 2


def test_messages_after_hours_and_replies(s):
    wed = date(2026, 9, 30)
    rows = [
        ("t1", "mail", at(wed, 9, 0), False), ("t1", "mail", at(wed, 9, 30), True),     # 30 min
        ("t2", "chat", at(wed, 20, 0), False), ("t2", "chat", at(wed, 20, 5), True),    # 5 min, after hours
        ("t2", "chat", at(wed, 20, 6), False), ("t2", "chat", at(wed, 20, 7), False),
        ("t2", "chat", at(date(2026, 10, 1), 9, 6), True),                             # 13 h from the first unanswered
        ("t3", "mail", at(date(2026, 10, 3), 10, 0), True),                             # Saturday, no question
    ]
    for i, (key, src, ts, mine) in enumerate(rows):
        s.add(Item(id=f"i{i}", source=src, thread_key=key, title=key, from_me=mine, ts=ts,
                   sender_email=ME if mine else "col@strantheavy.example", sender_name="Me" if mine else "Col",
                   participants=[{"email": ME}, {"email": "col@strantheavy.example"}]))
    s.commit()
    p = patterns.analyse(s, 1, now=NOW)
    assert p["messages"]["sent"] == 4 and p["messages"]["by_channel"] == {"mail": 2, "chat": 2}
    assert p["kpis"]["after_hours_share"] == 50                     # 20:05 and Saturday
    assert p["messages"]["weekend_days"] == 1 and p["messages"]["evenings"] == 1
    r = p["replies"]
    assert r["all"]["count"] == 3 and r["by_channel"]["mail"]["median_minutes"] == 30
    assert r["by_channel"]["chat"]["count"] == 2 and r["all"]["within_hour"] == 67
    assert p["heatmap"]["sent"][2][9] == 1                          # Wednesday 9am


def test_browser_kinds_and_api(s):
    s.add(BrowseDay(day=date(2026, 10, 1), domain="portal.azure.com", visits=30, seconds=600))
    s.add(BrowseDay(day=date(2026, 10, 1), domain="strantheavy.sharepoint.com", visits=10, seconds=60))
    s.commit()
    p = patterns.analyse(s, 1, now=NOW)
    assert p["browser"]["kinds"] == [{"kind": "Admin portals", "visits": 30, "share": 75},
                                     {"kind": "SharePoint and OneDrive", "visits": 10, "share": 25}]
    assert patterns.site_kind("kestrelintl.sharepoint.com") == "SharePoint and OneDrive"
    assert patterns.site_kind("example.org") == "Other"
    out = TestClient(app).get("/api/patterns?weeks=4").json()
    assert set(out["previous"]) >= {"meeting_hours_per_week", "focus_hours_per_week", "after_hours_share"}
    assert "Messages:" in patterns.summary_text(s, 1)


def test_partial_calendar_is_flagged(s):
    meeting(s, "late", date(2026, 10, 6), (9, 0), (10, 0))
    s.commit()
    p = patterns.analyse(s, 4, now=NOW)
    assert p["coverage"]["calendar_partial"] is True and p["kpis"]["calendar_days"] == 1
    assert p["kpis"]["meeting_hours_per_week"] == 5.0               # 1 h over 1 covered day, per 5-day week
    assert [w["calendar"] for w in p["weekly"]] == [False, False, False, True]


class FakeCalendar:
    def __init__(self):
        self.windows = []

    def call(self, server, tool, args):
        self.windows.append((args["startDateTime"], args["endDateTime"]))
        return {"value": []}


def test_calendar_collects_series_for_work_meetings_only(s, monkeypatch):
    monkeypatch.setattr(settings, "calendar_history_days", 0)

    class Series(FakeCalendar):
        def call(self, server, tool, args):
            assert "seriesMasterId" in args["select"]
            return {"value": [{"id": kind, "seriesMasterId": "weekly", "subject": "Planning", "sensitivity": kind,
                               "start": {"dateTime": "2026-10-07T02:00:00Z"}, "end": {"dateTime": "2026-10-07T03:00:00Z"}}
                              for kind in ("normal", "private")]}

    collect_calendar(Ctx(s=s, client=Series(), me=Me(id="u", email=ME, name="Me", given="Me"),
                         excl=Exclusions(), now=NOW.astimezone(timezone.utc)))
    s.commit()
    assert s.get(Event, "normal").series_master_id == "weekly"
    assert s.get(Event, "private").series_master_id is None


def test_upgrade_backfills_self_organised_series_once(s, monkeypatch):
    from saw import prep

    monkeypatch.setattr(settings, "calendar_history_days", 60)
    monkeypatch.setattr(settings, "llm_base_url", "")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    last = now - timedelta(days=30)
    s.add(Event(id="previous", start=last, end=last + timedelta(hours=1), subject="Monthly plan",
                organizer_email=ME, attendees=[{"email": "alex@meridian.example"}]))
    set_state(s, "calendar.history", {"until": (now - timedelta(days=60)).isoformat()})
    s.commit()

    class Monthly(FakeCalendar):
        def call(self, server, tool, args):
            page = super().call(server, tool, args)
            lo, hi = map(datetime.fromisoformat, self.windows[-1])
            for key, start in (("next", now), ("previous", last), ("one-off", last + timedelta(days=1))):
                if lo <= start < hi:
                    guest = "sam@kestrel.example" if key == "one-off" else "alex@meridian.example"
                    page["value"].append({
                        "id": key, "seriesMasterId": "monthly" if key != "one-off" else None,
                        "subject": "Monthly plan", "organizer": {"emailAddress": {"address": ME}},
                        "attendees": [{"emailAddress": {"address": guest}}],
                        "start": {"dateTime": start.isoformat()}, "end": {"dateTime": (start + timedelta(hours=1)).isoformat()},
                        "webLink": f"https://calendar.example/{key}",
                    })
            return page

    fake = Monthly()
    ctx = Ctx(s=s, client=fake, me=Me(id="u", email=ME, name="Me", given="Me"), excl=Exclusions(), now=now)
    collect_calendar(ctx)
    s.commit()
    assert s.get(Event, "previous").series_master_id == "monthly"
    brief = prep.prepare(s, "next")
    assert [brief["sources"][m["ref"]]["url"] for m in brief["brief"]["earlier"]] == ["https://calendar.example/previous"]
    fake.windows.clear()
    collect_calendar(ctx)
    assert len(fake.windows) == 1  # the one-off meeting must not restart the backfill


def test_paged_history_retries_the_unfinished_window(s, monkeypatch):
    monkeypatch.setattr(settings, "calendar_history_days", 50)
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    cursor = {"until": "2026-09-25T00:00:00Z"}
    set_state(s, "calendar.history", cursor)
    s.commit()

    class PagedHistory(FakeCalendar):
        def call(self, server, tool, args):
            page = super().call(server, tool, args)
            if len(self.windows) > 1:
                page["@odata.nextLink"] = "more"
            return page

    fake = PagedHistory()
    ctx = Ctx(s=s, client=fake, me=Me(id="u", email=ME, name="Me", given="Me"), excl=Exclusions(), now=now)
    collect_calendar(ctx)
    assert get_state(s, "calendar.history") == cursor
    assert list(ctx.failures) == ["calendar"]
    ctx.client = FakeCalendar()
    collect_calendar(ctx)
    assert ctx.client.windows[1] == fake.windows[1]
    assert get_state(s, "calendar.history") != cursor


def test_dense_calendar_history_resumes_across_runs(s, monkeypatch):
    monkeypatch.setattr(settings, "calendar_history_days", 28)
    monkeypatch.setattr(settings, "calendar_past_days", 7)
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    floor, until = now - timedelta(days=28), now - timedelta(days=7)
    covered = []

    class Dense(FakeCalendar):
        def call(self, server, tool, args):
            page = super().call(server, tool, args)
            if len(self.windows) == 1:  # rolling window
                return page
            start, end = self.windows[-1]
            lo, hi = datetime.fromisoformat(start), datetime.fromisoformat(end)
            if hi - lo > timedelta(hours=12):
                return {"value": [{"id": start, "start": {"dateTime": start}, "end": {"dateTime": end}}],
                        "@odata.nextLink": "more"}
            covered.append((lo, hi))
            return page

    for _ in range(8):
        fake = Dense()
        ctx = Ctx(s=s, client=fake, me=Me(id="u", email=ME, name="Me", given="Me"), excl=Exclusions(), now=now)
        collect_calendar(ctx)
        s.commit()
        assert len(fake.windows) <= MAX_READS + 1
        assert datetime.fromisoformat(fake.windows[1][1]) == until
        cursor = datetime.fromisoformat(get_state(s, "calendar.history")["until"])
        assert floor <= cursor < until
        if cursor == floor:
            assert not ctx.failures
            break
        assert list(ctx.failures) == ["calendar"]
        until = cursor
    assert covered[0][1] == now - timedelta(days=7) and covered[-1][0] == floor
    assert all(newer[0] == older[1] for newer, older in zip(covered, covered[1:]))


@pytest.mark.parametrize("repeated", [False, True])
def test_saturated_history_reaches_older_meetings(s, monkeypatch, repeated):
    monkeypatch.setattr(settings, "calendar_history_days", 28)
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    busy, older = now - timedelta(days=10), now - timedelta(days=23)
    link = "https://calendar.example/view?$skiptoken=second%2Bpage"

    def event(key, start):
        return {"id": key, "start": {"dateTime": start.isoformat()},
                "end": {"dateTime": (start + timedelta(minutes=10)).isoformat()}}

    class Saturated(FakeCalendar):
        def call(self, server, tool, args):
            super().call(server, tool, args)
            lo, hi = map(datetime.fromisoformat, self.windows[-1])
            if args.get("nextLink"):
                assert args["nextLink"] == link and self.windows[-1] == self.windows[-2]
                assert hi - lo < timedelta(hours=12)
                if repeated:
                    assert len(self.windows) <= MAX_READS
                    return {"value": [], "@odata.nextLink": f"{link}#{len(self.windows)}"}
                return {"value": [event("meeting500", busy)]}
            if lo <= busy < hi:
                return {"value": [event(f"meeting{i}", busy) for i in range(500)], "@odata.nextLink": link}
            return {"value": [event("older", older)] if lo <= older < hi else []}

    fake = Saturated()
    ctx = Ctx(s=s, client=fake, me=Me(id="u", email=ME, name="Me", given="Me"), excl=Exclusions(), now=now)
    collect_calendar(ctx)
    s.commit()
    assert s.get(Event, "older")
    if repeated:
        assert list(ctx.failures) == ["calendar"]
        assert datetime.fromisoformat(get_state(s, "calendar.history")["until"]) > busy
        return
    assert s.get(Event, "meeting500")
    assert s.query(Event).count() == 502 and not ctx.failures
    assert datetime.fromisoformat(get_state(s, "calendar.history")["until"]) == now - timedelta(days=28)
    fake.windows.clear()
    collect_calendar(ctx)
    assert len(fake.windows) == 1


def test_calendar_history_walks_back(s, monkeypatch):
    monkeypatch.setattr(settings, "calendar_history_days", 50)
    fake = FakeCalendar()
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    ctx = Ctx(s=s, client=fake, me=Me(id="u", email=ME, name="Me", given="Me"), excl=Exclusions(), now=now)
    collect_calendar(ctx)
    # The rolling window, then 21-day steps back from 7 days ago to 50 days ago (21 + 21 + 1).
    assert len(fake.windows) == 1 + 3
    assert get_state(s, "calendar.history")["until"].startswith("2026-08-18")
    fake.windows.clear()
    collect_calendar(ctx)
    assert len(fake.windows) == 1  # done: just the rolling window


def test_half_hour_working_hours(monkeypatch):
    """#117: 8:30 to 5:30 counts the half hours at each end."""
    tz = ZoneInfo("Australia/Sydney")
    monkeypatch.setattr(settings, "work_start_hour", 8.5)
    monkeypatch.setattr(settings, "work_end_hour", 17.5)
    monkeypatch.setattr(settings, "work_days", [0, 1, 2, 3, 4])
    start, end = patterns._work_window(date(2026, 11, 2), tz)
    assert (start.hour, start.minute, end.hour, end.minute) == (8, 30, 17, 30)
    at = lambda h, m: datetime(2026, 11, 2, h, m, tzinfo=tz)  # noqa: E731 - a Monday
    assert not patterns._in_hours(at(8, 15), tz) and patterns._in_hours(at(8, 30), tz)
    assert patterns._in_hours(at(17, 15), tz) and not patterns._in_hours(at(17, 30), tz)
    monkeypatch.setattr(settings, "work_end_hour", 24)
    assert patterns._work_window(date(2026, 11, 2), tz)[1] == datetime(2026, 11, 3, 0, 0, tzinfo=tz)
