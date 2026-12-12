import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text
os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-topics-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import topics  # noqa: E402
from saw import rematch  # noqa: E402
from saw.assign import reassign_all, rebuild_threads  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Client, Item, Project, Thread  # noqa: E402
from saw.rules import match  # noqa: E402
from saw.schedule import ScheduledItem  # noqa: E402
from saw.state import get_state  # noqa: E402

NOW = datetime.now(timezone.utc)

MERIDIAN = NS(id=1, domains=["meridian.example"], keywords=["meridian"])
SAPOL = NS(id=2, domains=["police.state.example"], keywords=[])
Q7 = NS(id=10, name="Q7 Transformation", kind="engagement", client_id=1, domains=[], keywords=["q7"])
AVEPOINT = NS(id=11, name="AvePoint", kind="opportunity", client_id=1, domains=[], keywords=["avepoint"])
SP_MIG = NS(id=12, name="SharePoint migration", kind="opportunity", client_id=2, domains=[], keywords=["sharepoint migration"])
AGENT365 = NS(id=13, name="Agent 365", kind="theme", client_id=None, domains=[], keywords=["agent 365", "agent365"])
LEGACY = NS(id=14, name="SALTBUSH", kind="engagement", client_id=None, domains=["saltbush.example"], keywords=[])
TOPICS = [Q7, AVEPOINT, SP_MIG, AGENT365, LEGACY]
CLIENTS = [MERIDIAN, SAPOL]


@pytest.mark.parametrize("text,emails,expected", [
    # The client's own topic wins on keywords.
    ("Q7 licence issue", ["x@meridian.example"], (1, 10, [])),
    ("AvePoint pitch", ["x@meridian.example"], (1, 11, [])),
    # A client with one topic: any of its mail lands there.
    ("Catch-up", ["x@police.state.example"], (2, 12, [])),
    # Two topics and nothing to choose between them: client only.
    ("Catch-up", ["x@meridian.example"], (1, None, [])),
    # Client by keyword (an internal email about Meridian).
    ("Meridian status for Q7", ["me@strantheavy.example"], (1, 10, [])),
    # A topic brings its client.
    ("SharePoint migration estimate", ["me@strantheavy.example"], (2, 12, [])),
    # Themes are tags, never the main topic.
    ("Agent 365 rollout", ["me@strantheavy.example"], (None, None, [13])),
    ("Agent365 for Q7", ["x@meridian.example"], (1, 10, [13])),
    # Topics with their own domains still work (pre-client setup).
    ("hello", ["x@saltbush.example"], (None, 14, [])),
    ("lunch?", ["me@strantheavy.example"], (None, None, [])),
    # Meridian mail mentioning another client's topic stays with Meridian.
    ("Our SharePoint migration lessons", ["x@meridian.example"], (1, None, [])),
    # An internal mail that names Meridian but is about State Police's topic goes to State Police.
    ("Meridian did a SharePoint migration too", ["me@strantheavy.example"], (2, 12, [])),
])
def test_match(text, emails, expected):
    m = match(TOPICS, CLIENTS, text, emails)
    assert (m.client_id, m.topic_id, m.theme_ids) == expected


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add_all([Client(id=1, name="Meridian", domains=["meridian.example"], keywords=["meridian"]),
                   Client(id=2, name="State Police", domains=["police.state.example"], keywords=[])])
        s.add_all([
            Project(id=10, name="Q7 Transformation", kind="engagement", client_id=1, keywords=["q7"]),
            Project(id=11, name="AvePoint", kind="opportunity", client_id=1, keywords=["avepoint"]),
            Project(id=12, name="SharePoint migration", kind="opportunity", client_id=2, keywords=["sharepoint migration"]),
            Project(id=13, name="Agent 365", kind="theme", keywords=["agent 365"]),
        ])
        s.flush()
        if engine.dialect.name == "postgresql":
            # Explicit ids don't move Postgres's sequences; without this the next new client is id 1 again.
            for table in ("client", "project"):
                s.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT MAX(id) FROM {table}))"))

        def item(id_, key, title, email, body="", hours=1):
            return Item(id=id_, source="mail", thread_key=key, title=title, sender_name=email.split("@")[0],
                        sender_email=email, ts=NOW - timedelta(hours=hours), body=body, participants=[])

        s.add_all([
            item("1", "mail:q7", "Q7 licences", "a@meridian.example", "Agent 365 too", hours=3),
            item("2", "mail:q7", "RE: Q7 licences", "b@meridian.example", hours=2),
            item("3", "mail:sapol", "Catch-up", "c@police.state.example"),
            item("4", "mail:a365", "Agent 365 pricing", "d@strantheavy.example"),
            item("5", "mail:misc", "Lunch", "e@strantheavy.example"),
        ])
        s.commit()
        reassign_all(s)
        s.commit()
        yield s


def test_rollup(db):
    q7, sapol, a365, misc = (db.get(Thread, k) for k in ("mail:q7", "mail:sapol", "mail:a365", "mail:misc"))
    assert (q7.client_id, q7.project_id, q7.theme_ids) == (1, 10, [13])
    assert (sapol.client_id, sapol.project_id) == (2, 12)
    assert (a365.client_id, a365.project_id, a365.theme_ids) == (None, None, [13])
    assert (misc.client_id, misc.project_id, misc.theme_ids) == (None, None, [])
    # Pinning a topic brings its client; pinning a client holds against re-matching.
    misc.project_id, misc.project_locked = 12, True
    rebuild_threads(db, {"mail:misc"})
    assert misc.client_id == 2
    misc.client_id, misc.client_locked = 1, True
    rebuild_threads(db, {"mail:misc"})
    assert misc.client_id == 1


def test_topic_counts_leave_out_parked_conversations(db):
    from api.main import app

    db.get(Thread, "mail:q7").status = "waiting_on_me"
    db.get(Project, 10).pin_home = True
    db.add(ScheduledItem(kind="remind", thread_key="mail:q7", start_at=NOW + timedelta(days=1),
                         tz="UTC", created_at=NOW, updated_at=NOW))
    db.commit()
    api = TestClient(app)
    overview = api.get("/api/projects").json()
    topic = next(p for p in overview["projects"] if p["id"] == 10)
    client = next(c for c in overview["clients"] if c["id"] == 1)
    detail = api.get("/api/projects/10").json()
    assert detail["parked"] == ["mail:q7"] and detail["threads"][0]["key"] == "mail:q7"
    assert api.get("/api/today").json()["counts"]["needs_me"] == 0
    for summary in (topic, client, detail["summary"], api.get("/api/pinned").json()["home"][0]):
        assert summary["active_threads"] == summary["waiting_on_me"] == 0
        assert summary["sources"] == {} and summary["last_activity"]


def test_api(db):
    from api.main import app

    c = TestClient(app)
    overview = c.get("/api/projects").json()
    kinds = {p["name"]: (p["kind"], p["client"]) for p in overview["projects"]}
    assert kinds["Agent 365"] == ("theme", None) and kinds["AvePoint"] == ("opportunity", "Meridian")
    meridian = next(x for x in overview["clients"] if x["name"] == "Meridian")
    assert meridian["kind"] == "client" and sorted(meridian["topic_ids"]) == [10, 11] and meridian["active_threads"] == 1
    assert overview["unassigned"]["active_threads"] == 2  # a365 and misc have no client and no topic

    theme = c.get("/api/projects/13").json()
    assert theme["kind"] == "theme" and {t["key"] for t in theme["threads"]} == {"mail:q7", "mail:a365"}
    client = c.get("/api/clients/1").json()
    assert {t["key"] for t in client["threads"]} == {"mail:q7"} and {t["name"] for t in client["topics"]} == {"Q7 Transformation", "AvePoint"}

    t = c.get("/api/threads", params={"days": 30, "project_id": 10}).json()[0]
    assert t["client"] == "Meridian" and t["project_kind"] == "engagement" and t["themes"] == [{"id": 13, "name": "Agent 365"}]
    assert {x["key"] for x in c.get("/api/threads", params={"days": 30, "project_id": 13}).json()} == {"mail:q7", "mail:a365"}
    assert [x["key"] for x in c.get("/api/threads", params={"days": 30, "client_id": 2}).json()] == ["mail:sapol"]

    # Drawer: pin a client, then let WorkStation decide again.
    r = c.patch("/api/threads/mail:misc", json={"client_id": 2}).json()
    assert r["client"] == "State Police" and r["client_locked"]
    r = c.patch("/api/threads/mail:misc", json={"unlock_client": True}).json()
    assert r["client"] is None and not r["client_locked"]
    # Bulk: a topic brings its client.
    c.post("/api/threads/bulk", json={"keys": ["mail:misc", "mail:a365"], "project_id": 11})
    assert {x["key"] for x in c.get("/api/threads", params={"days": 30, "client_id": 1}).json()} == {"mail:q7", "mail:misc", "mail:a365"}

    # Settings: a new client re-matches existing mail.
    assert c.post("/api/config/projects", json={"name": "x", "kind": "nope"}).status_code == 422
    cid = c.post("/api/config/clients", json={"name": "Strant Heavy internal", "domains": ["StrantHeavy.example "]}).json()["id"]
    assert next(x for x in c.get("/api/config/clients").json() if x["id"] == cid)["domains"] == ["strantheavy.example"]
    assert rematch.wait(30)  # matching again happens in the background (#142)
    db.expire_all()
    assert db.get(Thread, "mail:a365").client_id == 1  # still pinned via the bulk topic move
    assert db.get(Item, "5").client_id == cid


def test_suggestions(db, monkeypatch):
    from api.main import app

    for i in range(6):
        db.add(Thread(key=f"mail:u{i}", source="mail", title=f"Fabric POC {i}", last_ts=NOW - timedelta(days=1),
                      analysis_source="llm", summary="Fabric proof of concept for Contoso", status="fyi",
                      participants=[{"email": f"p{i}@contoso.com"}]))
        db.add(Item(id=f"u{i}", source="mail", thread_key=f"mail:u{i}", title=f"Fabric POC {i}", sender_name="P",
                    sender_email=f"p{i}@contoso.com", ts=NOW - timedelta(days=1), body="Fabric POC next steps",
                    participants=[]))
    db.commit()
    monkeypatch.setattr(topics.settings, "llm_base_url", "x")
    monkeypatch.setattr(topics.settings, "llm_api_key", "x")
    monkeypatch.setattr(topics.settings, "llm_model", "x")
    seen = {}

    def fake(system, user):
        seen["user"] = user
        return {"suggestions": [
            {"name": "Contoso Fabric POC", "kind": "opportunity", "client": "Contoso", "client_domains": ["contoso.com"],
             "keywords": ["Fabric POC"], "description": "A Fabric proof of concept.", "reason": "Six threads.",
             "examples": ["c0", "c1", "c9"]},
            {"name": "Q7 Transformation", "kind": "engagement", "examples": ["c0", "c1"]},  # exists
            {"name": "One-off", "kind": "event", "examples": ["c2"]},  # not recurring
            {"name": "Meridian Copilot", "kind": "wrong", "client": "meridian", "examples": ["c3", "c4"]},
        ]}

    monkeypatch.setattr(topics, "complete_json", fake)
    stats = topics.suggest_topics(db)
    db.commit()
    assert stats == {"topics_suggested": 2}
    assert "Existing topics: " in seen["user"] and "Q7 Transformation [engagement]" in seen["user"]
    assert topics.suggest_topics(db) == {}  # once a day

    c = TestClient(app)
    sugs = {s["name"]: s for s in c.get("/api/projects").json()["suggestions"]}
    fab, meridian = sugs["Contoso Fabric POC"], sugs["Meridian Copilot"]
    assert fab["suggestion"]["new_client"] == {"name": "Contoso", "domains": ["contoso.com"]}
    assert len(fab["suggestion"]["examples"]) == 2 and fab["keywords"] == ["fabric poc"]
    assert meridian["client"] == "Meridian" and meridian["kind"] == "engagement"
    assert all(p["name"] not in sugs for p in c.get("/api/config/projects").json())

    c.post(f"/api/config/projects/{fab['id']}/accept")
    assert rematch.wait(30)
    db.expire_all()
    contoso = db.query(Client).filter(Client.name == "Contoso").one()
    assert db.get(Project, fab["id"]).client_id == contoso.id
    assert db.get(Thread, "mail:u0").project_id == fab["id"]

    c.delete(f"/api/config/projects/{meridian['id']}")
    assert get_state(db, topics.REJECTED_KEY) == ["Meridian Copilot"]
    assert c.get("/api/projects").json()["suggestions"] == []


def test_rollup_keeps_topic_consistent_with_client(db):
    # Mostly Meridian mail, with one message that mentions State Police's topic: the thread stays Meridian, no topic.
    db.add_all([
        Item(id="x1", source="chat", thread_key="chat:mix", title="Chat", sender_name="a", sender_email="a@meridian.example",
             ts=NOW - timedelta(hours=3), body="hello", participants=[]),
        Item(id="x2", source="chat", thread_key="chat:mix", title="Chat", sender_name="b", sender_email="b@meridian.example",
             ts=NOW - timedelta(hours=2), body="morning", participants=[]),
        Item(id="x3", source="chat", thread_key="chat:mix", title="Chat", sender_name="me", sender_email="me@strantheavy.example",
             ts=NOW - timedelta(hours=1), body="Like the SharePoint migration we scoped", participants=[]),
    ])
    db.flush()
    reassign_all(db)
    th = db.get(Thread, "chat:mix")
    assert db.get(Item, "x3").project_id == 12
    assert (th.client_id, th.project_id) == (1, None)


# ---------------------------------------------------------------- Find topics now (#190)

def _llm(monkeypatch):
    for k in ("llm_base_url", "llm_api_key", "llm_model"):
        monkeypatch.setattr(topics.settings, k, "x")


def _unassigned(db, n, days_ago=1):
    for i in range(n):
        db.add(Thread(key=f"mail:f{days_ago}-{i}", source="mail", title=f"Fabric POC {i}", last_ts=NOW - timedelta(days=days_ago),
                      analysis_source="llm", summary="Fabric proof of concept", status="fyi", participants=[]))
    db.commit()


@pytest.fixture()
def client(monkeypatch):
    from api.main import app

    monkeypatch.setattr(topics, "_asked_at", 0.0)
    monkeypatch.setattr(topics, "_find", {"status": "idle", "started_at": None, "finished_at": None, "outcome": None})
    yield TestClient(app)
    assert topics.wait_found()


def find(c) -> dict:
    r = c.post("/api/topics/find")
    assert r.status_code == 200, r.text
    assert topics.wait_found()
    job = c.get("/api/topics/find").json()
    assert job["status"] == "done"
    return job["outcome"]


def test_find_topics_now_looks_further_back_and_says_what_it_found(db, monkeypatch, client):
    _llm(monkeypatch)
    _unassigned(db, 6, days_ago=40)  # older than the daily run looks
    seen = {}

    def fake(system, user):
        seen["user"] = user
        return {"suggestions": [{"name": "Contoso Fabric POC", "kind": "opportunity", "examples": ["c0", "c1"]}]}

    monkeypatch.setattr(topics, "complete_json", fake)
    assert topics.suggest_topics(db, force=True) == {"topics_suggested": 0}  # the daily run doesn't reach them
    assert "user" not in seen

    out = find(client)
    assert (out["result"], out["suggested"], out["days"], out["waiting"]) == ("suggested", 1, 60, 1)
    assert "last 60 days" in seen["user"]
    body = client.get("/api/projects").json()
    assert [s["name"] for s in body["suggestions"]] == ["Contoso Fabric POC"] and body["max_pending"] == topics.MAX_PENDING

    # The AI model has just been asked, so not again for a few minutes.
    r = client.post("/api/topics/find")
    assert r.status_code == 429 and "Try again in 5 minutes" in r.json()["detail"]


def test_find_topics_now_with_suggestions_waiting_points_to_them(db, monkeypatch, client):
    _llm(monkeypatch)
    _unassigned(db, 6)
    for i in range(topics.MAX_PENDING):
        db.add(Project(name=f"Waiting {i}", kind="engagement", active=False, suggested=True, keywords=[], domains=[]))
    db.commit()
    monkeypatch.setattr(topics, "complete_json", lambda system, user: pytest.fail("the AI model shouldn't be asked"))

    out = find(client)
    assert (out["result"], out["waiting"], out["suggested"]) == ("waiting", topics.MAX_PENDING, 0)
    assert find(client)["result"] == "waiting"  # nothing was asked of the model, so no wait before trying again


def test_find_topics_now_says_when_theres_too_little(db, monkeypatch, client):
    _llm(monkeypatch)
    _unassigned(db, 2)
    out = find(client)
    assert (out["result"], out["conversations"], out["needed"]) == ("too_few", 2, topics.MIN_THREADS)


def test_find_topics_now_says_why_the_model_failed(db, monkeypatch, client):
    _llm(monkeypatch)
    _unassigned(db, 6)

    def broken(system, user):
        raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(topics, "complete_json", broken)
    out = find(client)
    assert out["result"] == "failed" and "Too Many Requests" in out["error"]
    assert topics.suggest_topics(db, force=True) == {"topics_suggested": 0, "topics_suggest_error": 1}  # daily: as before


def test_find_topics_now_needs_a_model(db, monkeypatch, client):
    monkeypatch.setattr(topics.settings, "llm_base_url", "")
    assert find(client)["result"] == "no_model"


def test_one_suggestion_run_at_a_time(db, monkeypatch, client):
    _llm(monkeypatch)
    _unassigned(db, 6)
    monkeypatch.setattr(topics, "complete_json", lambda system, user: pytest.fail("nothing should run"))
    assert topics._running.acquire(blocking=False)
    try:
        assert topics.suggest_topics(db, force=True) == {}  # the daily run steps aside for Find topics now
        r = client.post("/api/topics/find")
        assert r.status_code == 429 and "already" in r.json()["detail"]
    finally:
        topics._running.release()


def test_topic_decision_dates_come_from_evidence_not_a_later_reply(db):
    from api.main import app
    from saw.analyse import _apply

    thread = db.get(Thread, "mail:q7")
    first, reply = db.get(Item, "1"), db.get(Item, "2")
    first.body, first.ts = "We agreed to start in March.", NOW - timedelta(days=14)
    reply.body = "Thanks!"
    _apply(thread, {"decisions": [
        {"text": "Start in March", "msg": "m1", "quote": "agreed to start in March", "date": "2000-01-01"},
        {"text": "Wrong message", "msg": "m2", "quote": "start in March"},
        {"text": "Missing message", "msg": "m9", "quote": "start in March"},
        "Legacy decision",
    ]}, [first, reply])
    db.commit()
    detail = TestClient(app).get("/api/projects/10").json()
    decisions = {d["text"]: d for d in detail["loops"]["decisions"]}
    dated = decisions.pop("Start in March")
    assert datetime.fromisoformat(dated["decided_at"]) == NOW - timedelta(days=14)
    assert dated["ts"] != dated["decided_at"]
    assert len(decisions) == 3 and all(d["decided_at"] is None and d["ts"] for d in decisions.values())
    assert all(isinstance(d, str) for d in thread.decisions)
