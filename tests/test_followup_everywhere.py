"""Items I've marked done, no longer needed or on hold stay off Wrap up my day, Ask, meeting prep, the nightly
learning and the conversation lists, and show as marked in the conversation's own view."""

import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-followup-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import ask, daybrief, knowledge, prep  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup, decide, open_lists, sync_all  # noqa: E402
from saw.models import Event, Item, Project, Thread  # noqa: E402
from saw.state import set_state  # noqa: E402

pytestmark = pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="unit tests need a SQLite database")

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        p = Project(name="Kestrel", kind="engagement")
        s.add(p)
        s.flush()
        set_state(s, "me", {"email": "me@example.com", "name": "Pat Me"})
        s.add(Thread(key="t1", source="mail", title="Kestrel SOW", last_ts=NOW - timedelta(minutes=30), status="waiting_on_me",
                     analysed_at=NOW - timedelta(minutes=20), item_count=2, participants=[{"name": "Jo", "email": "jo@kestrel.example"}],
                     project_id=p.id, summary="Jo wants the SOW reviewed.", analysis_source="llm", importance=4,
                     asks=[{"text": "Review the SOW for Kestrel", "from": "Jo", "due": "2026-11-12"},
                           {"text": "Confirm the start date", "from": "Jo"}],
                     my_commitments=[{"text": "Send Leo the Kestrel solution page"}, {"text": "Book a call with Max"}],
                     their_commitments=[{"text": "Theo will send the reporting changes", "who": "Theo"}]))
        s.add(Item(id="i1", source="mail", thread_key="t1", sender_name="Jo", sender_email="jo@kestrel.example",
                   ts=NOW - timedelta(minutes=40), body="Can you review the SOW?", participants=[]))
        s.add(Item(id="i2", source="mail", thread_key="t1", from_me=True, ts=NOW - timedelta(minutes=30),
                   body="Will do, and I'll send Leo the solution page.", participants=[]))
        s.commit()
        sync_all(s)
        s.commit()
        # Put three items aside: one of each kind of decision, one per list.
        rows = {r.text: r for r in s.query(Followup)}
        decide(s, rows["Review the SOW for Kestrel"], "done")
        decide(s, rows["Send Leo the Kestrel solution page"], "not_needed")
        decide(s, rows["Theo will send the reporting changes"], "on_hold")
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


def test_open_lists_leaves_out_what_i_put_aside(s):
    lists = open_lists(s, [s.get(Thread, "t1")])["t1"]
    assert lists["asks"] == [{"text": "Confirm the start date", "from": "Jo"}]  # same shape as the thread's own list
    assert [a["text"] for a in lists["mine"]] == ["Book a call with Max"]
    assert lists["theirs"] == []


def test_open_lists_shows_everything_for_a_thread_not_yet_synced(s):
    s.add(Thread(key="t9", source="chat", title="New", last_ts=NOW, status="waiting_on_me", participants=[],
                 asks=[{"text": "Review the SOW for Kestrel", "from": "Sam"}]))
    s.commit()
    assert open_lists(s, [s.get(Thread, "t9")])["t9"]["asks"] == [{"text": "Review the SOW for Kestrel", "from": "Sam"}]


def test_reopening_brings_it_back(s):
    decide(s, s.query(Followup).filter(Followup.text == "Review the SOW for Kestrel").one(), "open")
    s.commit()
    assert [a["text"] for a in open_lists(s, [s.get(Thread, "t1")])["t1"]["asks"]] == [
        "Review the SOW for Kestrel", "Confirm the start date"]


def test_wrap_up_promised_leaves_out_what_i_put_aside(s):
    facts = daybrief.wrap_facts(s, NOW)
    assert [p["text"] for p in facts["promised"]] == ["Book a call with Max"]


def test_ask_tools_leave_out_what_i_put_aside(s):
    found = ask.list_open_items(s, "needs_me")["results"]
    assert [a["text"] for a in found[0]["asks_of_me"]] == ["Confirm the start date"]
    proj = ask.get_project(s, "Kestrel")
    assert [a["text"] for a in proj["open_asks_of_me"]] == ["Confirm the start date"]
    assert [a["text"] for a in proj["my_commitments"]] == ["Book a call with Max"]
    assert proj["their_commitments"] == []


def test_ask_conversation_says_what_i_put_aside(s):
    conv = ask.get_conversation(s, "t1")
    assert [a["text"] for a in conv["asks_of_me"]] == ["Confirm the start date"]
    assert [a["text"] for a in conv["my_commitments"]] == ["Book a call with Max"]
    assert conv["their_commitments"] == []
    assert sorted((a["text"], a["list"], a["marked"]) for a in conv["put_aside_by_me"]) == [
        ("Review the SOW for Kestrel", "Asked of me", "done"),
        ("Send Leo the Kestrel solution page", "I said I'd", "no longer needed"),
        ("Theo will send the reporting changes", "Waiting on others", "on hold"),
    ]


def test_meeting_prep_open_loops_leave_out_what_i_put_aside(s):
    p = s.query(Project).one()
    start = NOW + timedelta(hours=2)
    e = Event(id="ev1", subject="Kestrel weekly", start=start, end=start + timedelta(hours=1), organizer_name="Jo",
              organizer_email="jo@kestrel.example", attendees=[{"name": "Jo", "email": "jo@kestrel.example"}], project_id=p.id)
    s.add(e)
    s.commit()
    text, _ = prep.gather(s, e, "me@example.com")
    assert "Confirm the start date" in text and "Book a call with Max" in text
    for gone in ("Review the SOW for Kestrel", "Send Leo the Kestrel solution page", "Theo will send"):
        assert gone not in text


def test_nightly_learning_loops_leave_out_what_i_put_aside(s):
    text, _ = knowledge._material(s, NOW - timedelta(days=1), NOW + timedelta(minutes=1), with_feedback=False)
    assert "asked of me: Confirm the start date" in text and "I said I'd: Book a call with Max" in text
    assert "Send Leo the Kestrel solution page" not in text


def test_conversation_views_mark_what_i_put_aside(s):
    from api.main import app

    api = TestClient(app)
    t = api.get("/api/threads/t1/items").json()["thread"]
    assert [(a["text"], a.get("state")) for a in t["asks"]] == [("Review the SOW for Kestrel", "done"),
                                                                 ("Confirm the start date", None)]
    assert t["my_commitments"][0]["state"] == "not_needed" and "state" not in t["my_commitments"][1]
    assert t["their_commitments"][0]["state"] == "on_hold"
    listed = next(x for x in api.get("/api/threads?days=30").json() if x["key"] == "t1")
    assert listed["asks"][0]["state"] == "done"
    # The thread's own lists are untouched.
    s.expire_all()
    assert "state" not in s.get(Thread, "t1").asks[0]
