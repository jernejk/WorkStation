"""Schedule (#11): reminders, suggested dates, free slots, colleagues' availability, and blocks on my own calendar."""

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-schedule-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import appconfig, availability, schedule  # noqa: E402  (appconfig first: it keeps the defaults)
from saw.actions import ActionLog  # noqa: E402
from saw.analyse import _apply  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup, sync_threads  # noqa: E402
from saw.mcp import McpError, McpToolError  # noqa: E402
from saw.models import Event, Item, Thread  # noqa: E402
from saw.schedule import ScheduledItem  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402
from saw.text import aware  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 7, 23, 0, tzinfo=UTC)  # Tue 8 Dec 2026, 9:00 AM in Brisbane (UTC+10, no daylight saving)
ME = {"email": "pat@strantheavy.example", "name": "Pat Lee", "given": "Pat"}
PAT = {"name": "Pat Lee", "email": ME["email"]}
PRIYA = {"name": "Priya Nandakumar", "email": "priya@kestrel.example"}
TOM = {"name": "Reyes, Tom", "email": "tom@strantheavy.example"}
MEI = {"name": "Mei Lin", "email": "mei@strantheavy.example"}
HANNAH = {"name": "Hannah Okafor", "email": "hannah@northwind.example"}


def bne(day: int, hour: int, minute: int = 0, month: int = 12, year: int = 2026) -> datetime:
    """A Brisbane wall-clock time, as UTC."""
    return datetime(year, month, day, hour, minute, tzinfo=UTC) - timedelta(hours=10)


@pytest.fixture()
def s(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    for k, v in {"timezone": "Australia/Brisbane", "work_start_hour": 8, "work_end_hour": 18, "work_days": [0, 1, 2, 3, 4],
                 "internal_domains": ["strantheavy.example"], "partners": [], "proxy_url": "",
                 "schedule_suggested_dates": True, "schedule_time_estimates": True, "schedule_reminder_time": "09:00",
                 "schedule_calendar_blocks": False, "schedule_other_availability": True,
                 "schedule_block_title_detail": False, "schedule_block_details": False, "schedule_block_minutes": 30,
                 "schedule_block_horizon_days": 14, "calendar_future_days": 14}.items():
        monkeypatch.setattr(settings, k, v)
    availability.clear()
    with SessionLocal() as s:
        set_state(s, "me", ME)
        said = datetime(2026, 12, 8, 4, 5, tzinfo=UTC)  # Tue 8 Dec, 2:05 PM in Brisbane
        coffee = Thread(key="chat:coffee", source="chat", title="Priya Nandakumar", last_ts=said, status="waiting_on_me",
                        participants=[PRIYA, PAT], item_count=1)
        s.add(coffee)
        msg = Item(id="chat:m1", source="chat", thread_key="chat:coffee", title="Priya Nandakumar", from_me=False,
                   sender_name="Priya Nandakumar", sender_email=PRIYA["email"], participants=[PRIYA, PAT], ts=said,
                   body="Lovely to see you! Let’s grab a coffee in Brisbane after the holidays.")
        s.add(msg)
        _apply(coffee, {"status": "waiting_on_me", "summary": "Coffee after the holidays.", "asks_of_me": [],
                        "follow_up": {"action": "Get in touch with Priya to arrange coffee", "msg": "m1",
                                      "when": "after the holidays", "quote": "Let's grab a coffee in Brisbane after the holidays"}},
               [msg])
        plan = Thread(key="mail:plan", source="mail", title="Migration plan", last_ts=NOW, status="waiting_on_me",
                      participants=[TOM, MEI, HANNAH, PAT], analysed_at=NOW,
                      asks=[{"text": "Go through the migration plan with Tom", "from": "Tom Reyes", "due": "2026-12-11",
                             "minutes": 60, "focus": True}])
        s.add(plan)
        s.flush()
        sync_threads(s, [plan], NOW)
        s.add_all([
            Event(id="busy-tue", subject="Workshop", start=bne(8, 9, 30), end=bne(8, 18), show_as="busy", response="accepted"),
            Event(id="busy-wed", subject="Steering", start=bne(9, 11), end=bne(9, 12), show_as="busy", response="organizer"),
            Event(id="declined", subject="Optional", start=bne(9, 8), end=bne(9, 9), show_as="busy", response="declined"),
            Event(id="free", subject="Lunch reminder", start=bne(9, 13), end=bne(9, 14), show_as="free"),
        ])
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


def plan_item(s) -> Followup:
    return s.query(Followup).filter(Followup.thread_key == "mail:plan").one()


# --- suggestions ---------------------------------------------------------------------------------------------------


def test_the_coffee_chat_suggests_my_first_working_day_after_new_year(s):
    t = s.get(Thread, "chat:coffee")
    assert t.follow_up["when"] == "after the holidays" and t.follow_up["who"] == "Priya Nandakumar"
    got = schedule.suggestion(s, t, NOW)
    assert got["basis"] == "cue" and got["day"] == "2027-01-04" and got["assumed"] and "New Year" in got["why"]
    assert datetime.fromisoformat(got["at"]).astimezone(UTC) == bne(4, 9, month=1, year=2027)  # 9:00 AM Brisbane
    assert "grab a coffee" in got["quote"]


def test_an_items_due_date_is_the_fallback_and_suggestions_can_be_turned_off(s, monkeypatch):
    got = schedule.suggestion(s, s.get(Thread, "mail:plan"), NOW)
    assert got["basis"] == "due" and got["day"] == "2026-12-11" and got["item"].startswith("Go through")
    monkeypatch.setattr(settings, "schedule_suggested_dates", False)
    assert schedule.suggestion(s, s.get(Thread, "chat:coffee"), NOW) is None


def test_presets_are_my_next_working_day_and_next_monday(s):
    keys = {p["key"]: datetime.fromisoformat(p["at"]).astimezone(UTC) for p in schedule.presets(NOW)}
    assert keys == {"tomorrow": bne(9, 9), "next_week": bne(14, 9)}


# --- reminders -----------------------------------------------------------------------------------------------------


def test_pick_sunday_3_january_at_9_in_brisbane(s):
    when = datetime(2027, 1, 3, 9, 0, tzinfo=schedule.zone())
    r = schedule.remind(s, "chat:coffee", when, "Australia/Brisbane", "manual", now=NOW)
    s.commit()
    assert r.kind == "remind" and r.state == "pending" and r.source == "manual" and r.tz == "Australia/Brisbane"
    assert r.start_at.replace(tzinfo=UTC) == datetime(2027, 1, 2, 23, 0, tzinfo=UTC)
    assert r.title == "Priya Nandakumar" and r.note is None
    # Moving it keeps one reminder.
    again = schedule.remind(s, "chat:coffee", when + timedelta(days=1), None, "suggested", "Arrange coffee", now=NOW)
    assert again.id == r.id and s.query(schedule.ScheduledItem).count() == 1 and again.note == "Arrange coffee"


def test_a_reminder_fires_once_even_with_two_ticks(s):
    r = schedule.remind(s, "chat:coffee", NOW + timedelta(minutes=5), None, now=NOW)
    s.commit()
    assert schedule.claim_due(s, NOW) == []
    later = NOW + timedelta(minutes=6)
    with SessionLocal() as other:
        first = schedule.claim_due(s, later)
        s.commit()  # (SQLite takes one writer at a time; on Postgres the second update waits, then finds it claimed)
        second = schedule.claim_due(other, later)
        other.commit()
    assert [x.id for x in first] == [r.id] and second == []
    s.expire_all()
    assert [x.id for x in schedule.due_now(s, later)] == [r.id]  # stays in Due now until I act on it
    assert schedule.claim_due(s, later + timedelta(hours=1)) == []


def test_reminders_missed_while_off_come_as_one_summary(s):
    for key, minutes in (("chat:coffee", 1), ("mail:plan", 2)):
        schedule.remind(s, key, NOW + timedelta(minutes=minutes), None, now=NOW)
    s.commit()
    claimed = schedule.claim_due(s, NOW + timedelta(days=1))
    title, body = schedule.notification(claimed, NOW + timedelta(days=1))
    assert title == "2 reminders came due while WorkStation was off" and "Due now" in body


def test_later_done_and_cancel(s):
    r = schedule.remind(s, "chat:coffee", NOW + timedelta(minutes=1), None, now=NOW)
    schedule.claim_due(s, NOW + timedelta(minutes=2))
    s.commit()
    s.refresh(r)
    schedule.later(s, r, NOW + timedelta(hours=2), NOW + timedelta(minutes=2))
    assert r.notified_at is None and r.state == "pending"
    schedule.finish(s, r, NOW)
    assert r.state == "done"
    with pytest.raises(schedule.ScheduleError):
        schedule.cancel(s, r, NOW)
    with pytest.raises(schedule.ScheduleError):
        schedule.remind(s, "chat:coffee", NOW - timedelta(hours=1), None, now=NOW)  # passed


# --- slots and availability ----------------------------------------------------------------------------------------


def test_three_free_slots_in_my_working_hours_before_its_due(s):
    found = schedule.find_slots(s, 60, NOW, datetime(2026, 12, 11).date())
    starts = [datetime.fromisoformat(x["start"]).astimezone(UTC) for x in found]
    # Tuesday is busy from 9:30; Wednesday from 8:00 (the declined meeting doesn't count); at most two a day.
    assert starts == [bne(9, 8), bne(9, 12, 15), bne(10, 8)]
    reasons = [x["reason"]["kind"] for x in found]
    assert reasons == ["first_thing", "after", "first_thing"]


def test_slots_keep_clear_of_meetings_and_stop_at_the_due_day(s):
    found = schedule.find_slots(s, 120, NOW, datetime(2026, 12, 9).date())
    for x in found:
        a, b = datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["end"])
        assert not (a < bne(9, 12, 5) and b > bne(9, 10, 55))  # 5 minutes either side of 11:00-12:00
        assert b <= bne(10, 0)
    assert len(found) == 2


def view(start: datetime, busy: list[tuple[datetime, datetime]], days: int = 5) -> str:
    out = []
    for i in range(days * 96):
        t = start + timedelta(minutes=15 * i)
        out.append("2" if any(a <= t < b for a, b in busy) else "0")
    return "".join(out)


class FakeCalendar:
    def __init__(self, tom_busy=(), attendees=None, taken=False, create_error=None, event=None, schedule_error=False):
        self.calls, self.tom_busy, self.attendees, self.taken = [], list(tom_busy), attendees or [], taken
        self.create_error, self.event, self.schedule_error = create_error, event, schedule_error

    def free_busy(self, emails, start, end, interval):
        self.calls.append(("free_busy", emails))
        if self.schedule_error:
            raise McpError("calendar: the connector has no getSchedule tool")
        begin = datetime.fromisoformat(start.replace("Z", "+00:00"))
        rows = []
        for e in emails:
            if e == TOM["email"]:
                rows.append({"scheduleId": e, "availabilityView": view(begin, self.tom_busy),
                             "scheduleItems": [{"subject": "Secret project", "status": "busy"}],
                             "workingHours": {"daysOfWeek": ["monday", "tuesday", "wednesday", "thursday", "friday"],
                                              "startTime": "08:00:00.0000000", "endTime": "17:00:00.0000000",
                                              "timeZone": {"name": "E. Australia Standard Time"}}})
            else:
                rows.append({"scheduleId": e, "availabilityView": "", "error": {"message": "not shared"}})
        return {"value": rows}

    def call(self, server, tool, args):
        self.calls.append(("call", tool, args))
        assert tool == "ListCalendarView"
        if self.taken:
            return {"value": [{"id": "x", "showAs": "busy", "start": {"dateTime": args["startDateTime"].rstrip("Z")},
                               "end": {"dateTime": args["endDateTime"].rstrip("Z")}}]}
        return {"value": []}

    def block_event(self, subject, start, end, body_html="", transaction_id=None):
        self.calls.append(("block_event", subject, start, end, body_html, transaction_id))
        if self.create_error:
            raise McpToolError(self.create_error)  # the tool's own answer: it didn't book
        self.event = {"id": "evt-1", "webLink": "https://outlook.office.com/calendar/item/evt-1", "subject": subject,
                      "start": {"dateTime": start.rstrip("Z"), "timeZone": "UTC"},
                      "end": {"dateTime": end.rstrip("Z"), "timeZone": "UTC"}, "attendees": self.attendees,
                      "isOnlineMeeting": False, "type": "singleInstance", "recurrence": None}
        return self.event

    def get_event(self, event_id):
        self.calls.append(("get_event", event_id))
        if self.event is None:
            raise McpToolError("calendar.getEvent: ErrorItemNotFound")  # the tool's own "it isn't there"
        return self.event

    def unblock_event(self, event_id):
        self.calls.append(("unblock_event", event_id))
        self.event = None

    def block_dedupes(self):
        return True

    def close(self):
        pass


def test_a_colleagues_free_busy_ranks_the_slots_and_nothing_else_is_kept(s):
    cal = FakeCalendar(tom_busy=[(bne(9, 8), bne(9, 9))])
    out = schedule.slots(s, cal, "mail:plan", 60, [TOM["email"], HANNAH["email"], MEI["email"]], None, NOW)
    assert out["availability"] == "ok"
    assert out["checked"] == [TOM["email"], MEI["email"]]  # Hannah is at another organisation: not asked about
    assert cal.calls[0] == ("free_busy", [TOM["email"], MEI["email"]])
    first = out["slots"][0]
    assert datetime.fromisoformat(first["start"]).astimezone(UTC) == bne(9, 9)  # Tom's busy until 9:00
    assert first["people"][TOM["email"]] == "free" and first["people"][MEI["email"]] == "unknown"
    assert out["not_shared"] == [MEI["email"]]
    assert "Secret project" not in repr(availability._cache)  # scheduleItems are never read


def test_their_working_hours_count(s):
    cal = FakeCalendar()
    got = availability.read(cal, [TOM["email"]], NOW, NOW + timedelta(days=3), NOW)[TOM["email"]]
    assert got.status(bne(9, 9), bne(9, 10)) == "free"
    assert got.status(bne(9, 17), bne(9, 18)) == "outside_hours"  # Tom works 8 to 5


def test_without_free_busy_the_slots_still_come(s, monkeypatch):
    out = schedule.slots(s, FakeCalendar(schedule_error=True), "mail:plan", 60, [TOM["email"]], None, NOW)
    assert out["availability"] == "unavailable" and len(out["slots"]) == 3
    monkeypatch.setattr(settings, "schedule_other_availability", False)
    out = schedule.slots(s, FakeCalendar(), "mail:plan", 60, [TOM["email"]], None, NOW)
    assert out["availability"] == "off" and out["checked"] == []


def test_the_asker_is_chosen_by_name_in_any_order(s):
    got = schedule.people(s, s.get(Thread, "mail:plan"), "Tom Reyes")
    assert [p["email"] for p in got if p["default"]] == [TOM["email"]]
    assert {p["email"]: p["checkable"] for p in got} == {TOM["email"]: True, MEI["email"]: True, HANNAH["email"]: False}
    assert not any(p["default"] for p in schedule.people(s, s.get(Thread, "mail:plan"), "Sam"))  # no match: no one
    one = schedule.people(s, s.get(Thread, "chat:coffee"))
    assert one[0]["default"] and one[0]["email"] == PRIYA["email"]


# --- blocks --------------------------------------------------------------------------------------------------------


def test_booking_is_off_until_turned_on(s):
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), now=NOW)
    assert e.value.status == 403


def book(s, cal, monkeypatch, **kw):
    monkeypatch.setattr(settings, "schedule_calendar_blocks", True)
    for k, v in kw.items():
        monkeypatch.setattr(settings, k, v)
    f = plan_item(s)
    r = schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), f.id, now=NOW)
    s.commit()
    return schedule.book(s, cal, r, NOW)


def test_a_block_invites_no_one_and_is_logged(s, monkeypatch):
    cal = FakeCalendar()
    r, entry, warnings = book(s, cal, monkeypatch)
    _, subject, start, end, body, txn = cal.calls[-1]
    assert subject == "Focus time" and body == "" and txn == r.request_id and len(txn) == 32
    assert start == "2026-12-08T22:00:00Z" and end == "2026-12-08T23:00:00Z"
    assert r.state == "pending" and r.event_id == "evt-1" and warnings == []
    assert entry.action == "booked" and entry.subject["kind"] == "calendar_block"
    assert schedule.item_out(r, NOW)["undo_until"] is not None


def test_the_item_and_its_context_go_in_only_when_asked(s, monkeypatch):
    cal = FakeCalendar()
    book(s, cal, monkeypatch, schedule_block_title_detail=True, schedule_block_details=True)
    _, subject, _, _, body, _ = cal.calls[-1]
    assert subject == "Focus: Go through the migration plan with Tom"
    assert "Go through the migration plan" in body and "Copilot" in body


def test_a_taken_slot_is_not_booked(s, monkeypatch):
    cal = FakeCalendar(taken=True)
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    assert e.value.status == 409 and not any(c[0] == "block_event" for c in cal.calls)


def test_a_connector_that_needs_invitees_turns_booking_off_with_the_reason(s, monkeypatch):
    cal = FakeCalendar(create_error="calendar.createEvent: attendees_addresses must not be empty")
    with pytest.raises(schedule.ScheduleError):
        book(s, cal, monkeypatch)
    s.commit()
    assert "attendees" in get_state(s, schedule.UNSUPPORTED_KEY)["error"]
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.prepare_block(s, "mail:plan", bne(10, 8), bne(10, 9), now=NOW)
    assert e.value.status == 409
    appconfig.save(s, schedule_calendar_blocks=True)  # turning it on again tries again
    assert get_state(s, schedule.UNSUPPORTED_KEY) is None


def test_undo_takes_it_off_only_while_its_as_booked(s, monkeypatch):
    cal = FakeCalendar()
    r, entry, _ = book(s, cal, monkeypatch)
    s.commit()
    cal.event = {**cal.event, "attendees": [{"emailAddress": {"address": TOM["email"]}}]}
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)
    assert "cancellation" in str(e.value) and not any(c[0] == "unblock_event" for c in cal.calls)
    cal.event = {**cal.event, "attendees": [], "start": {"dateTime": "2026-12-09T01:00:00", "timeZone": "UTC"}}
    with pytest.raises(schedule.ScheduleError):
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)  # moved in Outlook
    cal.event = {**cal.event, "start": {"dateTime": "2026-12-08T22:00:00", "timeZone": "UTC"}}
    with pytest.raises(schedule.ScheduleError):
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=11), undo=True)  # too late for Undo
    out = schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)
    assert cal.calls[-2:] == [("unblock_event", "evt-1"), ("get_event", "evt-1")]  # deleted, then read: it's gone
    assert r.state == "cancelled"
    assert out.action == "undone" and out.about_id == entry.id


def test_delete_block_later_and_a_block_already_gone(s, monkeypatch):
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    cal.event = None  # deleted in Outlook meanwhile
    out = schedule.unbook(s, cal, r, NOW + timedelta(days=1))
    assert out.action == "unbooked" and r.state == "cancelled" and not any(c[0] == "unblock_event" for c in cal.calls)


def test_a_block_moved_or_deleted_in_outlook_follows(s, monkeypatch):
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.add(Event(id="evt-1", subject="Focus time", start=bne(9, 15), end=bne(9, 16), show_as="busy", seen_at=NOW + timedelta(hours=1)))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(hours=1)) == 1
    assert r.start_at.replace(tzinfo=UTC) == bne(9, 15)
    s.delete(s.get(Event, "evt-1"))
    read(s, NOW + timedelta(hours=2))  # the calendar read since, without it
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(hours=2)) == 0 and r.state == "pending"  # the page alone can't tell
    cal.event = None  # deleted in Outlook: only Outlook's own word cancels it
    assert schedule.reconcile(s, NOW + timedelta(hours=2), cal) == 1 and r.state == "cancelled"


def read(s, at):
    """The calendar collector's note of its last read of the rolling window (saw/collect/calendar.py)."""
    from saw.collect.calendar import WINDOW_KEY

    set_state(s, WINDOW_KEY, {"at": at.isoformat(), "start": (at - timedelta(days=7)).isoformat(),
                              "end": (at + timedelta(days=14)).isoformat()})


# --- the API -------------------------------------------------------------------------------------------------------


def test_the_api(s, monkeypatch):
    from api.main import app

    monkeypatch.setattr("api.schedule._now", lambda: NOW)
    c = TestClient(app)
    opts = c.get("/api/schedule/options", params={"thread": "chat:coffee"}).json()
    assert opts["suggestion"]["day"] == "2027-01-04" and opts["block"]["can_book"] is False
    assert opts["block"]["off_reason"] == "setting" and [p["key"] for p in opts["presets"]] == ["tomorrow", "next_week"]
    r = c.put("/api/schedule/remind", json={"thread": "chat:coffee", "at": "2027-01-03T09:00:00+10:00",
                                             "tz": "Australia/Brisbane", "source": "manual"})
    assert r.status_code == 200 and r.json()["start"] == "2027-01-02T23:00:00+00:00"
    lists = c.get("/api/schedule").json()
    assert [x["thread"] for x in lists["upcoming"]] == ["chat:coffee"] and lists["due"] == []
    thread = c.get("/api/threads/chat:coffee/items").json()["thread"]
    assert thread["scheduled"]["kind"] == "remind" and thread["scheduled"]["start"] == "2027-01-02T23:00:00+00:00"
    found = c.get("/api/schedule/slots", params={"thread": "mail:plan", "minutes": 60}).json()
    assert len(found["slots"]) == 3 and found["availability"] == "none"
    assert c.get("/api/schedule/slots", params={"thread": "mail:plan", "minutes": 50}).status_code == 422
    assert c.post("/api/schedule/block", json={"thread": "mail:plan", "start": found["slots"][0]["start"],
                                               "end": found["slots"][0]["end"]}).status_code == 403
    assert c.post(f"/api/schedule/{r.json()['id']}/cancel").json()["state"] == "cancelled"


def test_the_api_books_and_undoes(s, monkeypatch):
    from api.main import app

    monkeypatch.setattr(settings, "schedule_calendar_blocks", True)
    monkeypatch.setattr(settings, "proxy_url", "https://example.logic.azure.com/x")
    cal = FakeCalendar()
    monkeypatch.setattr("api.schedule.McpClient", lambda url, timeout=60: cal)
    monkeypatch.setattr("api.schedule._now", lambda: NOW)
    c = TestClient(app)
    out = c.post("/api/schedule/block", json={"thread": "mail:plan", "start": bne(10, 8).isoformat(),
                                              "end": bne(10, 9).isoformat(), "followup_id": plan_item(s).id})
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["item"]["kind"] == "block" and body["undo_until"] and body["warnings"] == []
    logged = c.get("/api/actions", params={"action": "booked"}).json()["actions"]
    assert logged[0]["kind"] == "calendar_block"
    assert c.post(f"/api/schedule/{body['item']['id']}/undo").json()["deleted"] is True


def test_estimates_reach_the_items(s):
    f = plan_item(s)
    assert f.minutes == 60 and f.focus is True


def test_settings(s):
    try:
        view = appconfig.view(s)["schedule"]
        assert view["calendar_blocks"] is False and view["other_availability"] is True and view["reminder_time"] == "09:00"
        assert appconfig.save(s, schedule_reminder_time="08:30", schedule_block_minutes=60)["schedule"]["block_minutes"] == 60
        assert settings.schedule_reminder_time == "08:30" and schedule.reminder_time().hour == 8
        for bad in ({"schedule_reminder_time": "8.30"}, {"schedule_block_minutes": 50}, {"schedule_block_horizon_days": 30}):
            with pytest.raises(ValueError):
                appconfig.save(s, **bad)
    finally:
        for f in appconfig.SCHEDULE:
            appconfig.reset(s, f)


def test_the_analysis_keeps_only_grounded_cues_and_bucketed_estimates():
    said = datetime(2026, 12, 8, 4, 5, tzinfo=UTC)
    msg = SimpleNamespace(id="chat:m1", body="Let's grab a coffee in Brisbane after the holidays.", ts=said, from_me=False,
                          sender_name="Priya Nandakumar", sender_email=PRIYA["email"])
    t = SimpleNamespace(status_locked=False, status=None)
    cue = {"action": "Arrange coffee", "msg": "m1", "when": "after the holidays", "quote": "grab a coffee in Brisbane after the holidays"}
    _apply(t, {"follow_up": cue, "asks_of_me": [{"text": "Review the plan", "minutes": "60", "focus": True},
                                                 {"text": "Send the deck", "minutes": 50, "focus": "yes"}]}, [msg])
    assert t.follow_up["said_at"] == said.isoformat() and t.follow_up["item_id"] == "chat:m1"
    assert t.asks == [{"text": "Review the plan", "minutes": 60, "focus": True}, {"text": "Send the deck"}]
    for bad in ({**cue, "msg": "m2"}, {**cue, "quote": "grab a coffee after Christmas"}, {**cue, "when": "next week"}):
        _apply(t, {"follow_up": bad}, [msg])
        assert t.follow_up is None
    _apply(t, {"follow_up": cue})  # no messages to check it against
    assert t.follow_up is None


def test_a_reminder_puts_the_conversation_aside_until_someone_writes(s):
    r = schedule.remind(s, "chat:coffee", NOW + timedelta(days=20), None, now=NOW)
    r.updated_at = datetime(2026, 12, 8, 5, 0, tzinfo=UTC)  # set after Priya's message
    s.commit()
    assert schedule.parked(s, NOW) == {"chat:coffee"}
    t = s.get(Thread, "chat:coffee")
    s.add(Item(id="chat:m2", source="chat", thread_key="chat:coffee", from_me=False, sender_name="Priya Nandakumar",
               sender_email=PRIYA["email"], ts=datetime(2026, 12, 9, 1, 0, tzinfo=UTC), body="Still on for coffee?"))
    s.add(Item(id="chat:m3", source="chat", thread_key="chat:coffee", from_me=True, sender_name="Pat Lee",
               sender_email=ME["email"], ts=datetime(2026, 12, 9, 2, 0, tzinfo=UTC), body="Yes, in January!"))
    t.last_ts, t.last_from_me = datetime(2026, 12, 9, 2, 0, tzinfo=UTC), True  # Priya wrote again; I've replied since
    s.commit()
    assert schedule.parked(s, NOW) == set()
    item_level = schedule.remind(s, "mail:plan", NOW + timedelta(days=2), None, followup_id=plan_item(s).id, now=NOW)
    s.commit()
    assert item_level.followup_id and "mail:plan" not in schedule.parked(s, NOW)  # one item's reminder hides nothing


def test_focus_blocks_count_as_focus_in_work_patterns():
    from saw.patterns import is_focus_block

    me = ME["email"]
    alone = SimpleNamespace(subject="Focus time", attendees=[])
    detail = SimpleNamespace(subject="Focus: Go through the migration plan with Tom", attendees=[])
    invited = SimpleNamespace(subject="Focus time", attendees=[{"email": TOM["email"]}])
    other = SimpleNamespace(subject="Focused review with the board", attendees=[])
    assert is_focus_block(alone, me) and is_focus_block(detail, me)
    assert not is_focus_block(invited, me) and not is_focus_block(other, me)


# --- what the review found -----------------------------------------------------------------------------------------


def test_the_live_check_needs_a_complete_answer_and_keeps_clear_of_meetings(s, monkeypatch):
    class Incomplete(FakeCalendar):
        def call(self, server, tool, args):
            self.calls.append(("call", tool, args))
            return {"error": "throttled"}

    cal = Incomplete()
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    assert e.value.status == 502 and not any(c[0] == "block_event" for c in cal.calls)

    class Near(FakeCalendar):
        def call(self, server, tool, args):  # a stand-up ending three minutes before the block would start
            self.calls.append(("call", tool, args))
            return {"value": [{"id": "m", "subject": "Stand-up", "showAs": "busy",
                               "start": {"dateTime": "2026-12-08T21:30:00", "timeZone": "UTC"},
                               "end": {"dateTime": "2026-12-08T21:57:00", "timeZone": "UTC"}}]}

    cal = Near()
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    assert e.value.status == 409 and not any(c[0] == "block_event" for c in cal.calls)


def test_two_blocks_at_one_time_are_refused(s, monkeypatch):
    book(s, FakeCalendar(), monkeypatch)
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.prepare_block(s, "chat:coffee", bne(9, 8, 30), bne(9, 9, 30), now=NOW)
    assert e.value.status == 409


def test_an_unconfirmed_booking_is_tried_again_with_the_same_request_id(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            self.calls.append(("block_event",) + args)
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError) as e:
        book(s, Timeout(), monkeypatch)
    assert e.value.status == 504
    s.commit()
    first = s.query(ScheduledItem).one()
    assert first.state == "booking"

    class Made(FakeCalendar):  # Outlook had made it after all: the event carries this booking's transaction id
        txn = first.request_id

        def call(self, server, tool, args):
            self.calls.append(("call", tool, args))
            return {"value": [{"id": "evt-9", "subject": "Focus time", "showAs": "busy", "transactionId": self.txn,
                               "webLink": "https://outlook.office.com/calendar/item/evt-9",
                               "start": {"dateTime": "2026-12-08T22:00:00", "timeZone": "UTC"},
                               "end": {"dateTime": "2026-12-08T23:00:00", "timeZone": "UTC"}}]}

    cal = Made()
    r, entry, _ = book(s, cal, monkeypatch)
    assert r.id == first.id and r.request_id == first.request_id and r.event_id == "evt-9" and r.state == "pending"
    assert not any(c[0] == "block_event" for c in cal.calls) and entry.action == "booked"


def test_a_retry_never_takes_someone_elses_event_for_its_own(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()

    class Lookalike(FakeCalendar):  # my own "Focus time" at that very time, but not the one WorkStation sent
        def call(self, server, tool, args):
            self.calls.append(("call", tool, args))
            return {"value": [{"id": "mine-not-ws", "subject": "Focus time", "showAs": "busy",
                               "start": {"dateTime": "2026-12-08T22:00:00", "timeZone": "UTC"},
                               "end": {"dateTime": "2026-12-08T23:00:00", "timeZone": "UTC"}}]}

    cal = Lookalike()
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    r = s.query(ScheduledItem).one()
    assert e.value.status == 409 and r.state == "booking" and r.event_id is None
    assert not any(c[0] in ("block_event", "unblock_event") for c in cal.calls)
    with pytest.raises(schedule.ScheduleError):
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)  # nothing of WorkStation's to delete


def test_an_unconfirmed_booking_is_settled_without_guessing(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    # A read since finds something at exactly that time (shown as "Private appointment" if it's private): perhaps it,
    # perhaps not. It isn't linked, and it isn't settled.
    s.add(Event(id="evt-7", subject="Private appointment", start=bne(9, 8), end=bne(9, 9), show_as="busy",
                personal=True, seen_at=NOW + timedelta(minutes=20)))
    read(s, NOW + timedelta(minutes=20))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(minutes=20)) == 0
    r = s.query(ScheduledItem).one()
    assert r.state == "booking" and r.event_id is None
    # Nothing there at a read since, even an empty calendar: it wasn't made.
    s.delete(s.get(Event, "evt-7"))
    read(s, NOW + timedelta(minutes=30))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(minutes=30)) == 1 and r.state == "cancelled"


def test_a_retry_isnt_sent_where_the_connector_cant_stop_a_second_booking(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()

    class NoDedupe(FakeCalendar):
        def block_dedupes(self):
            return False

    cal = NoDedupe()
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    assert e.value.status == 409 and not any(c[0] == "block_event" for c in cal.calls)
    assert s.query(ScheduledItem).one().state == "booking"


def test_a_retry_without_a_connection_stays_open(s, monkeypatch):
    from api.main import app

    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()
    monkeypatch.setattr("api.schedule._now", lambda: NOW)
    monkeypatch.setattr(settings, "proxy_url", "")  # not connected now
    r = TestClient(app).post("/api/schedule/block", json={"thread": "mail:plan", "start": bne(9, 8).isoformat(),
                                                          "end": bne(9, 9).isoformat(), "followup_id": plan_item(s).id})
    assert r.status_code == 400
    s.expire_all()
    assert s.query(ScheduledItem).one().state == "booking"


def test_only_a_tool_saying_no_counts_as_nothing_booked(s, monkeypatch):
    from saw.mcp import McpToolError

    class Protocol(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise McpError("calendar.tools/call: {'code': -32603, 'message': 'Internal error'}")

    with pytest.raises(schedule.ScheduleError) as e:
        book(s, Protocol(), monkeypatch)
    assert e.value.status == 504 and s.query(ScheduledItem).one().state == "booking"
    assert schedule._settled(McpToolError("calendar.CreateEvent: invalid subject"))
    assert not schedule._settled(McpError("proxy HTTP 502: bad gateway")) and not schedule._settled(TimeoutError())
    for passed_on in ("calendar.CreateEvent: The request timed out.", "calendar.CreateEvent: 503 Service Unavailable",
                      "calendar.CreateEvent: Too Many Requests, try again later"):
        assert not schedule._settled(McpToolError(passed_on))  # Outlook may have made it before saying so


def test_outlooks_times_and_attendees_are_read_strictly(s, monkeypatch):
    assert schedule._event_time({"dateTime": "2026-12-09T08:00:00+10:00"}) == datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
    assert schedule._event_time({"dateTime": "2026-12-09T08:00:00.0000000", "timeZone": "E. Australia Standard Time"}) == \
        datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
    assert schedule._event_time({"dateTime": "2026-12-09T08:00:00", "timeZone": "Nowhere/Special"}) is None
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.commit()
    cal.event = {**cal.event, "attendees": ["tom@strantheavy.example"]}  # not a shape WorkStation knows
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)
    assert "couldn't check" in str(e.value) and not any(c[0] == "unblock_event" for c in cal.calls)


def test_old_blocks_dont_push_reminders_off_the_list(s):
    for i in range(120):
        s.add(ScheduledItem(kind="block", thread_key="mail:plan", start_at=NOW - timedelta(days=30, hours=i),
                            end_at=NOW - timedelta(days=30, hours=i) + timedelta(minutes=30), tz="Australia/Brisbane",
                            state="pending", event_id=f"old-{i}", request_id=f"old-{i}", created_at=NOW - timedelta(days=40)))
    s.commit()
    r = schedule.remind(s, "chat:coffee", NOW + timedelta(days=3), None, now=NOW)
    s.commit()
    assert [x.id for x in schedule.upcoming(s, NOW, limit=5)] == [r.id]


def test_undo_is_offered_only_for_an_event_outlook_named(s, monkeypatch):
    class NoId(FakeCalendar):
        def block_event(self, subject, start, end, body_html="", transaction_id=None):
            return {"status": "created"}  # no event in the answer

    with pytest.raises(schedule.ScheduleError) as e:  # no event in the answer: not booked, unconfirmed
        book(s, NoId(), monkeypatch)
    r = s.query(ScheduledItem).one()
    assert e.value.status == 504 and r.state == "booking" and r.event_id is None
    assert schedule.item_out(r, NOW)["undo_until"] is None


def test_delete_block_closes_its_booking_in_done_for_you(s, monkeypatch):
    from api.actions import entries_out

    cal = FakeCalendar()
    r, entry, _ = book(s, cal, monkeypatch)
    s.commit()
    later = schedule.unbook(s, cal, r, NOW + timedelta(days=1))
    s.commit()
    out = {e["id"]: e for e in entries_out(s, [entry, later])}
    assert out[entry.id]["undone_by"] == later.id


def test_undo_must_see_who_is_in_it_and_compares_with_the_booking(s, monkeypatch):
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.commit()
    cal.event = {k: v for k, v in cal.event.items() if k != "attendees"}  # Outlook's answer doesn't say who's in it
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)
    assert "couldn't check" in str(e.value)
    # Moved in Outlook, and the collection followed it: no longer as booked, so it isn't deleted.
    cal.event = {**cal.event, "attendees": [], "start": {"dateTime": "2026-12-09T05:00:00", "timeZone": "UTC"},
                 "end": {"dateTime": "2026-12-09T06:00:00", "timeZone": "UTC"}}
    s.add(Event(id="evt-1", subject="Focus time", start=bne(9, 15), end=bne(9, 16), show_as="busy",
                seen_at=NOW + timedelta(hours=1)))
    s.commit()
    schedule.reconcile(s, NOW + timedelta(hours=1))
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, cal, r, NOW + timedelta(days=1))
    assert "changed in Outlook" in str(e.value) and not any(c[0] == "unblock_event" for c in cal.calls)


def test_a_block_made_recurring_in_outlook_is_never_deleted(s, monkeypatch):
    """Make recurring keeps the event's id: deleting it then would delete the whole series."""
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.commit()
    series = {"pattern": {"type": "weekly", "interval": 1, "daysOfWeek": ["wednesday"]},
              "range": {"type": "noEnd", "startDate": "2026-12-09"}}
    cal.event = {**cal.event, "type": "seriesMaster", "recurrence": series}
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)
    assert "recurring" in str(e.value)
    cal.event = {k: v for k, v in cal.event.items() if k not in ("type", "recurrence")}  # the answer doesn't say
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, cal, r, NOW + timedelta(days=1))
    assert "couldn't check" in str(e.value)
    assert not any(c[0] == "unblock_event" for c in cal.calls)


def test_a_time_without_its_offset_is_refused(s, monkeypatch):
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.remind(s, "chat:coffee", datetime(2027, 1, 3, 9, 0), None, now=NOW)
    assert e.value.status == 422
    from api.main import app

    monkeypatch.setattr("api.schedule._now", lambda: NOW)
    r = TestClient(app).put("/api/schedule/remind", json={"thread": "chat:coffee", "at": "2027-01-03T09:00:00"})
    assert r.status_code == 422


def test_slots_check_the_length_and_the_item_before_asking_anyone(s):
    cal = FakeCalendar()
    with pytest.raises(schedule.ScheduleError):
        schedule.slots(s, cal, "mail:plan", 50, [TOM["email"]], None, NOW)
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.slots(s, cal, "chat:coffee", 60, [PRIYA["email"]], plan_item(s).id, NOW)
    assert e.value.status == 404 and cal.calls == []


def test_partial_words_and_odd_estimates_are_dropped():
    said = datetime(2026, 12, 8, 4, 5, tzinfo=UTC)
    msg = SimpleNamespace(id="chat:m1", body="Let's grab a coffee in Brisbane after the holidays.", ts=said, from_me=False,
                          sender_name="Priya Nandakumar", sender_email=PRIYA["email"])
    t = SimpleNamespace(status_locked=False, status=None)
    _apply(t, {"follow_up": {"action": "Arrange coffee", "msg": "m1", "when": "the holidays",
                             "quote": "ee in Brisbane after the holidays"}}, [msg])
    assert t.follow_up is None
    _apply(t, {"asks_of_me": [{"text": "A", "minutes": float("inf")}, {"text": "B", "minutes": 59.5},
                              {"text": "C", "minutes": "nan"}, {"text": "D", "minutes": 30.0},
                              {"text": "E", "minutes": 10 ** 309}]}, [msg])
    assert t.asks == [{"text": "A"}, {"text": "B"}, {"text": "C"}, {"text": "D", "minutes": 30}, {"text": "E"}]


def test_only_a_complete_calendar_read_says_whats_not_there(s):
    from saw.collect.base import Ctx, Me
    from saw.collect.calendar import WINDOW_KEY, collect_calendar
    from saw.rules import Exclusions

    class Calendar:
        def __init__(self, more):
            self.more = more

        def call(self, server, tool, args):
            return {"value": [], **({"@odata.nextLink": "https://graph.example/next"} if self.more else {})}

    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    collect_calendar(Ctx(s=s, client=Calendar(more=True), me=me, excl=Exclusions(), now=NOW))
    assert get_state(s, WINDOW_KEY) is None  # more pages to come: not a read of the whole window
    collect_calendar(Ctx(s=s, client=Calendar(more=False), me=me, excl=Exclusions(), now=NOW))
    assert get_state(s, WINDOW_KEY)["at"] == "2026-12-07T23:00:00Z"


def test_a_refused_retry_keeps_the_first_try_open(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()

    class Refuses(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise McpToolError("calendar.CreateEvent: an event with this transaction id exists")

    with pytest.raises(schedule.ScheduleError) as e:
        book(s, Refuses(), monkeypatch)
    assert e.value.status == 409 and s.query(ScheduledItem).one().state == "booking"


def test_a_partial_calendar_read_never_loses_a_booked_block(s, monkeypatch):
    """Booked, then read in full, then read again with Outlook paging its answer: the block stays."""
    from saw.collect.base import Ctx, Me
    from saw.collect.calendar import collect_calendar
    from saw.rules import Exclusions

    r, _, _ = book(s, FakeCalendar(), monkeypatch)
    s.commit()
    ev = {"id": "evt-1", "subject": "Focus time", "showAs": "busy", "attendees": [],
          "start": {"dateTime": "2026-12-08T22:00:00"}, "end": {"dateTime": "2026-12-08T23:00:00"}}

    class Calendar:
        def __init__(self, rows, more=False):
            self.rows, self.more = rows, more

        def call(self, server, tool, args):
            return {"value": self.rows, **({"@odata.nextLink": "https://graph.example/next"} if self.more else {})}

    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    collect_calendar(Ctx(s=s, client=Calendar([ev]), me=me, excl=Exclusions(), now=NOW + timedelta(minutes=5)))
    s.commit()
    collect_calendar(Ctx(s=s, client=Calendar([], more=True), me=me, excl=Exclusions(), now=NOW + timedelta(minutes=10)))
    s.commit()
    assert s.get(Event, "evt-1") is not None  # not on the first page isn't deleted
    schedule.reconcile(s, NOW + timedelta(minutes=10))
    assert r.state == "pending"


def test_an_answer_with_no_list_changes_nothing(s, monkeypatch):
    from saw.collect.base import Ctx, Me
    from saw.collect.calendar import WINDOW_KEY, collect_calendar
    from saw.rules import Exclusions

    class Text:  # the connector answered in words, not with events
        def call(self, server, tool, args):
            return {"text": "Something went wrong reading the calendar."}

        def free_busy(self, *args, **kwargs):
            return {"text": "Something went wrong."}

    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    before = s.query(Event).count()
    collect_calendar(Ctx(s=s, client=Text(), me=me, excl=Exclusions(), now=NOW))
    s.commit()
    assert s.query(Event).count() == before and get_state(s, WINDOW_KEY) is None
    out = schedule.slots(s, Text(), "mail:plan", 60, [TOM["email"]], None, NOW)
    assert out["availability"] == "unavailable" and out["not_shared"] == []


def test_only_the_calendars_own_answer_says_a_block_is_gone(s, monkeypatch):
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.commit()

    class Proxy404(FakeCalendar):  # the Logic App's own 404 (a wrong URL), not Outlook saying it isn't there
        def get_event(self, event_id):
            raise McpError("proxy HTTP 404: not found")

    with pytest.raises(McpError):
        schedule.unbook(s, Proxy404(), r, NOW + timedelta(minutes=2), undo=True)
    assert r.state == "pending"

    class Stuck(FakeCalendar):  # the delete answered, but the event is still there
        def unblock_event(self, event_id):
            self.calls.append(("unblock_event", event_id))

    stuck = Stuck()
    stuck.event = cal.event
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.unbook(s, stuck, r, NOW + timedelta(minutes=2), undo=True)
    assert e.value.status == 502 and r.state == "pending"
    schedule.unbook(s, cal, r, NOW + timedelta(minutes=2), undo=True)  # a real delete: read again, it's gone
    assert r.state == "cancelled"


def test_a_row_that_cant_be_read_stops_a_booking(s, monkeypatch):
    class Odd(FakeCalendar):
        def call(self, server, tool, args):
            self.calls.append(("call", tool, args))
            return {"value": ["Stand-up 7:55-8:00"]}

    cal = Odd()
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    assert e.value.status == 502 and not any(c[0] == "block_event" for c in cal.calls)


def test_the_collector_keeps_what_it_couldnt_read(s):
    from saw.collect.base import Ctx, Me
    from saw.collect.calendar import WINDOW_KEY, collect_calendar
    from saw.rules import Exclusions

    class Calendar:
        def __init__(self, answer):
            self.answer, self.calls = answer, 0

        def call(self, server, tool, args):
            self.calls += 1
            return self.answer

    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    before = s.query(Event).count()
    no_id = Calendar({"value": [{"subject": "?", "start": {"dateTime": "2026-12-09T01:00:00"}}]})
    collect_calendar(Ctx(s=s, client=no_id, me=me, excl=Exclusions(), now=NOW))
    s.commit()
    assert s.query(Event).count() == before and get_state(s, WINDOW_KEY) is None
    text = Calendar({"text": "Try again later."})
    collect_calendar(Ctx(s=s, client=text, me=me, excl=Exclusions(), now=NOW))
    assert get_state(s, "calendar.history") is None  # the history it couldn't read isn't skipped


def test_an_answer_naming_another_event_is_never_taken_for_the_block(s, monkeypatch):
    class Conflict(FakeCalendar):  # an error that names an existing appointment at that time
        def block_event(self, subject, start, end, body_html="", transaction_id=None):
            self.calls.append(("block_event", subject))
            return {"error": {"code": "Conflict", "existingEvent": {"id": "yours", "subject": "Focus time",
                                                                     "start": {"dateTime": start.rstrip("Z"), "timeZone": "UTC"},
                                                                     "end": {"dateTime": end.rstrip("Z"), "timeZone": "UTC"}}}}

    with pytest.raises(schedule.ScheduleError) as e:
        book(s, Conflict(), monkeypatch)
    r = s.query(ScheduledItem).one()
    assert e.value.status == 504 and r.state == "booking" and r.event_id is None

    class Elsewhere(FakeCalendar):  # an event, but not the one asked for
        def block_event(self, subject, start, end, body_html="", transaction_id=None):
            return {"id": "other", "subject": "Focus time", "start": {"dateTime": "2026-12-08T01:00:00", "timeZone": "UTC"},
                    "end": {"dateTime": "2026-12-08T02:00:00", "timeZone": "UTC"}}

    monkeypatch.setattr(settings, "schedule_calendar_blocks", True)
    r2 = schedule.prepare_block(s, "mail:plan", bne(10, 8), bne(10, 9), now=NOW)
    s.commit()
    with pytest.raises(schedule.ScheduleError):
        schedule.book(s, Elsewhere(), r2, NOW)
    assert r2.event_id is None


def test_tool_not_found_isnt_an_event_gone():
    assert schedule._gone(McpToolError("calendar.GetEvent: ErrorItemNotFound"))
    assert schedule._gone(McpToolError("calendar.mcp_CalendarTools_graph_getEvent: The specified object was not found in the store."))
    for not_gone in ("calendar.GetEvent: Tool not found", "calendar: the connector has no getEvent tool"):
        assert not schedule._gone(McpToolError(not_gone))
    assert not schedule._gone(McpError("proxy HTTP 404: not found"))


def test_an_error_with_an_empty_list_and_text_flags_are_read_strictly(s, monkeypatch):
    from saw.collect.base import Ctx, Me
    from saw.collect.calendar import WINDOW_KEY, collect_calendar
    from saw.rules import Exclusions

    class Error:
        def call(self, server, tool, args):
            return {"value": [], "error": {"code": "TooManyRequests"}}

    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    before = s.query(Event).count()
    collect_calendar(Ctx(s=s, client=Error(), me=me, excl=Exclusions(), now=NOW))
    s.commit()
    assert s.query(Event).count() == before and get_state(s, WINDOW_KEY) is None

    class NotCancelled(FakeCalendar):  # "false" as text is still not cancelled: the meeting is in the way
        def call(self, server, tool, args):
            self.calls.append(("call", tool, args))
            return {"value": [{"id": "m", "isCancelled": "false", "showAs": "busy",
                               "start": {"dateTime": "2026-12-08T22:15:00", "timeZone": "UTC"},
                               "end": {"dateTime": "2026-12-08T22:45:00", "timeZone": "UTC"}}]}

    cal = NotCancelled()
    with pytest.raises(schedule.ScheduleError) as e:
        book(s, cal, monkeypatch)
    assert e.value.status == 409 and not any(c[0] == "block_event" for c in cal.calls)


# --- the calendar read in parts, and unconfirmed bookings linked by their transaction id --------------------------


class Paged:
    """Outlook's calendar view with a small page: what's past the first page is never followed, only read again in
    halves (saw/collect/calendar.py)."""

    def __init__(self, events, page=2):
        self.events, self.page, self.reads = events, page, []

    def call(self, server, tool, args):
        lo = datetime.fromisoformat(args["startDateTime"].replace("Z", "+00:00"))
        hi = datetime.fromisoformat(args["endDateTime"].replace("Z", "+00:00"))
        self.reads.append((lo, hi, args["select"]))
        rows = [e for e in self.events if e["a"] < hi and e["b"] > lo]
        out = [{"id": e["id"], "subject": e["id"], "showAs": "busy", "attendees": [],
                **({"transactionId": e["tx"]} if e.get("tx") else {}),
                "start": {"dateTime": e["a"].strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"},
                "end": {"dateTime": e["b"].strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}} for e in rows[:self.page]]
        return {"value": out, **({"@odata.nextLink": "https://graph.example/next"} if len(rows) > self.page else {})}


def ev(id_, a, b, tx=None):
    return {"id": id_, "a": a, "b": b, "tx": tx}


def collect(s, client, at=NOW):
    from saw.collect.base import Ctx, Me
    from saw.collect.calendar import collect_calendar
    from saw.rules import Exclusions

    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    collect_calendar(Ctx(s=s, client=client, me=me, excl=Exclusions(), now=at))
    s.commit()


def test_a_paged_calendar_is_read_again_in_halves_until_each_part_is_whole(s, monkeypatch):
    from saw.collect.calendar import WINDOW_KEY

    monkeypatch.setattr(settings, "calendar_history_days", 7)  # the rolling window only
    day = lambda d, h=1: datetime(2026, 12, d, h, tzinfo=UTC)  # noqa: E731
    cal = Paged([ev("a", day(1), day(1, 2)), ev("b", day(3), day(3, 2)), ev("c", day(8, 22), day(8, 23)),
                 ev("d", day(15), day(15, 2)), ev("e", day(18), day(18, 2))])
    s.add_all([Event(id="gone", subject="Cancelled in Outlook", start=day(10), end=day(10, 2), show_as="busy"),
               # Leave that began before the window and was deleted in Outlook: it overlaps, so it goes too.
               Event(id="leave", subject="Leave", start=datetime(2026, 11, 20, tzinfo=UTC),
                     end=datetime(2026, 12, 24, tzinfo=UTC), show_as="oof")])
    s.commit()
    collect(s, cal)
    assert {"a", "b", "c", "d", "e", "gone", "leave"} <= {e.id for e in s.query(Event)}  # read in parts: not yet gone
    assert get_state(s, WINDOW_KEY)["at"] == "2026-12-07T23:00:00Z" and 1 < len(cal.reads) <= 8
    collect(s, cal, NOW + timedelta(minutes=15))  # missed again: gone
    assert {e.id for e in s.query(Event)} == {"a", "b", "c", "d", "e"}


def test_a_part_still_paged_keeps_what_it_cant_vouch_for(s, monkeypatch):
    from saw.collect.calendar import WINDOW_KEY

    monkeypatch.setattr(settings, "calendar_history_days", 7)
    hour = datetime(2026, 12, 2, 1, tzinfo=UTC)
    cal = Paged([ev(f"x{i}", hour, hour + timedelta(hours=1)) for i in range(3)]  # three at once: always paged
                + [ev("y", datetime(2026, 12, 15, 1, tzinfo=UTC), datetime(2026, 12, 15, 2, tzinfo=UTC))])
    s.add_all([Event(id="near", subject="Next to the paged hour", start=hour + timedelta(hours=2),
                     end=hour + timedelta(hours=3), show_as="busy"),
               Event(id="far", subject="Deleted in Outlook", start=datetime(2026, 12, 16, 1, tzinfo=UTC),
                     end=datetime(2026, 12, 16, 2, tzinfo=UTC), show_as="busy")])
    s.commit()
    collect(s, cal)
    collect(s, cal, NOW + timedelta(minutes=15))  # read in parts: gone only once missed twice
    ids = {e.id for e in s.query(Event)}
    assert "near" in ids and "far" not in ids and {"x0", "x1", "y"} <= ids
    assert get_state(s, WINDOW_KEY) is None  # not every part was read in full
    assert len(cal.reads) <= 32


def test_a_calendar_that_always_says_more_is_read_a_bounded_number_of_times(s, monkeypatch):
    from saw.collect.calendar import MAX_READS

    monkeypatch.setattr(settings, "calendar_history_days", 7)

    class Endless(Paged):
        def call(self, server, tool, args):
            out = super().call(server, tool, args)
            return {**out, "@odata.nextLink": "https://graph.example/next"}

    # A month-long event is in every part, so every part has rows and says there's more.
    cal = Endless([ev("trip", datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC))])
    collect(s, cal)
    assert len(cal.reads) == MAX_READS and s.get(Event, "busy-tue") is not None


def test_an_error_of_any_value_is_no_answer(s):
    from saw.collect.calendar import WINDOW_KEY

    class Empty:
        def call(self, server, tool, args):
            return {"value": [], "error": ""}

        def free_busy(self, emails, start, end, interval):
            return {"value": [], "error": {}}

    before = s.query(Event).count()
    collect(s, Empty())
    assert s.query(Event).count() == before and get_state(s, WINDOW_KEY) is None

    class Null:  # "error": null is no error: an empty calendar, read in full
        def call(self, server, tool, args):
            return {"value": [], "error": None}

    collect(s, Null())
    assert get_state(s, WINDOW_KEY) is not None
    assert schedule._find_event({"id": "e", "subject": "Focus time", "error": ""}) == {}
    with pytest.raises(McpError):
        availability.read(Empty(), [TOM["email"]], NOW, NOW + timedelta(days=1), NOW)


def test_a_retry_that_worked_isnt_cancelled_by_a_read_from_before_it(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()
    read(s, NOW + timedelta(minutes=5))  # a full read between the tries: it wasn't there then
    s.commit()
    later = NOW + timedelta(minutes=10)
    r = schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), plan_item(s).id, now=later)
    assert r.retry
    cal = FakeCalendar()
    r, entry, _ = schedule.book(s, cal, r, later)
    s.commit()
    assert r.state == "pending" and r.event_id == "evt-1"
    assert schedule.reconcile(s, later + timedelta(minutes=1)) == 0 and r.state == "pending"
    # Undo runs from the booking that worked, not from the first try.
    assert schedule.item_out(r, later + timedelta(minutes=5), booked_at=later)["undo_until"] is not None
    assert schedule.item_out(r, later + timedelta(minutes=5))["undo_until"] is None
    # A full read after it that doesn't have it, and Outlook says it's gone: deleted in Outlook.
    read(s, later + timedelta(minutes=20))
    cal.event = None
    s.commit()
    assert schedule.reconcile(s, later + timedelta(minutes=20), cal) == 1 and r.state == "cancelled"


def test_a_booking_outlook_made_without_confirming_is_linked_by_its_transaction_id(s, monkeypatch):
    from saw.collect.calendar import WINDOW_KEY

    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    monkeypatch.setattr(settings, "calendar_history_days", 7)
    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()
    r = s.query(ScheduledItem).one()
    # Listed meanwhile, as not confirmed: it may be on the calendar.
    assert [x.id for x in schedule.upcoming(s, NOW)] == [r.id]
    assert schedule.item_out(r, NOW)["state"] == "booking" and schedule.item_out(r, NOW)["undo_until"] is None
    # The calendar read since has it, with the id WorkStation sent, and a lookalike with another one.
    cal = Paged([ev("evt-5", bne(9, 8), bne(9, 9), tx=r.request_id),
                 ev("lookalike", bne(9, 8), bne(9, 9), tx="someone-elses")], page=10)
    collect(s, cal, NOW + timedelta(minutes=15))
    assert all(sel.endswith(",transactionId") for _, _, sel in cal.reads)
    assert get_state(s, WINDOW_KEY) is not None
    assert schedule.reconcile(s, NOW + timedelta(minutes=15)) == 1
    assert r.state == "pending" and r.event_id == "evt-5"
    entry = s.get(ActionLog, r.action_id)
    assert entry.action == "booked" and entry.subject["event_id"] == "evt-5" and entry.subject["item_id"] == r.id
    assert [x.id for x in schedule.upcoming(s, NOW + timedelta(minutes=15))] == [r.id]


def test_without_book_blocks_the_collector_doesnt_ask_for_transaction_ids(s, monkeypatch):
    monkeypatch.setattr(settings, "calendar_history_days", 7)
    cal = Paged([])
    collect(s, cal)
    assert cal.reads and not any("transactionId" in sel for _, _, sel in cal.reads)


def test_a_created_event_must_come_back_with_both_times(s, monkeypatch):
    class NoEnd(FakeCalendar):
        def block_event(self, subject, start, end, body_html="", transaction_id=None):
            self.event = {"id": "evt-2", "subject": subject, "start": {"dateTime": start.rstrip("Z"), "timeZone": "UTC"},
                          "attendees": [], "transactionId": transaction_id}
            return self.event

    with pytest.raises(schedule.ScheduleError) as e:
        book(s, NoEnd(), monkeypatch)
    r = s.query(ScheduledItem).one()
    assert e.value.status == 504 and r.state == "booking" and r.event_id is None


def test_what_is_recorded_is_when_outlook_answered(s, monkeypatch):
    monkeypatch.setattr(settings, "schedule_calendar_blocks", True)
    clock = [NOW]

    class Slow(FakeCalendar):  # Outlook answers 80 seconds after the click
        def block_event(self, *args, **kwargs):
            clock[0] = NOW + timedelta(seconds=80)
            return super().block_event(*args, **kwargs)

    r = schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), plan_item(s).id, now=NOW)
    s.commit()
    cal = Slow()
    r, entry, _ = schedule.book(s, cal, r, clock=lambda: clock[0])
    s.commit()
    assert aware(entry.at) == NOW + timedelta(seconds=80) == aware(r.updated_at)
    # A full read begun 65 seconds in, before the answer, didn't have it: it says nothing, and nothing is asked.
    read(s, NOW + timedelta(seconds=65))
    s.commit()
    cal.calls.clear()
    assert schedule.reconcile(s, NOW + timedelta(minutes=2), cal) == 0 and r.state == "pending" and cal.calls == []

    class SlowTimeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            clock[0] = NOW + timedelta(seconds=80)
            raise TimeoutError("timed out")

    clock[0] = NOW
    r2 = schedule.prepare_block(s, "mail:plan", bne(10, 8), bne(10, 9), plan_item(s).id, now=NOW)
    s.commit()
    with pytest.raises(schedule.ScheduleError):
        schedule.book(s, SlowTimeout(), r2, clock=lambda: clock[0])
    s.commit()
    assert r2.state == "booking" and aware(r2.tried_at) == NOW and aware(r2.updated_at) == NOW + timedelta(seconds=80)
    assert schedule.reconcile(s, NOW + timedelta(minutes=2)) == 0 and r2.state == "booking"


def test_a_block_moved_out_of_the_window_is_followed_not_dropped(s, monkeypatch):
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.commit()
    # Moved three weeks on in Outlook: a full read since has nothing of it.
    cal.event = {**cal.event, "start": {"dateTime": "2026-12-29T22:00:00", "timeZone": "UTC"},
                 "end": {"dateTime": "2026-12-29T23:00:00", "timeZone": "UTC"}}
    read(s, NOW + timedelta(minutes=30))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(minutes=30)) == 0 and r.state == "pending"  # the page: can't tell
    assert schedule.reconcile(s, NOW + timedelta(minutes=30), cal) == 1
    assert r.state == "pending" and aware(r.start_at) == datetime(2026, 12, 29, 22, tzinfo=UTC)
    # Now outside the window read, it isn't asked about again.
    cal.calls.clear()
    read(s, NOW + timedelta(hours=1))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(hours=1), cal) == 0 and cal.calls == []


def test_a_block_a_read_missed_but_outlook_has_is_kept(s, monkeypatch):
    """Moved between two parts of one read, say: neither part had it, but Outlook still does."""
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    read(s, NOW + timedelta(minutes=30))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(minutes=30), cal) == 1
    assert r.state == "pending" and aware(r.start_at) == bne(9, 8)

    class Down(FakeCalendar):  # Outlook can't be asked: it stays
        def get_event(self, event_id):
            raise McpError("proxy HTTP 502")

    read(s, NOW + timedelta(hours=1))
    s.commit()
    assert schedule.reconcile(s, NOW + timedelta(hours=1), Down()) == 0 and r.state == "pending"


def test_a_booking_settled_as_not_made_is_linked_when_it_turns_up(s, monkeypatch):
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    monkeypatch.setattr(settings, "calendar_history_days", 7)
    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()
    r = s.query(ScheduledItem).one()
    # Moved in Outlook before the next read, out of its window: that read has nothing then. Settled as not made.
    collect(s, Paged([]), NOW + timedelta(minutes=15))
    assert schedule.reconcile(s, NOW + timedelta(minutes=15)) == 1 and r.state == "cancelled"
    # Book blocks turned off since: the collector still reads transaction ids, as a block sent may yet turn up.
    monkeypatch.setattr(settings, "schedule_calendar_blocks", False)
    cal = Paged([ev("evt-6", bne(18, 8), bne(18, 9), tx=r.request_id)])
    collect(s, cal, NOW + timedelta(days=5))
    assert all(sel.endswith(",transactionId") for _, _, sel in cal.reads)
    assert schedule.reconcile(s, NOW + timedelta(days=5)) >= 1
    assert r.state == "pending" and r.event_id == "evt-6" and aware(r.start_at) == bne(18, 8)
    assert s.get(ActionLog, r.action_id).action == "booked"


def test_blocks_are_settled_straight_after_the_calendar_is_collected(s):
    from saw.collect.base import Ctx, Me
    from saw.pipeline import STEPS
    from saw.rules import Exclusions

    names = [n for n, _ in STEPS]
    assert names.index("scheduled blocks") == names.index("calendar") + 1
    cal = FakeCalendar()
    me = Me(id="u", email=ME["email"], name=ME["name"], given="Pat")
    with schedule.LOCK:  # a booking under way in this process: left for the next run
        schedule.collect_blocks(Ctx(s=s, client=cal, me=me, excl=Exclusions(), now=NOW))
    assert cal.calls == []


def test_booking_a_slot_again_after_it_was_settled_reuses_its_request_id(s, monkeypatch):
    """Made by Outlook despite a timeout, then moved three weeks on, so settled as not made. Booking that time again
    sends the same request id: Outlook, which dedupes by it, can't make a second one."""
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    monkeypatch.setattr(settings, "calendar_history_days", 7)
    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()
    first = s.query(ScheduledItem).one()
    collect(s, Paged([]), NOW + timedelta(minutes=15))  # moved out of the window: nothing at its time
    assert schedule.reconcile(s, NOW + timedelta(minutes=15)) == 1 and first.state == "cancelled"

    class Dedupes(FakeCalendar):  # Outlook: that transaction id made an event already; here it is, where it is now
        def block_event(self, subject, start, end, body_html="", transaction_id=None):
            self.calls.append(("block_event", transaction_id))
            return {"id": "evt-moved", "subject": subject, "transactionId": transaction_id, "attendees": [],
                    "start": {"dateTime": "2026-12-29T22:00:00", "timeZone": "UTC"},
                    "end": {"dateTime": "2026-12-29T23:00:00", "timeZone": "UTC"}}

    later = NOW + timedelta(minutes=20)
    r = schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), plan_item(s).id, now=later)
    assert r.id == first.id and r.retry and r.state == "booking"
    cal = Dedupes()
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.book(s, cal, r, later)
    assert e.value.status == 504 and cal.calls[-1] == ("block_event", first.request_id)
    assert s.query(ScheduledItem).count() == 1 and r.event_id is None and r.state == "booking"


def test_a_booking_interrupted_after_sending_can_still_be_linked(s, monkeypatch):
    """WorkStation stopped after Outlook made it, before the answer was saved. The row was saved, marked as sent, before
    anything went out: it's still linked when the event turns up, with Book blocks off by then."""
    monkeypatch.setattr(settings, "schedule_calendar_blocks", True)
    monkeypatch.setattr(settings, "calendar_history_days", 7)
    r = schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), plan_item(s).id, now=NOW)
    s.commit()  # what the API commits before sending; then the crash
    rid = r.id
    s.expire_all()
    r = s.get(ScheduledItem, rid)
    assert r.state == "booking" and r.tried_at is not None
    collect(s, Paged([]), NOW + timedelta(minutes=15))  # moved out of the window meanwhile
    assert schedule.reconcile(s, NOW + timedelta(minutes=15)) == 1 and r.state == "cancelled"
    s.commit()
    monkeypatch.setattr(settings, "schedule_calendar_blocks", False)
    assert schedule.awaiting_link(s)
    cal = Paged([ev("evt-8", bne(18, 8), bne(18, 9), tx=r.request_id)])
    collect(s, cal, NOW + timedelta(days=5))
    assert all(sel.endswith(",transactionId") for _, _, sel in cal.reads)
    schedule.reconcile(s, NOW + timedelta(days=5))
    assert r.state == "pending" and r.event_id == "evt-8"


def test_a_booking_never_sent_isnt_waited_for(s, monkeypatch):
    with pytest.raises(schedule.ScheduleError):
        book(s, FakeCalendar(taken=True), monkeypatch)
    s.commit()
    r = s.query(ScheduledItem).one()
    assert r.state == "cancelled" and r.tried_at is None and not schedule.awaiting_link(s)


def test_an_event_moved_between_two_parts_of_a_read_isnt_lost(s, monkeypatch):
    monkeypatch.setattr(settings, "calendar_history_days", 7)
    day = lambda d, h=1: datetime(2026, 12, d, h, tzinfo=UTC)  # noqa: E731
    events = [ev("a", day(1), day(1, 2)), ev("b", day(2), day(2, 2)), ev("m", day(18), day(18, 2))]

    class Moving(Paged):
        def call(self, server, tool, args):
            out = super().call(server, tool, args)
            if len(self.reads) == 2:  # just after the earlier half was read, "m" is moved into it from the later half
                m = next(e for e in self.events if e["id"] == "m")
                m["a"], m["b"] = day(3), day(3, 3)
            return out

    s.add(Event(id="m", subject="m", start=day(18), end=day(18, 2), show_as="busy"))
    s.commit()
    collect(s, Moving(events))
    assert s.get(Event, "m") is not None  # in neither half, but not taken as gone
    collect(s, Paged(events), NOW + timedelta(minutes=15))  # the next read finds it where it is now
    assert aware(s.get(Event, "m").start) == day(3)
    # One read is one snapshot: what it doesn't have is gone straight away.
    collect(s, Paged([ev("a", day(1), day(1, 2))]), NOW + timedelta(minutes=30))
    assert {e.id for e in s.query(Event)} == {"a"}


def test_booking_a_time_again_after_its_block_was_moved_is_refused(s, monkeypatch):
    """Booked (here confirmed only later, by the calendar), then moved in Outlook: booking that time again for the same
    conversation would make a second block. Another time is still fine."""
    class Timeout(FakeCalendar):
        def block_event(self, *args, **kwargs):
            raise TimeoutError("timed out")

    monkeypatch.setattr(settings, "calendar_history_days", 7)
    with pytest.raises(schedule.ScheduleError):
        book(s, Timeout(), monkeypatch)
    s.commit()
    r = s.query(ScheduledItem).one()
    collect(s, Paged([ev("evt-3", bne(11, 14), bne(11, 15), tx=r.request_id)]), NOW + timedelta(minutes=15))
    schedule.reconcile(s, NOW + timedelta(minutes=15))
    assert r.state == "pending" and aware(r.start_at) == bne(11, 14)  # linked, at its new time
    s.commit()
    later = NOW + timedelta(minutes=20)
    with pytest.raises(schedule.ScheduleError) as e:
        schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), plan_item(s).id, now=later)
    assert e.value.status == 409 and s.query(ScheduledItem).count() == 1
    other = schedule.prepare_block(s, "mail:plan", bne(10, 8), bne(10, 9), plan_item(s).id, now=later)
    assert other.id != r.id and other.request_id != r.request_id


def test_a_block_moved_to_a_time_thats_over_doesnt_hold_its_original_time(s, monkeypatch):
    cal = FakeCalendar()
    r, _, _ = book(s, cal, monkeypatch)
    s.add(Event(id="evt-1", subject="Focus time", start=bne(1, 8), end=bne(1, 9), show_as="busy"))  # moved back a week
    s.commit()
    schedule.reconcile(s, NOW + timedelta(minutes=5))
    assert r.state == "pending" and aware(r.start_at) == bne(1, 8)
    s.commit()
    again = schedule.prepare_block(s, "mail:plan", bne(9, 8), bne(9, 9), plan_item(s).id, now=NOW + timedelta(minutes=10))
    assert again.id != r.id and again.state == "booking"
