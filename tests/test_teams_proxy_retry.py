"""The Teams collector may replay its initial read, not other proxy calls."""

import json
from types import SimpleNamespace

import httpx
import pytest

from saw.collect import teams
from saw.mcp import McpClient, McpError, McpProxyHttpError


def gateway_timeout():
    return httpx.Response(504, text="The proxy did not respond in time")


def chat_list():
    # No chat content is needed to exercise the real collector and MCP transport.
    return httpx.Response(200, json={
        "status": "Succeeded",
        "body": {"result": {"content": [{"type": "text", "text": '{"chats": []}'}]}},
    })


@pytest.fixture
def proxy(monkeypatch):
    responses, calls, waits = [], [], []

    def respond(request):
        calls.append(json.loads(request.content))
        return responses.pop(0)

    client = McpClient("https://proxy.contoso.example")
    client.close()
    client.http = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(teams, "sleep", waits.append)
    ctx = SimpleNamespace(client=client, stats={})
    ctx.bump = lambda key: ctx.stats.update({key: ctx.stats.get(key, 0) + 1})
    try:
        yield ctx, responses, calls, waits
    finally:
        client.close()


def test_list_chats_recovers_from_one_proxy_504(proxy):
    ctx, responses, calls, waits = proxy
    responses.extend([gateway_timeout(), chat_list()])

    teams.collect_teams(ctx)

    assert waits == [5]
    assert ctx.stats == {"teams_list_retries": 1, "chats_listed": 0}
    assert ctx.client.calls == 2
    assert [c["rpc"]["id"] for c in calls] == [1, 2]
    assert all(c["server"] == "teams" and c["rpc"]["params"]["name"] == "ListChats" for c in calls)


def test_second_proxy_504_stays_a_failure_not_an_empty_chat_list(proxy):
    ctx, responses, calls, waits = proxy
    responses.extend([gateway_timeout(), gateway_timeout()])

    with pytest.raises(McpProxyHttpError) as error:
        teams.collect_teams(ctx)

    assert error.value.status_code == 504
    assert len(calls) == 2 and waits == [5]
    assert ctx.stats == {"teams_list_retries": 1}


@pytest.mark.parametrize("code", [401, 403, 429, 502])
def test_other_proxy_statuses_are_not_retried(proxy, code):
    ctx, responses, calls, waits = proxy
    responses.append(httpx.Response(code))

    with pytest.raises(McpProxyHttpError) as error:
        teams.collect_teams(ctx)

    assert error.value.status_code == code
    assert len(calls) == 1 and not waits
    assert not ctx.stats


def test_connector_envelope_error_is_not_a_proxy_504(proxy):
    ctx, responses, calls, waits = proxy
    responses.append(httpx.Response(200, json={"status": "Failed", "code": 504, "body": {}}))

    with pytest.raises(McpError) as error:
        teams.collect_teams(ctx)

    assert not isinstance(error.value, McpProxyHttpError)
    assert len(calls) == 1 and not waits


def test_teams_write_does_not_replay_a_504(proxy):
    ctx, responses, calls, waits = proxy
    responses.append(gateway_timeout())

    with pytest.raises(McpProxyHttpError):
        ctx.client.post_chat("fictional-chat", "<p>Example</p>")

    assert [c["rpc"]["params"]["name"] for c in calls] == ["SendMessageToChat"]
    assert not waits


def test_healthy_collection_does_not_wait(proxy):
    ctx, responses, calls, waits = proxy
    responses.append(chat_list())

    teams.collect_teams(ctx)

    assert ctx.stats == {"chats_listed": 0}
    assert len(calls) == 1 and not waits


@pytest.mark.parametrize("recovers", [True, False])
def test_collection_run_recovers_a_message_or_keeps_the_teams_cursor(proxy, monkeypatch, recovers):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from saw import pipeline
    from saw.collect.base import Me
    from saw.db import Base
    from saw.models import Item, Run
    from saw.state import get_state, set_state
    from saw.text import iso_z

    ctx, responses, calls, waits = proxy
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    previous = iso_z(now - timedelta(hours=1))
    posted = iso_z(now - timedelta(minutes=2))
    chat = "fictional-chat"
    with sessions() as s:
        set_state(s, f"chat.{chat}", {"watermark": previous})
        run = Run(trigger="schedule", status="queued")
        s.add(run)
        s.commit()
        run_id = run.id

    def result(data):
        return httpx.Response(200, json={
            "status": "Succeeded",
            "body": {"result": {"content": [{"type": "text", "text": json.dumps(data)}]}},
        })

    responses.append(gateway_timeout())
    if recovers:
        responses.extend([
            result({"chats": [{"id": chat, "lastMessagePreview": {"createdDateTime": posted}}]}),
            result({"members": [{"userId": "fictional-person", "email": "pat@contoso.example"}]}),
            result({"messages": [{"id": "fictional-message", "createdDateTime": posted,
                                 "from": {"id": "fictional-person"}, "body": {"content": "Example"}}]}),
        ])
    else:
        responses.append(gateway_timeout())

    # The real orchestration/transactions, with no other network sources or AI.
    monkeypatch.setattr(pipeline, "SessionLocal", sessions)
    monkeypatch.setattr(pipeline, "m365_client", lambda: ctx.client)
    monkeypatch.setattr(pipeline, "load_identity", lambda *_: Me("fictional-me", "me@contoso.example", "Me", "Me"))
    monkeypatch.setattr(pipeline, "STEPS", [
        ("mail", lambda c: set_state(c.s, "mail.test_cursor", posted)),
        ("teams", teams.collect_teams),
        ("calendar", lambda c: set_state(c.s, "calendar.test_cursor", posted)),
    ])
    monkeypatch.setattr(pipeline, "scan_crimes", lambda _: {"crimes_found": 0})
    monkeypatch.setattr(pipeline, "analyse_threads", lambda *_: {})
    for name in ("run_followup_rules", "run_followup_check", "suggest_topics", "reflect",
                 "refresh_copilot_usage", "refresh_azure_usage", "refresh_updates", "refresh_ai_model"):
        monkeypatch.setattr(pipeline, name, lambda _: {})
    monkeypatch.setattr(pipeline.llm_usage, "save", lambda _: None)

    try:
        pipeline.run_once(run_id)
        with sessions() as s:
            run = s.get(Run, run_id)
            assert run.status == ("ok" if recovers else "partial")
            assert run.stats["teams_list_retries"] == 1
            assert get_state(s, "mail.test_cursor") == get_state(s, "calendar.test_cursor") == posted
            assert get_state(s, f"chat.{chat}")["watermark"] == (posted if recovers else previous)
            messages = s.query(Item).filter_by(source="chat").all()
            assert [m.id for m in messages] == ([f"chat:{chat}:fictional-message"] if recovers else [])
            assert run.error is None if recovers else "teams: proxy HTTP 504" in run.error
        assert not responses and waits == [5]
        assert [c["rpc"]["params"]["name"] for c in calls] == (
            ["ListChats", "ListChats", "ListChatMembers", "ListChatMessages"] if recovers else ["ListChats", "ListChats"]
        )
    finally:
        engine.dispose()
