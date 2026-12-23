import json
import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-ask-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import ask  # noqa: E402
from saw.db import Base, engine, session_scope  # noqa: E402
from saw.models import Event, Item, Project, Thread  # noqa: E402

pytestmark = pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="unit tests need a SQLite database")

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def no_real_naming(monkeypatch):
    """Never call the real model to name a conversation; tests that check naming stub it themselves."""
    monkeypatch.setattr(ask, "_name_model", lambda system, user: {})


@pytest.fixture()
def seeded():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_scope() as s:
        s.add(Project(id=1, name="Kestrel", domains=["kestrel.example"], keywords=[]))
        s.add(
            Thread(
                key="mail:abc", source="mail", title="Kestrel SOW review", last_ts=NOW - timedelta(hours=2),
                item_count=1, status="waiting_on_me", project_id=1, summary="Jo needs the SOW reviewed by Friday.",
                asks=[{"text": "Review the SOW", "from": "Jo"}], importance=4, participants=[],
            )
        )
        s.add(
            Thread(
                key="chat:xyz", source="chat", title="Budget chat", last_ts=NOW - timedelta(days=1),
                item_count=1, status="waiting_on_others", summary="Waiting on Sam for numbers.", participants=[],
            )
        )
        s.add(Item(id="i1", source="mail", thread_key="mail:abc", sender_name="Jo", ts=NOW - timedelta(hours=2),
                   body="Can you look at the statement of work please?", participants=[]))
        s.add(Event(id="e1", subject="Kestrel weekly", start=NOW + timedelta(hours=1), end=NOW + timedelta(hours=2),
                    project_id=1, attendees=[]))
        s.add(Event(id="e2", subject="Dentist", start=NOW + timedelta(hours=3), end=NOW + timedelta(hours=4),
                    personal=True, attendees=[]))
    yield
    Base.metadata.drop_all(engine)


def test_search_conversations_matches_item_body(seeded):
    with session_scope() as s:
        out = ask.search_conversations(s, query="statement of work")
    assert [r["key"] for r in out["results"]] == ["mail:abc"]


def test_list_open_items_and_project(seeded):
    with session_scope() as s:
        needs = ask.list_open_items(s, kind="needs_me")
        waiting = ask.list_open_items(s, kind="waiting_on_others")
        proj = ask.get_project(s, "kes")
    assert needs["results"][0]["key"] == "mail:abc"
    assert waiting["results"][0]["key"] == "chat:xyz"
    assert proj["topic_or_client"] == "Kestrel (engagement)" and proj["open_asks_of_me"][0]["text"] == "Review the SOW"
    assert proj["upcoming_meetings"][0]["subject"] == "Kestrel weekly"


def test_calendar_hides_personal_and_conversation_reads(seeded):
    today = NOW.astimezone(ask._tz()).date()
    with session_scope() as s:
        cal = ask.get_calendar(s, (today - timedelta(days=1)).isoformat(), (today + timedelta(days=1)).isoformat())
        conv = ask.get_conversation(s, "mail:abc")
        missing = ask.get_conversation(s, "nope")
    subjects = [e["subject"] for e in cal["events"]]
    assert "Dentist" not in subjects and "Private appointment" in subjects
    assert conv["messages"][0]["sender"] == "Jo"
    assert "error" in missing


def test_run_tool_truncates_and_wraps_errors(seeded):
    with session_scope() as s:
        assert "Unknown tool" in ask.run_tool(s, "send_mail", {})
        assert "Bad arguments" in ask.run_tool(s, "get_conversation", {"nope": 1})
    assert len(ask._compact("x" * 20000)) <= ask.MAX_TOOL_OUTPUT


def test_chat_streams_status_and_persists(seeded, monkeypatch):
    calls = []

    def fake_model(items):
        calls.append(items)
        if len(calls) == 1:
            return {"output": [{"type": "function_call", "name": "list_open_items", "call_id": "c1",
                                "arguments": json.dumps({"kind": "needs_me"})}]}
        assert items[-1]["type"] == "function_call_output" and "mail:abc" in items[-1]["output"]
        return {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": "Review the SOW: [Kestrel SOW review](thread:mail:abc)"}]}]}

    monkeypatch.setattr(ask, "call_model", fake_model)
    from api.main import app

    with TestClient(app) as client:
        sid = client.post("/api/ask/sessions", json={}).json()["id"]
        with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": "What needs me today?"}) as r:
            assert r.headers["content-type"].startswith("text/event-stream")
            body = "".join(r.iter_text())
        assert "event: status" in body and "Checking what needs you" in body
        assert "event: message" in body and body.rstrip().endswith("data: {}")
        detail = client.get(f"/api/ask/sessions/{sid}").json()
        assert detail["session"]["title"] == "What needs me today?"
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
        assert detail["messages"][1]["steps"][0]["tool"] == "list_open_items"

        # second turn carries history
        with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": "And after that?"}) as r:
            "".join(r.iter_text())
        roles = [i.get("role") for i in calls[2] if "role" in i]
        assert roles == ["system", "user", "assistant", "user"]

        assert client.delete(f"/api/ask/sessions/{sid}").json() == {"ok": True}
        assert client.get(f"/api/ask/sessions/{sid}").status_code == 404


def test_chat_reports_errors_as_events(seeded, monkeypatch):
    def boom(items):
        raise RuntimeError("model down")

    monkeypatch.setattr(ask, "call_model", boom)
    from api.main import app

    with TestClient(app) as client:
        sid = client.post("/api/ask/sessions", json={"thread_key": "mail:abc"}).json()["id"]
        with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": "Hi"}) as r:
            body = "".join(r.iter_text())
    assert "event: error" in body and "model down" in body and "event: done" in body


def _ask(client, sid, text):
    with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": text}) as r:
        return "".join(r.iter_text())


def test_chat_says_when_the_model_is_busy(seeded, monkeypatch):
    import httpx

    from api.main import app
    from saw import llm_call
    from saw.config import settings

    replies = [httpx.Response(429, headers={"Retry-After": "20"}), httpx.Response(200, json={"output_text": "All clear."})]
    real = httpx.Client
    monkeypatch.setattr(llm_call.time, "sleep", lambda _s: None)
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(lambda _r: replies.pop(0)), **kw))
    with TestClient(app) as client:  # starting up loads the saved model settings, so these come after it
        monkeypatch.setattr(settings, "llm_base_url", "https://example.test/openai/v1")
        monkeypatch.setattr(settings, "llm_model", "gpt-test")
        monkeypatch.setattr(settings, "llm_api_key", "k")
        body = _ask(client, client.post("/api/ask/sessions", json={}).json()["id"], "Anything urgent?")
    busy = body.index('event: waiting\ndata: {"text": "The AI model is busy. Trying again in 20 seconds…"}')
    assert busy < body.index('event: waiting\ndata: {"text": null}') < body.index("event: message")


def test_asking_again_after_a_failure_doesnt_repeat_the_question(seeded, monkeypatch):
    import httpx

    from api.main import app

    asked = []

    def model(items):
        asked.append([i["content"] for i in items if i.get("role") == "user"])
        if len(asked) == 1:
            raise httpx.ReadTimeout("it took longer than 2 minutes")
        return {"output_text": "The SOW review."}

    monkeypatch.setattr(ask, "call_model", model)
    with TestClient(app) as client:
        sid = client.post("/api/ask/sessions", json={}).json()["id"]
        assert "The AI model didn't answer: it took longer than 2 minutes." in _ask(client, sid, "What's due?")
        assert "event: message" in _ask(client, sid, "What's due?")
        _ask(client, sid, "What's due?")  # answered by now, so this is a new question
        messages = client.get(f"/api/ask/sessions/{sid}").json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert asked == [["What's due?"], ["What's due?"], ["What's due?", "What's due?"]]


def test_a_question_being_answered_isnt_answered_twice(seeded, monkeypatch):
    from api.main import app

    during = {}

    def model(items):
        client = TestClient(app)
        during["answering"] = client.get(f"/api/ask/sessions/{sid}").json()["answering"]
        during["again"] = client.post(f"/api/ask/sessions/{sid}/messages", json={"content": "What's due?"})
        return {"output_text": "The SOW review."}

    monkeypatch.setattr(ask, "call_model", model)
    with TestClient(app) as client:
        sid = client.post("/api/ask/sessions", json={}).json()["id"]
        _ask(client, sid, "What's due?")
        after = client.get(f"/api/ask/sessions/{sid}").json()
    assert during["answering"] is True and during["again"].status_code == 409
    assert after["answering"] is False and [m["role"] for m in after["messages"]] == ["user", "assistant"]


def test_rename_keeps_your_name(seeded, monkeypatch):
    monkeypatch.setattr(ask, "call_model", lambda items: {"output": [{"type": "message", "content": [
        {"type": "output_text", "text": "Done."}]}]})
    from api.main import app

    with TestClient(app) as client:
        sid = client.post("/api/ask/sessions", json={}).json()["id"]
        assert client.get(f"/api/ask/sessions/{sid}").json()["session"]["title_by"] == "auto"
        out = client.patch(f"/api/ask/sessions/{sid}", json={"title": "  Kestrel   SOW\nnotes  "}).json()
        assert out["title"] == "Kestrel SOW notes" and out["title_by"] == "user"
        # Named before the first question: the question doesn't replace it.
        with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": "What needs me today?"}) as r:
            "".join(r.iter_text())
        assert client.get(f"/api/ask/sessions/{sid}").json()["session"]["title"] == "Kestrel SOW notes"
        assert client.patch(f"/api/ask/sessions/{sid}", json={"title": "   "}).status_code == 422
        assert client.patch(f"/api/ask/sessions/{sid}", json={"title": "x" * 300}).json()["title"] == "x" * 200
        assert client.patch("/api/ask/sessions/99999", json={"title": "Nope"}).status_code == 404


def _say(text):
    return lambda items: {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


def test_model_names_after_first_and_third_answers(seeded, monkeypatch):
    from saw.config import settings

    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: True))
    monkeypatch.setattr(ask, "call_model", _say("Here's the summary."))
    seen = []

    def namer(system, user):
        seen.append(user)
        return {"title": ["“Kestrel SOW review.”", "Kestrel SOW and budget follow-up"][len(seen) - 1]}

    monkeypatch.setattr(ask, "_name_model", namer)
    from api.main import app

    with TestClient(app) as client:
        sid = client.post("/api/ask/sessions", json={}).json()["id"]
        titles = []
        for q in ("I've been asked to look at the statement of work for Kestrel, what do I need to know?", "And Sam?",
                  "What about the budget?", "Anything else?"):
            with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": q}) as r:
                body = "".join(r.iter_text())
            titles.append(client.get(f"/api/ask/sessions/{sid}").json()["session"])
        # Named after answer 1 (quotes and full stop stripped), kept after 2, renamed after 3, kept after 4.
        assert [t["title"] for t in titles] == ["Kestrel SOW review", "Kestrel SOW review",
                                                "Kestrel SOW and budget follow-up", "Kestrel SOW and budget follow-up"]
        assert titles[0]["title_by"] == "model" and len(seen) == 2
        assert "Me: What about the budget?" in seen[1] and "WorkStation: Here's the summary." in seen[1]
        assert body.count("event: session") == 1  # the last turn didn't rename, so no second session event


def test_model_never_replaces_your_name_and_failures_are_quiet(seeded, monkeypatch):
    from saw.config import settings

    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: True))
    monkeypatch.setattr(ask, "call_model", _say("OK."))
    calls = []
    monkeypatch.setattr(ask, "_name_model", lambda system, user: calls.append(1) or {"title": "Model name"})
    from api.main import app

    with TestClient(app) as client:
        mine = client.post("/api/ask/sessions", json={}).json()["id"]
        client.patch(f"/api/ask/sessions/{mine}", json={"title": "My name"})
        with client.stream("POST", f"/api/ask/sessions/{mine}/messages", json={"content": "Hi"}) as r:
            "".join(r.iter_text())
        assert client.get(f"/api/ask/sessions/{mine}").json()["session"]["title"] == "My name" and not calls

        def boom(system, user):
            raise RuntimeError("model down")

        monkeypatch.setattr(ask, "_name_model", boom)
        other = client.post("/api/ask/sessions", json={}).json()["id"]
        with client.stream("POST", f"/api/ask/sessions/{other}/messages", json={"content": "What needs me today?"}) as r:
            body = "".join(r.iter_text())
        assert "event: error" not in body and "event: message" in body
        s = client.get(f"/api/ask/sessions/{other}").json()["session"]
        assert s["title"] == "What needs me today?" and s["title_by"] == "auto"


def test_no_naming_without_a_model(seeded, monkeypatch):
    from saw.config import settings

    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: False))
    monkeypatch.setattr(ask, "_name_model", lambda system, user: pytest.fail("shouldn't be called"))
    with session_scope() as s:
        a = ask.AskSession(title="Hi")
        s.add(a)
        s.flush()
        s.add(ask.AskMessage(session_id=a.id, role="user", content="Hi"))
        s.add(ask.AskMessage(session_id=a.id, role="assistant", content="Hello"))
        s.flush()
        assert ask.name_session(s, a) is False
