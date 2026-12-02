import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-rules-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import followup_rules as rules  # noqa: E402
from saw.actions import ActionLog, undo  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup, decide, sync_threads  # noqa: E402
from saw.models import Event, Item, Thread  # noqa: E402

SYD = ZoneInfo("Australia/Sydney")
TEN_NOV = datetime(2026, 11, 10, 1, 0, tzinfo=timezone.utc)  # 12 noon in Sydney


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def verdict(lst, text, due=None, person=None, said=utc(2026, 11, 2, 0, 0), now=TEN_NOV):
    v = rules.classify(lst, text, due, person, said, now, SYD)
    return v and v["rule"]


# --- Loryan's ground truth (plan.md, 10 Nov) ------------------------------------------------------------------------

def test_in_the_moment_promises_are_tidied_once_passed():
    assert verdict("mine", "Join the Petrolux and Power Apps catch-up within two minutes of the 03:04 UTC message.",
                   "2026-10-27 03:06 UTC", said=utc(2026, 10, 27, 3, 4)) == "moment"
    assert verdict("mine", "Meet Nikhil in the lobby of 161; said arrival would be in two minutes at 21:33 UTC.",
                   "2026-11-04", said=utc(2026, 11, 4, 21, 31)) == "moment"


def test_a_moment_that_has_not_passed_is_left():
    said = utc(2026, 11, 9, 23, 0)
    assert verdict("mine", "Meet Nikhil in the lobby; arrival in two minutes.", said=said, now=said + timedelta(hours=1)) is None


def test_a_call_on_a_later_day_is_a_question_not_tidied():
    said = utc(2026, 10, 28, 2, 0)
    v = rules.classify("mine", "Join a call with Rhys about Station @ Work tomorrow.", "2026-10-29", None, said, TEN_NOV, SYD)
    assert v["rule"] == "meeting" and "Rhys" in v["names"]
    assert verdict("asks", "Talk Rhys through Station @ Work; both agreed to talk tomorrow.", "2026-10-29",
                   "Rhys Carter", said) == "meeting"
    v = rules.classify("theirs", "Talk with Loryan tomorrow about Station @ Work.", "2026-10-29", "Rhys Carter",
                       said, TEN_NOV, SYD)
    assert v["rule"] == "meeting" and v["names"] == ["Rhys"]


def test_deliverables_past_their_day_are_overdue():
    assert verdict("mine", "Try to review the Job Description App today; timing is tentative while catching up after "
                   "leave.", "2026-11-03", said=utc(2026, 11, 3, 0, 0)) == "overdue"
    assert verdict("mine", "Try to get a working Transport prototype ready by the afternoon",
                   said=utc(2026, 11, 2, 0, 0)) == "overdue"


def test_left_alone():
    assert verdict("theirs", "Attend the first 30 minutes of the AI Champions meeting.", "2026-11-19", "Asako") is None
    assert verdict("mine", "Try to get on a call with Max to help with deployment directly.") is None
    # "until next week" is when it can start, not a deadline
    assert verdict("theirs", "Hold off installing Station @ Work until next week, as Loryan requested.",
                   said=utc(2026, 10, 29, 0, 0)) is None
    # mentions a session in passing, but it's a job with a date, not a meeting
    assert verdict("theirs", "Install the tool Loryan shared, with the Visual Studio subscription sorted first; "
                   "sessions to follow.", "2026-11-05") == "overdue"


def test_duplicates_are_conservative():
    base = {"client_id": 1, "project_id": None, "people": {"denise"}}
    a = {**base, "id": 1, "list": "theirs", "text": "Add Richard Jones to the Microsoft tenant so he can access Compass.",
         "first_seen": utc(2026, 10, 22)}
    b = {**base, "id": 2, "list": "theirs", "text": "Add Jack Turner to the Microsoft tenant so he can access Compass.",
         "first_seen": utc(2026, 10, 22, 1)}
    assert rules.duplicates([a, b]) == []
    c = {**base, "id": 3, "list": "mine", "text": "Build the Kestrel dashboard install package for testing",
         "first_seen": utc(2026, 11, 5)}
    d = {**base, "id": 4, "list": "mine", "text": "Build the Kestrel dashboard install package for testing again",
         "first_seen": utc(2026, 11, 4)}
    e = {**base, "id": 5, "list": "theirs", "text": c["text"], "first_seen": utc(2026, 11, 1)}
    [(dup, kept, _)] = rules.duplicates([c, d, e])
    assert (dup["id"], kept["id"]) == (3, 4)  # the oldest is kept; other lists are left alone


# --- applying them ---------------------------------------------------------------------------------------------------

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        yield s
    Base.metadata.drop_all(engine)


@pytest.fixture()
def client(s):
    from api.main import app

    return TestClient(app)


def thread(s, key, said, mine=(), asks=(), title=None, client_id=None):
    t = Thread(key=key, source="teams", title=title or key, last_ts=said, status="waiting_on_me", analysed_at=said,
               item_count=1, participants=[], asks=list(asks), my_commitments=[{"text": m} if isinstance(m, str) else m
                                                                               for m in mine], their_commitments=[],
               client_id=client_id)
    s.add(t)
    s.add(Item(id=f"{key}-1", source="teams", thread_key=key, from_me=True, sender_name="Loryan Strant", ts=said,
               body=(mine[0] if mine and isinstance(mine[0], str) else "ok") + " — on it"))
    s.flush()
    sync_threads(s, [t], said)
    s.commit()
    return t


def row(s, text):
    s.expire_all()
    return s.query(Followup).filter(Followup.text == text).one()


MOMENT = "Meet Nikhil in the lobby; arrival in two minutes."


def test_tidies_with_evidence_and_undo_sticks(s):
    thread(s, "m1", NOW - timedelta(days=2), mine=[MOMENT])
    assert rules.apply(s, s.query(Followup).all(), NOW)["tidied"] == 1
    s.commit()
    f = row(s, MOMENT)
    assert (f.state, f.decided_by) == ("tidied", "auto")
    e = s.query(ActionLog).filter(ActionLog.followup_id == f.id).one()
    assert (e.actor, e.action, e.from_state, e.to_state) == ("workstation", "tidied", "open", "tidied")
    assert "two minutes" in e.reason and e.evidence[0]["who"] == "You" and MOMENT in e.evidence[0]["quote"]
    undo(s, e, NOW)
    s.commit()
    rules.apply(s, s.query(Followup).all(), NOW)
    assert row(s, MOMENT).state == "open"  # I said it's still needed: not tidied again
    # ...unless what it says changes
    t = s.get(Thread, "m1")
    t.my_commitments = [{"text": MOMENT + " Bring the badge."}]
    sync_threads(s, [t], NOW)
    rules.apply(s, s.query(Followup).all(), NOW)
    assert row(s, MOMENT + " Bring the badge.").state == "tidied"


def test_my_decisions_are_never_overridden(s):
    thread(s, "m1", NOW - timedelta(days=2), mine=[MOMENT])
    f = row(s, MOMENT)
    decide(s, f, "on_hold", now=NOW)
    decide(s, f, "open", now=NOW)
    s.commit()
    assert rules.apply(s, s.query(Followup).all(), NOW)["tidied"] == 0
    assert row(s, MOMENT).state == "open"


def test_meetings_did_it_happen_or_met(s):
    said = NOW - timedelta(days=4)
    due = (NOW - timedelta(days=3)).date().isoformat()
    text = "Join a call with Rhys about the roadmap tomorrow."
    thread(s, "c1", said, mine=[{"text": text, "due": due}])
    rules.apply(s, s.query(Followup).all(), NOW)
    s.commit()
    f = row(s, text)
    assert f.state == "proposed" and f.proposal["verdict"] == "did_it_happen"
    assert "no meeting with Rhys" in f.proposal["reason"]
    # the same wording isn't asked about twice
    assert rules.apply(s, s.query(Followup).all(), NOW)["did_it_happen"] == 0

    text2 = "Join a call with Theo about the reporting changes tomorrow."
    thread(s, "c2", said, mine=[{"text": text2, "due": due}])
    s.add(Event(id="e1", subject="Reporting changes", start=NOW - timedelta(days=3), end=NOW - timedelta(days=3, hours=-1),
                attendees=[{"name": "Theo Grant", "email": "theo@example.com"}, {"name": "Loryan Strant"}]))
    s.commit()
    assert rules.apply(s, s.query(Followup).all(), NOW)["met"] == 1
    s.commit()
    f = row(s, text2)
    assert f.state == "open" and f.proposal["verdict"] == "met"  # left for step 4 to propose "done"
    assert f.proposal["evidence"][0]["quote"] == "Reporting changes"


def test_overdue_is_proposed_and_shown(s, client):
    text = "Send Jo the dashboard notes."
    thread(s, "o1", NOW - timedelta(days=5), mine=[{"text": text, "due": (NOW - timedelta(days=3)).date().isoformat()}])
    rules.apply(s, s.query(Followup).all(), NOW)
    s.commit()
    [item] = client.get("/api/asks").json()["mine"]
    assert item["state"] == "proposed" and item["proposal"]["verdict"] == "overdue"
    # "Still needed" puts it back to open, and the rules leave it alone
    client.patch(f"/api/followups/{item['id']}", json={"state": "open"})
    rules.apply(s, s.query(Followup).all(), NOW)
    s.commit()
    assert row(s, text).state == "open"


def test_duplicates_are_merged_shown_and_undone(s, client):
    a, b = "Build the Kestrel dashboard install package for Sophie", "Build the Kestrel dashboard install package for Sophie again"
    thread(s, "g1", NOW - timedelta(days=3), mine=[a], title="Anika", client_id=None)
    thread(s, "g2", NOW - timedelta(days=1), mine=[b], title="Sophie")
    assert rules.apply(s, s.query(Followup).all(), NOW)["merged"] == 1
    s.commit()
    kept, gone = row(s, a), row(s, b)
    assert gone.state == "merged" and gone.merged_into == kept.id
    # still merged after the conversation is analysed again
    sync_threads(s, [s.get(Thread, "g2")], NOW)
    s.commit()
    assert s.query(Followup).filter(Followup.thread_key == "g2").count() == 1 and row(s, b).state == "merged"

    data = client.get("/api/asks").json()
    [shown] = data["mine"]
    assert shown["text"] == a and shown["similar"] == [{"id": gone.id, "text": b, "thread": "g2", "title": "Sophie"}]
    [tidied] = data["tidied"]["mine"]
    assert tidied["merged_into"]["id"] == kept.id and tidied["reason"].startswith("The same as")

    r = client.post(f"/api/actions/{tidied['action_id']}/undo").json()
    assert row(s, b).state == "open" and row(s, b).merged_into is None
    rules.apply(s, s.query(Followup).all(), NOW)
    s.commit()
    assert row(s, b).state == "open"  # the undo sticks
    # undoing the undo merges it back into the same item
    client.post(f"/api/actions/{r['id']}/undo")
    assert row(s, b).state == "merged" and row(s, b).merged_into == kept.id


def test_run_sweeps_once_a_day_then_only_changes(s):
    thread(s, "m1", NOW - timedelta(days=2), mine=[MOMENT])
    assert rules.run(s, NOW)["followup_tidied"] == 1
    s.commit()
    thread(s, "m2", NOW - timedelta(days=2), mine=["Meet Bart at reception now."])
    # last seen before the last run and not swept again today: left until tomorrow's sweep
    assert rules.run(s, NOW + timedelta(minutes=5))["followup_tidied"] == 0
    assert rules.run(s, NOW + timedelta(days=1))["followup_tidied"] == 1
