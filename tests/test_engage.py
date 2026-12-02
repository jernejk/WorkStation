"""Viva Engage: threads I'm in, about my work, or with people I work with; the rest is left alone."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw.analyse import analyse_threads
from saw.assign import active_projects, assign_items, rebuild_threads
from saw.collect.base import Ctx, Me
from saw.collect.engage import collect_engage
from saw.db import Base, SessionLocal, engine
from saw.models import Client, Item, Project, Thread
from saw.rules import Exclusions
from saw.state import set_state

NOW = datetime.now(timezone.utc).replace(microsecond=0)
ME = Me(id="u-me", email="me@strantheavy.example", name="Pat Me", given="Pat")
ME_ID = 500


def yt(dt):
    return dt.strftime("%Y/%m/%d %H:%M:%S +0000")


def msg(mid, tid, sender, text, hours_ago, group=77, parsed=None, replied_to=None, notified=()):
    return {"id": mid, "thread_id": tid, "sender_id": sender, "replied_to_id": replied_to, "group_id": group,
            "created_at": yt(NOW - timedelta(hours=hours_ago)), "message_type": "update", "notified_user_ids": list(notified),
            "body": {"plain": text, "parsed": parsed or text}, "web_url": f"https://engage/{mid}", "liked_by": {"count": 2}}


USERS = [{"type": "user", "id": ME_ID, "full_name": "Pat Me", "email": "me@strantheavy.example"},
         {"type": "user", "id": 1, "full_name": "Stranger", "email": "stranger@strantheavy.example"},
         {"type": "user", "id": 2, "full_name": "Ravi Close", "email": "ravi@strantheavy.example"},
         {"type": "group", "id": 77, "full_name": "Copilot Community"}]

THREADS = {
    10: [msg(10, 10, ME_ID, "Bringing all my agents to the AI Day in Brisbane", 30, group=None),
         msg(11, 10, 1, "We can never have enough of you", 20, replied_to=10)],
    20: [msg(20, 20, 1, "Pat, can you share the deck?", 10, parsed="[[user:500]] can you share the deck?", notified=[ME_ID])],
    30: [msg(30, 30, 1, "Lessons from the Kestrel cowork bake-off", 8), msg(31, 30, 1, "Any questions?", 7, replied_to=30)],
    40: [msg(40, 40, 2, "Our team kicked off FY27 in Melbourne", 6)],
    50: [msg(50, 50, 1, "Has anyone here watched From?", 5), msg(51, 50, 2, "Yes! Loved it", 4.5, replied_to=50)],
    60: [msg(60, 60, 1, "Ancient history about Kestrel", 24 * 40)],
    70: [msg(70, 70, 1, "Agent 365 is now in preview", 4)],
    # I replied early on; the feed only shows the first and the latest two messages.
    80: [msg(80, 80, 1, "Where will you get your movie fix?", 9), msg(81, 80, ME_ID, "Cinema!", 8.5, replied_to=80),
         msg(82, 80, 1, "Nice", 3, replied_to=80), msg(83, 80, 1, "Same", 2, replied_to=80)],
    90: [msg(90, 90, 1, "Copilot Studio tips for makers", 3)],
}


class Fake:
    def __init__(self):
        self.calls = []

    def rest(self, server, path, queries=None):
        assert server == "engage"
        self.calls.append(path)
        refs = USERS + [{"type": "thread", "id": t, "stats": {"updates": len(m) - 1}} for t, m in THREADS.items()]
        if path == "/v3/messages/following.json":
            assert queries["threaded"] == "extended"
            starters = [THREADS[t][0] for t in (10, 20, 30, 40, 50, 60, 80)]
            ext = {str(t): THREADS[t][1:] for t in (10, 30, 50)} | {"80": THREADS[80][-2:]}
            return {"value": starters, "threaded_extended": ext, "references": refs, "meta": {"current_user_id": ME_ID}}
        if path == "/v3/messages.json":
            return {"value": [THREADS[30][0], THREADS[70][0], THREADS[90][0]], "threaded_extended": {}, "references": refs, "meta": {}}
        if path.startswith("/v3/messages/in_thread/"):
            tid = int(path.rsplit("/", 1)[1].split(".")[0])
            return {"value": list(reversed(THREADS[tid])), "references": refs, "meta": {"older_available": False}}
        raise AssertionError(path)


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": ME.email, "name": ME.name})
        session.add(Client(id=2, name="Kestrel", domains=["kestrel.example"], keywords=["kestrel"]))
        session.add_all([Project(id=11, name="Kestrel Copilot Cowork", kind="engagement", client_id=2, keywords=["cowork"]),
                         Project(id=13, name="Agent 365", kind="theme", keywords=["agent 365"])])
        # Ravi is someone I deal with a lot by email.
        for i in range(4):
            session.add(Item(id=f"mail:{i}", source="mail", thread_key=f"mail:t{i}", title="x", sender_name="Ravi",
                             sender_email="ravi@strantheavy.example", from_me=False, participants=[], ts=NOW - timedelta(days=i + 1)))
        session.commit()
        yield session


def run(s, fake, now=NOW):
    ctx = Ctx(s=s, client=fake, me=ME, excl=Exclusions(), now=now)
    collect_engage(ctx)
    items = s.query(Item).filter(Item.thread_key.in_(ctx.touched)).all()
    assign_items(s, items, active_projects(s))
    rebuild_threads(s, ctx.touched)
    s.commit()
    return ctx


def test_relevant_threads_only(s, monkeypatch):
    monkeypatch.setattr("saw.analyse.settings.llm_base_url", "")
    fake = Fake()
    ctx = run(s, fake)
    keys = {t.key: t for t in s.query(Thread).filter(Thread.source == "engage")}
    assert set(keys) == {"engage:10", "engage:20", "engage:30", "engage:40", "engage:70", "engage:80"}
    assert keys["engage:80"].meta["why"] == ["me"] and keys["engage:80"].item_count == 4
    assert not any("in_thread/50" in c for c in fake.calls)  # nothing hidden: not read
    assert keys["engage:10"].meta == {"place": "Pat Me's storyline", "why": ["me"]}
    assert keys["engage:20"].meta["why"] == ["me"] and keys["engage:20"].meta["place"] == "Copilot Community"
    assert keys["engage:30"].meta["why"] == ["topic", "interest"] and (keys["engage:30"].client_id, keys["engage:30"].project_id) == (2, 11)
    assert keys["engage:40"].meta["why"] == ["people"]
    assert keys["engage:70"].theme_ids == [13]
    assert s.get(Item, "engage:20").body == "@Pat Me can you share the deck?"  # mentions spelled out
    mine = s.get(Item, "engage:10")
    assert mine.from_me and mine.sender_email == ME.email and mine.title == "Bringing all my agents to the AI Day in Brisbane"
    assert keys["engage:10"].item_count == 2 and keys["engage:30"].title == "Lessons from the Kestrel cowork bake-off"
    # Thread 30 is in both feeds: read once.
    assert sum(1 for c in fake.calls if c.startswith("/v3/messages/in_thread/30")) == 1
    assert ctx.stats["engage_threads_stored"] == 6

    # Threads I'm not in are FYI, never "waiting on me", and don't put strangers on the People page.
    analyse_threads(s, ME)
    s.commit()
    assert s.get(Thread, "engage:30").status == "fyi" and s.get(Thread, "engage:20").status == "waiting_on_me"
    c = TestClient(app)
    rows = {t["key"]: t for t in c.get("/api/threads?source=engage&days=30").json()}
    assert rows["engage:30"]["why"] == ["topic", "interest"] and rows["engage:30"]["place"] == "Copilot Community"
    people = {p["email"] for p in c.get("/api/people").json()}
    assert "stranger@strantheavy.example" in people  # asked me something in thread 20 and replied to my post
    for i in s.query(Item).filter(Item.thread_key.in_(["engage:10", "engage:20", "engage:80"])):
        s.delete(i)
    s.commit()
    assert "stranger@strantheavy.example" not in {p["email"] for p in c.get("/api/people").json()}


def test_interests(s):
    c = TestClient(app)
    assert c.get("/api/engage/interests").json() == {"interests": ["Cowork", "Agent 365"]}
    run(s, Fake())
    assert s.get(Thread, "engage:90") is None and s.get(Thread, "engage:30").meta["why"] == ["topic", "interest"]
    assert c.put("/api/engage/interests", json={"interests": [" Copilot Studio ", "copilot studio", ""]}).json() == {
        "interests": ["Copilot Studio", "copilot studio"]}
    run(s, Fake())  # read again from the start
    assert s.get(Thread, "engage:90").meta == {"place": "Copilot Community", "why": ["interest"]}


def test_runs_are_incremental(s):
    fake = Fake()
    run(s, fake)
    fake.calls.clear()
    run(s, fake)  # too soon
    assert fake.calls == []
    later = NOW + timedelta(hours=1)
    run(s, fake, later)  # nothing new since last time: feeds read, no threads re-read
    assert fake.calls and not any("in_thread" in c for c in fake.calls)
    # A new reply in a thread I'm in is picked up.
    THREADS[10].append(msg(12, 10, 2, "Great photo", -0.5, replied_to=10))
    try:
        fake.calls.clear()
        run(s, fake, later + timedelta(hours=1))
        assert any(c.endswith("in_thread/10.json") for c in fake.calls)
        assert s.get(Thread, "engage:10").item_count == 3
    finally:
        THREADS[10].pop()
