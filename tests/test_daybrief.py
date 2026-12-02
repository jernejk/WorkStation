"""Start my day and Wrap up my day (#122)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import daybrief
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import Event, Item, Task, Thread
from saw.state import set_state

ME = "pat@strantheavy.example"
NOW = datetime(2026, 11, 2, 22, 0, tzinfo=timezone.utc)  # 9 am Tuesday 3 November in Sydney


def at(h, m=0, days=0):
    """h:m on Tuesday 3 November, Sydney time (UTC+11)."""
    return datetime(2026, 11, 3, h, m, tzinfo=timezone.utc) - timedelta(hours=11) + timedelta(days=days)


def person(email, name=None):
    return {"email": email, "name": name or email.split("@")[0]}


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(settings, "timezone", "Australia/Sydney")
    monkeypatch.setattr(settings, "llm_base_url", "")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": ME, "given": "Pat", "name": "Pat Smith"})
        session.add_all([
            Event(id="e1", subject="Contoso steering", start=at(10), end=at(11), organizer_email="kim@contoso.com",
                  organizer_name="Kim", attendees=[person(ME), person("kim@contoso.com"), person("lee@strantheavy.example")],
                  body_preview="Agenda: 1. Status 2. Risks 3. Next phase budget and approvals"),
            Event(id="e2", subject="Team sync", start=at(11), end=at(11, 30), organizer_email=ME,
                  attendees=[person(ME), person("lee@strantheavy.example")], body_preview=""),
            Event(id="e3", subject="Focus time", start=at(14), end=at(15), attendees=[person(ME)]),  # just me
            Event(id="e4", subject="Lunch", start=at(12), end=at(13), personal=True, attendees=[person(ME), person("x@y.com")]),
            Event(id="e5", subject="Tomorrow's kickoff", start=at(9, days=1), end=at(10, days=1),
                  attendees=[person(ME), person("kim@contoso.com")]),
            Thread(key="t-kim", source="mail", title="Budget question", last_ts=at(8), status="waiting_on_me", importance=3,
                   participants=[person("kim@contoso.com")], summary="Kim asks for the revised budget."),
            Thread(key="t-fyi", source="mail", title="Newsletter", last_ts=at(8, 30), status="unknown",
                   participants=[person("comms@strantheavy.example")], summary="Monthly news."),
            Thread(key="t-wait", source="chat", title="Licences", last_ts=at(9, 30), status="waiting_on_others",
                   participants=[person("lee@strantheavy.example")], summary="Waiting on Lee for licence numbers.",
                   my_commitments=[{"text": "Send Lee the tenant list"}]),
        ])
        session.add_all([
            Item(id="i1", source="mail", thread_key="t-kim", ts=at(8), from_me=False, sender_email="kim@contoso.com"),
            Item(id="i2", source="mail", thread_key="t-fyi", ts=at(8, 30), from_me=False, sender_email="comms@strantheavy.example"),
            Item(id="i3", source="chat", thread_key="t-wait", ts=at(9, 30), from_me=True, sender_email=ME),
            Item(id="i4", source="chat", thread_key="t-wait", ts=at(9, 40), from_me=False, sender_email="lee@strantheavy.example"),
            Task(id="k1", source="todo", title="Submit timesheet", status="open", due_at=at(17)),
        ])
        session.commit()
        yield session


def test_start_my_day_without_a_model(s):
    out = daybrief.make(s, "start", now=NOW)
    f = out["facts"]
    assert [m["subject"] for m in f["meetings"]] == ["Contoso steering", "Team sync"]  # not just-me, personal or all-day
    steer, sync = f["meetings"]
    assert steer["external"] == ["kim@contoso.com"] and "external, needs prep" in steer["flags"]
    assert "back to back" in steer["flags"] and "back to back" in sync["flags"]
    assert "no agenda" in sync["flags"] and "no agenda" not in steer["flags"]
    assert steer["latest"]["key"] == "t-kim" and sync["organised_by_me"]
    assert [n["key"] for n in f["needs_me"]] == ["t-kim"]
    assert out["model"] is False and out["summary"]["first"]["ref"] == "m1"  # the external one
    assert "2 meetings today, 1 with people outside" in out["summary"]["headline"]


def test_wrap_up_my_day_without_a_model(s):
    out = daybrief.make(s, "wrap", now=NOW + timedelta(hours=8))
    f = out["facts"]
    assert {c["key"] for c in f["came_in"]} == {"t-kim", "t-fyi", "t-wait"}
    assert [p["text"] for p in f["promised"]] == ["Send Lee the tenant list"]  # in a conversation I wrote in today
    assert [t["title"] for t in f["tasks"]] == ["Submit timesheet"]
    assert [m["subject"] for m in f["tomorrow_meetings"]] == ["Tomorrow's kickoff"]
    assert f["done"]["replied"] == 1 and f["done"]["replied_titles"] == ["Licences"]
    assert f["done"]["meetings"] == 2 and f["done"]["closed"] == 0 and f["done"]["tasks"] == 0
    assert out["summary"]["achieved"] == "Today you replied in 1 conversation and had 2 meetings."
    sm = out["summary"]
    ref = {c["key"]: c["ref"] for c in f["came_in"]}
    assert sm["action"] == [ref["t-kim"]] and sm["later"] == [ref["t-wait"]] and sm["ignore"] == [ref["t-fyi"]]


def test_the_model_writes_the_words_but_cant_add_items(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://x")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_model", "m")

    def fake(system, user):
        assert "[m1]" in user and "Contoso steering" in user
        return {"headline": "A client day.", "first": {"ref": "m1", "why": "Kim wants the budget."},
                "meetings": {"m1": "Bring the revised budget.", "m9": "made up"}, "needs_me": {"n1": "Budget."}}

    out = daybrief.make(s, "start", now=NOW, complete=fake)
    sm = out["summary"]
    assert out["model"] and sm["headline"] == "A client day." and sm["first"] == {"ref": "m1", "why": "Kim wants the budget."}
    assert sm["meetings"] == {"m1": "Bring the revised budget."}  # m9 doesn't exist

    def wrap(system, user):
        assert "What I did today:" in user and "Licences" in user
        return {"achieved": "You sorted the licences.", "headline": "Done.", "action": ["c2"], "ignore": ["c1", "c99"],
                "tomorrow": [{"ref": "p1", "why": "Promised."}]}

    out = daybrief.make(s, "wrap", now=NOW + timedelta(hours=8), complete=wrap)
    sm = out["summary"]
    placed = sm["action"] + sm["later"] + sm["ignore"]
    assert sorted(placed) == sorted(c["ref"] for c in out["facts"]["came_in"])  # every one placed once; c99 dropped
    assert sm["tomorrow"] == [{"ref": "p1", "why": "Promised."}]
    assert sm["achieved"] == "You sorted the licences."


def test_a_model_that_fails_still_gives_a_summary(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://x")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_model", "m")

    def broken(system, user):
        raise RuntimeError("429")

    out = daybrief.make(s, "start", now=NOW, complete=broken)
    assert out["model"] is False and out["summary"]["first"]["ref"] == "m1"


def test_the_api_keeps_todays_until_asked_again(s, monkeypatch):
    monkeypatch.setattr(daybrief, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    c = TestClient(app)
    assert c.get("/api/day/start").json()["summary"] is None
    made = c.post("/api/day/start").json()["summary"]
    assert made["kind"] == "start" and c.get("/api/day/start").json()["summary"]["generated_at"] == made["generated_at"]
    assert c.get("/api/day/nonsense").status_code == 404


def test_ids_written_into_sentences_are_taken_out(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://x")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_model", "m")
    out = daybrief.make(s, "start", now=NOW, complete=lambda system, user: {
        "headline": "Busy (m1, n1). Kim is waiting in n1.", "first": {"ref": "m1", "why": "External (m1)."}})
    assert out["summary"]["headline"] == "Busy. Kim is waiting in \u201cBudget question\u201d."
    assert out["summary"]["first"]["why"] == "External."
