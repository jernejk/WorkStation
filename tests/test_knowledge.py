import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-knowledge-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import ask, knowledge  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.knowledge import Fact, Feedback, profile_text, reflect, tell  # noqa: E402
from saw.models import Item, Thread  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402

# Relative to the real clock: the Learn now endpoint uses it, and fixed dates drift across week boundaries.
NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


@pytest.fixture()
def s(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(knowledge.settings, "llm_base_url", "x")
    monkeypatch.setattr(knowledge.settings, "llm_api_key", "x")
    monkeypatch.setattr(knowledge.settings, "llm_model", "x")
    with SessionLocal() as session:
        set_state(session, "me", {"email": "me@strantheavy.example", "name": "Pat Example", "given": "Pat", "title": "Director"})
        for i, days in enumerate([1, 3, 10, 40]):
            ts = NOW - timedelta(days=days)
            session.add(Thread(key=f"t{i}", source="mail", title=f"Kestrel Cowork {i}", last_ts=ts, status="fyi",
                               summary=f"Pat is leading Cowork for Kestrel ({i})", analysis_source="llm",
                               participants=[{"name": "Ravi", "email": "ravi@kestrel.example"}]))
            session.add(Item(id=f"i{i}", source="mail", thread_key=f"t{i}", title="x", from_me=True, ts=ts,
                             body="Thanks Ravi, here's the plan in three bullets. Answer first, detail after.",
                             participants=[]))
        session.commit()
        yield session


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, system, user):
        assert "NEVER record or infer health" in system
        self.prompts.append(user)
        return self.replies.pop(0) if self.replies else {}


def test_windows_walk_back_then_forward(s):
    llm = FakeLLM()
    reflect(s, now=NOW, complete=llm)  # first: the latest week of history
    p = get_state(s, knowledge.PROGRESS_KEY)
    assert p["back_until"] == (NOW - timedelta(days=7)).isoformat() and "Kestrel Cowork 0" in llm.prompts[0]
    assert "Kestrel Cowork 2" not in llm.prompts[0]
    reflect(s, now=NOW, complete=llm)  # next run: the week before
    assert "Kestrel Cowork 2" in llm.prompts[1] and "Kestrel Cowork 0" not in llm.prompts[1]
    later = NOW + timedelta(hours=25)
    s.add(Feedback(kind="status", thread_key="t0", detail={"title": "Newsletter", "from": "fyi", "to": "dismissed"},
                   created_at=NOW + timedelta(hours=2)))
    s.flush()
    reflect(s, now=later, complete=llm)  # a day on: what's new, including my changes
    assert "Changes I made by hand" in llm.prompts[2] and "Newsletter" in llm.prompts[2]
    assert get_state(s, knowledge.PROGRESS_KEY)["forward_until"] == later.isoformat()
    for _ in range(20):
        reflect(s, now=later, complete=llm)
    assert knowledge.status(s)["bootstrap_done"]
    assert reflect(s, now=later, complete=llm) == {}  # nothing due


def test_apply_new_reinforce_update_contradict(s):
    confirmed = tell(s, "Leads the Kestrel Copilot Cowork engagement", "work", "Kestrel")
    s.add(Fact(text="Prefers Teams over email for quick questions", category="preference", status="rejected"))
    s.flush()
    llm = FakeLLM({
        "new": [
            {"category": "style", "subject": None, "text": "Writes short emails that open with the answer",
             "confidence": 0.7, "evidence": ["c0", "zz"]},
            {"category": "work", "text": "Leads the Kestrel Copilot Cowork engagement.", "evidence": ["c1"]},  # dup
            {"category": "preference", "text": "Prefers Teams over email for quick questions"},  # rejected
            {"category": "nonsense", "text": "Works closely with Ravi at Kestrel", "confidence": "high"},
        ],
        "update": [{"id": confirmed.id, "text": "Leads Kestrel's Copilot Cowork rollout and training", "reason": "scope"}],
        "contradict": [{"id": confirmed.id, "reason": "someone else ran the last session"}],
    })
    stats = reflect(s, now=NOW, complete=llm)
    assert stats["knowledge_new"] == 2 and stats["knowledge_reinforced"] == 1
    facts = {f.text: f for f in s.query(Fact)}
    style = facts["Writes short emails that open with the answer"]
    assert style.status == "proposed" and style.evidence == ["t0"] and style.origin == "learned"
    assert facts["Works closely with Ravi at Kestrel"].category == "other"
    assert facts["Works closely with Ravi at Kestrel"].confidence == 0.5
    assert confirmed.times_seen == 2 and confirmed.text == "Leads the Kestrel Copilot Cowork engagement"
    assert confirmed.meta["disputed"] == "someone else ran the last session"
    change = facts["Leads Kestrel's Copilot Cowork rollout and training"]
    assert change.status == "proposed" and change.meta["supersedes"] == confirmed.id
    assert s.query(Fact).filter(Fact.status == "rejected").count() == 1


def test_profile_and_ask(s):
    assert profile_text(s) == ""
    tell(s, "Director in the Modern Work practice", "role")
    tell(s, "Leads Kestrel Copilot Cowork", "work", "Kestrel")
    s.add(Fact(text="Unconfirmed guess", category="work", status="proposed"))
    s.flush()
    text = profile_text(s)
    assert text.startswith("Role and responsibilities:") and "Unconfirmed" not in text
    assert "What you know about Pat" in ask.system_prompt(get_state(s, "me"), text)
    out = ask.run_tool(s, "remember", {"text": "Prefers meetings after 10am", "category": "preference", "subject": ""})
    assert "Prefers meetings after 10am" in out
    f = s.query(Fact).filter(Fact.text == "Prefers meetings after 10am").one()
    assert (f.status, f.origin, f.subject) == ("confirmed", "told", None)
    # Telling something close to an existing fact replaces it rather than duplicating.
    tell(s, "Prefers meetings after 10am, never before", "preference")
    assert s.query(Fact).filter(Fact.category == "preference").count() == 1


def test_api_and_feedback(s):
    from api.main import app

    c = TestClient(app)
    old = tell(s, "Leads Kestrel Copilot Cowork", "work")
    s.add_all([
        Fact(text="Runs Cowork training", category="work", status="proposed", evidence=["t0", "gone"]),
        Fact(text="Leads Kestrel Cowork rollout and training", category="work", status="proposed",
             meta={"supersedes": old.id}),
    ])
    s.commit()
    data = c.get("/api/knowledge").json()
    by = {f["text"]: f for f in data["facts"]}
    assert by["Runs Cowork training"]["evidence"] == [{"key": "t0", "title": "Kestrel Cowork 0"}]
    assert by["Leads Kestrel Cowork rollout and training"]["replaces"] == "Leads Kestrel Copilot Cowork"
    assert data["status"]["counts"] == {"proposed": 2, "confirmed": 1, "past": 0, "rejected": 0}

    assert c.post("/api/knowledge/accept-all").json() == {"accepted": 1}  # the change needs its own look
    change = by["Leads Kestrel Cowork rollout and training"]["id"]
    c.patch(f"/api/knowledge/facts/{change}", json={"status": "confirmed"})
    texts = {f["text"]: f["status"] for f in c.get("/api/knowledge").json()["facts"]}
    assert texts == {"Runs Cowork training": "confirmed", "Leads Kestrel Cowork rollout and training": "confirmed"}
    assert c.patch(f"/api/knowledge/facts/{change}", json={"category": "bogus"}).status_code == 422
    new = c.post("/api/knowledge/facts", json={"text": "Based in Sydney office", "category": "other"}).json()
    c.delete(f"/api/knowledge/facts/{new['id']}")
    assert all(f["text"] != "Based in Sydney office" for f in c.get("/api/knowledge").json()["facts"])

    # What I change by hand is recorded as a signal.
    c.patch("/api/threads/t0", json={"status": "dismissed"})
    c.post("/api/threads/bulk", json={"keys": ["t1", "t2"], "status": "done"})
    fb = s.query(Feedback).order_by(Feedback.id).all()
    assert [(f.thread_key, f.kind, f.detail["to"]) for f in fb] == [("t0", "status", "dismissed"),
                                                                    ("t1", "status", "done"), ("t2", "status", "done")]


def test_learn_now_endpoint(s, monkeypatch):
    from api import knowledge as api_knowledge
    from api.main import app

    calls = []
    monkeypatch.setattr("saw.analyse.complete_json", lambda system, user: calls.append(user) or {
        "new": [{"category": "work", "text": "Leads Kestrel Cowork", "evidence": ["c0"]}]})
    monkeypatch.setattr(api_knowledge.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: target()})())
    c = TestClient(app)
    c.post("/api/knowledge/learn")
    st = c.get("/api/knowledge").json()
    assert len(calls) == 2 and not st["status"]["running"]  # the third week is empty: no call and st["status"]["last_run"]
    assert [f["text"] for f in st["facts"]] == ["Leads Kestrel Cowork"]


def test_past_facts_are_history_not_current(s):
    from api.main import app
    from saw.knowledge import _apply

    c = TestClient(app)
    f = c.post("/api/knowledge/facts", json={"text": "Works with Johnathon to provide ongoing support to CFS", "category": "work"}).json()
    assert c.patch(f"/api/knowledge/facts/{f['id']}", json={"status": "past", "ended": "September 2026"}).json() == {"ok": True}
    fact = s.get(Fact, f["id"])
    s.refresh(fact)
    assert fact.status == "past" and fact.meta["ended"] == "September 2026"
    text = profile_text(s)
    assert "No longer true" in text and "CFS" in text and "ended September 2026" in text
    # Conversation analysis only gets current facts.
    assert "CFS" not in profile_text(s, ("work",))
    # The model re-proposing it (or reinforcing it) doesn't bring it back as current.
    out = _apply(s, {"new": [{"category": "work", "text": "Works with Johnathon to provide ongoing support to CFS."}],
                     "reinforce": [{"id": f["id"]}]}, {}, NOW, False)
    assert out["new"] == 0 and out["reinforced"] == 0
    assert c.patch(f"/api/knowledge/facts/{f['id']}", json={"status": "confirmed"}).json() == {"ok": True}
    s.refresh(fact)
    assert fact.status == "confirmed" and "ended" not in fact.meta
