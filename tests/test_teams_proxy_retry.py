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
