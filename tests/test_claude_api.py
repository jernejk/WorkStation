"""Claude with an API key, against a local stand-in for Anthropic's Messages and Models endpoints."""

import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-claude-api-test.db")

from api.main import app
from saw import analyse, ask, claude_api, llm_call, llm_usage, llmconfig, secret
from saw.config import Subscription, settings
from saw.db import Base, SessionLocal, engine

URL = "/api/settings/model"
KEY = "sk-ant-example-not-real"  # gitleaks:allow
AZURE = {"model": "deployment", "base_url": "https://model.example/v1", "api_key": "azure-example", "reasoning_effort": ""}
CLAUDE = {"provider": "claude_api", "model": "claude-opus-5-5", "api_key": KEY}
THINKING = {"type": "thinking", "thinking": "", "signature": "example-signature"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def message(*content, stop="end_turn", usage=None):
    content = [{"type": "text", "text": c} if isinstance(c, str) else c for c in content]
    return 200, {}, {"id": "msg_example", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                     "content": content, "stop_reason": stop, "stop_sequence": None,
                     "usage": usage or {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 3,
                                        "cache_read_input_tokens": 2}}


def error(status, kind, text="Example detail that mustn't be shown", after=None):
    headers = {"retry-after": str(after)} if after else {}
    return status, headers, {"type": "error", "error": {"type": kind, "message": text}}


def tool_use(number, name, arguments):
    return {"type": "tool_use", "id": f"toolu_{number}", "name": name, "input": arguments}


def model(model_id, released, lifecycle="active"):
    return {"type": "model", "id": model_id, "display_name": model_id.replace("-", " ").title(),
            "created_at": f"{released}T00:00:00Z", "lifecycle": lifecycle}


MODELS = [model("claude-fable-5-2", "2026-10-01"), model("claude-opus-5-5", "2026-09-01"),
          model("claude-old-example", "2024-01-01", "retired"), model("claude-haiku-5-5", "2026-11-01")]


def request_problem(headers, body):
    """What Anthropic would refuse in this request, or "" when its shape is fine."""
    for name in ("temperature", "top_p", "top_k", "thinking", "tool_choice", "stream"):
        if name in body:
            return f"unexpected {name}"
    if not body.get("model") or not 0 < body.get("max_tokens", 0) <= 21000:
        return "needs a model and a max_tokens the SDK allows without streaming"
    if ("fallbacks" in body) != (FALLBACK_BETA in headers.get("anthropic-beta", "")):
        return "fallbacks and their beta header go together"
    roles = [m["role"] for m in body["messages"]]
    if roles != ["user", "assistant"] * (len(roles) // 2) + ["user"]:
        return "turns should alternate and end with the user (no prefill)"
    for asked, answered in zip(body["messages"][1::2], body["messages"][2::2]):
        calls = [c["id"] for c in asked["content"] if c["type"] == "tool_use"]
        if calls != [c.get("tool_use_id") for c in answered["content"] if c["type"] == "tool_result"]:
            return "every tool_use needs its tool_result, in order, in the next message"
    for tool in body.get("tools", []):
        if set(tool) != {"name", "description", "input_schema"} or tool["input_schema"].get("type") != "object":
            return f"bad tool {tool.get('name')}"
    return ""


class StandIn(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, headers, payload):
        data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "text/html" if isinstance(payload, str) else "application/json")
        self.send_header("content-length", str(len(data)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def seen(self, body):
        headers = {k.lower(): v for k, v in self.headers.items()}
        self.server.requests.append({"path": urlsplit(self.path).path, "headers": headers, "body": body})
        if headers.get("x-api-key") != KEY or "authorization" in headers or "anthropic-version" not in headers:
            self.reply(*error(401, "authentication_error"))
            return False
        return True

    def do_GET(self):
        if not self.seen(None):
            return
        if self.server.replies:
            return self.reply(*self.server.replies.pop(0))
        after = parse_qs(urlsplit(self.path).query).get("after_id")
        page = MODELS[2:] if after else MODELS[:2]  # two pages, so all of them have to be asked for
        self.reply(200, {}, {"data": page, "has_more": not after, "first_id": page[0]["id"], "last_id": page[-1]["id"]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if not self.seen(body):
            return
        if problem := request_problem(self.server.requests[-1]["headers"], body):
            self.server.problems.append(problem)
            return self.reply(*error(400, "invalid_request_error", problem))
        threading.Event().wait(self.server.delay)  # not time.sleep, which the tests stand in for
        self.reply(*(self.server.replies.pop(0) if self.server.replies else message('{"ok":true}')))


@pytest.fixture
def anthropic_api(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    server.daemon_threads = True
    server.requests, server.replies, server.problems, server.delay, server.slept = [], [], [], 0, []
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(claude_api, "API", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(llm_usage, "_pending", {})
    monkeypatch.setattr(llm_call.time, "sleep", server.slept.append)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    yield server
    server.shutdown()
    server.server_close()
    assert not server.problems


@pytest.fixture
def client(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    before = settings._subscription
    settings._subscription = None
    for f in llmconfig.FIELDS:
        monkeypatch.setattr(settings, f"llm_{f}", getattr(settings, f"llm_{f}"))
    c = TestClient(app)
    assert c.put(URL, json=AZURE).is_success
    yield c
    settings._subscription = before


def sub(name="claude-opus-5-5"):
    return Subscription("claude_api", name, secret.protect(KEY))


def ask_claude(name="claude-opus-5-5", lookup=None, timeout=10, **extra):
    items = [{"role": "system", "content": "System"}, {"role": "user", "content": "Question"}]
    return claude_api.complete(sub(name), {"input": items, **extra}, timeout, lookup)


def test_analysis_request_and_answer(anthropic_api):
    anthropic_api.replies = [message(THINKING, '```json\n{"ok": true}\n```')]
    got = ask_claude(text={"format": {"type": "json_object"}}, reasoning={"effort": "minimal"}, max_output_tokens=4000)
    assert json.loads(got["output_text"]) == {"ok": True}
    assert got["usage"] == {"input_tokens": 15, "input_tokens_details": {"cached_tokens": 2}, "output_tokens": 5}
    sent = anthropic_api.requests[0]
    assert sent["path"] == "/v1/messages" and sent["body"]["fallbacks"] == "default"
    assert sent["body"]["output_config"] == {"effort": "low"}
    system = sent["body"]["system"][0]
    assert system["cache_control"] == {"type": "ephemeral"} and system["text"].startswith("System")
    assert "JSON" in system["text"] and "tools" not in sent["body"]
    assert sent["body"]["messages"] == [{"role": "user", "content": [{"type": "text", "text": "Question"}]}]


@pytest.mark.parametrize("name, falls_back", [
    ("claude-opus-5-5", True), ("claude-sonnet-5-5", True), ("claude-fable-5-2", True),
    ("claude-haiku-5-5", False), ("claude-opus-4-8", False),
])
def test_fallbacks_only_for_the_models_that_take_them(anthropic_api, name, falls_back):
    ask_claude(name)
    assert ("fallbacks" in anthropic_api.requests[0]["body"]) is falls_back
    assert "output_config" not in anthropic_api.requests[0]["body"]


def test_a_handed_on_reply_is_read(anthropic_api):
    hand_over = {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"},
                 "trigger": {"type": "refusal", "category": "cyber"}}
    anthropic_api.replies = [message(hand_over, "Answer from the second model.")]
    assert ask_claude()["output_text"] == "Answer from the second model."


def test_ask_looks_things_up_and_sends_the_reply_back_unchanged(anthropic_api):
    first = [THINKING, {"type": "text", "text": "Checking."},
             tool_use(1, "search_conversations", {"query": "Kestrel"}), tool_use(2, "get_conversation", {"id": 7})]
    anthropic_api.replies = [message(*first, stop="tool_use"), message("Kestrel is due Friday.")]
    asked = []

    def lookup(name, args):
        asked.append((name, args))
        return f"result {len(asked)}"

    image = [{"type": "input_text", "text": "What's this?"}, {"type": "input_image", "image_url": "data:image/png;base64,AAAA"}]
    history = [{"role": "user", "content": "Earlier"}, {"role": "assistant", "content": "Before"}]
    items = [{"role": "system", "content": "System"}, *history, {"role": "user", "content": image}]
    got = claude_api.complete(sub(), {"input": items, "tools": ask.tool_specs()}, 10, lookup)

    assert got["output_text"] == "Kestrel is due Friday."
    assert asked == [("search_conversations", {"query": "Kestrel"}), ("get_conversation", {"id": 7})]
    assert got["usage"]["output_tokens"] == 10
    one, two = (r["body"] for r in anthropic_api.requests)
    assert {t["name"] for t in one["tools"]} == set(ask.TOOLS)
    picture, words = one["messages"][0]["content"]
    assert picture == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}
    assert "Earlier" in words["text"] and words["text"].endswith("What's this?")
    assert two["messages"][1] == {"role": "assistant", "content": first}
    assert two["messages"][2]["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "result 1"},
        {"type": "tool_result", "tool_use_id": "toolu_2", "content": "result 2"}]
    assert two["system"] == one["system"] and two["tools"] == one["tools"]


def test_lookups_are_limited(anthropic_api):
    reply = message(tool_use(1, "search_conversations", {"query": "x"}), stop="tool_use")
    anthropic_api.replies = [reply] * (ask.MAX_TOOL_ROUNDS + 1)
    got = ask_claude(lookup=lambda *_: "none", tools=ask.tool_specs())
    assert "ran out of lookups" in got["output_text"]
    assert len(anthropic_api.requests) == ask.MAX_TOOL_ROUNDS + 1


def test_ask_uses_the_saved_key_and_records_usage(anthropic_api, client):
    assert client.put(URL, json=CLAUDE).is_success
    anthropic_api.requests.clear()
    anthropic_api.replies = [message(tool_use(1, "search_conversations", {"query": "x"}), stop="tool_use"), message("Done.")]
    with SessionLocal() as s:
        answer, steps = ask.run_agent(s, "System", [], "Question")
    assert answer == "Done." and [step["tool"] for step in steps] == ["search_conversations"]
    assert client.get("/api/llm/usage").json()["model"] == CLAUDE["model"]


def test_analysis_goes_to_claude(anthropic_api, client):
    assert client.put(URL, json=CLAUDE).is_success
    with llm_usage.task("analysis", background=True):
        assert analyse.complete_json("Reply with JSON.", "Question") == {"ok": True}
    assert "service_tier" not in anthropic_api.requests[-1]["body"]


@pytest.mark.parametrize("stop, words", [
    ("refusal", "declined"), ("max_tokens", "whole answer"), ("model_context_window_exceeded", "whole answer"),
])
def test_an_unfinished_reply_isnt_read(anthropic_api, stop, words):
    anthropic_api.replies = [message('{"ok": true}', stop=stop)]
    with pytest.raises(ValueError, match=words):
        ask_claude()


def test_an_empty_reply_or_a_web_page_is_an_error(anthropic_api):
    anthropic_api.replies = [message(THINKING), (200, {}, "<html>Blocked by a firewall</html>")]
    with pytest.raises(ValueError, match="no answer"):
        ask_claude()
    with pytest.raises(ValueError, match="couldn't answer"):
        ask_claude()


@pytest.mark.parametrize("reply, words, tries", [
    (error(401, "authentication_error"), "didn't accept the API key", 1),
    (error(403, "permission_error"), "isn't allowed", 1),
    (error(404, "not_found_error"), "isn't available to this API key", 1),
    (error(402, "billing_error"), "couldn't bill", 1),
    (error(400, "invalid_request_error", "Your credit balance is too low"), "couldn't bill", 1),
    (error(400, "invalid_request_error"), "refused the request", 1),
    (error(413, "request_too_large"), "too much to send", 1),
    (error(429, "rate_limit_error", after=30), "rate limit. Try again in 30 seconds", 4),
    (error(429, "rate_limit_error", after=3600), "rate limit. Try again in 60 minutes", 1),
    (error(500, "api_error"), "having trouble", 4),
    (error(529, "overloaded_error"), "Claude is busy", 4),
])
def test_errors_are_plain_and_retried_like_azure(anthropic_api, caplog, reply, words, tries):
    anthropic_api.replies = [reply] * 4
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match=words) as e:
        ask_claude()
    assert len(anthropic_api.requests) == tries
    for secretish in (KEY, "Example detail"):
        assert secretish not in str(e.value) and secretish not in caplog.text


def test_waits_as_long_as_anthropic_asks_then_answers(anthropic_api):
    anthropic_api.replies = [error(429, "rate_limit_error", after=12), error(529, "overloaded_error"), message("Done.")]
    said = []
    with llm_usage.task("ask", on_wait=said.append):
        assert ask_claude()["output_text"] == "Done."
    assert anthropic_api.slept == [12, 4]
    assert said[0] == "Claude is busy. Trying again in 12 seconds…" and said[1] is None


def test_no_answer_in_time_isnt_asked_again(anthropic_api):
    anthropic_api.delay = 1.0
    with pytest.raises(ValueError, match="didn't answer in time"):
        ask_claude(timeout=0.2)
    assert len(anthropic_api.requests) == 1


@pytest.mark.parametrize("background, waits", [(False, [2, 4, 8]), (True, [])])
def test_no_network(anthropic_api, monkeypatch, background, waits):
    monkeypatch.setattr(claude_api, "API", "http://127.0.0.1:1")
    with llm_usage.task("analysis", background=background), pytest.raises(ValueError, match="Couldn't reach Anthropic"):
        ask_claude()
    assert anthropic_api.slept == waits


def test_a_model_without_effort_is_asked_without_it(anthropic_api):
    anthropic_api.replies = [error(400, "invalid_request_error", "This model does not support the effort parameter."),
                             message("Done.")]
    assert ask_claude("claude-haiku-4-5", reasoning={"effort": "high"})["output_text"] == "Done."
    assert [("output_config" in r["body"]) for r in anthropic_api.requests] == [True, False]


def test_the_environment_changes_nothing(anthropic_api, monkeypatch, tmp_path):
    assert claude_api.API.startswith("http://127.0.0.1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "example-environment-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "example-environment-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ANTHROPIC_PROFILE", "example")
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "x-api-key: example-header-key\nx-extra: example")
    ask_claude()
    claude_api.models(sub())
    for sent in anthropic_api.requests:
        assert sent["headers"]["x-api-key"] == KEY
        assert "authorization" not in sent["headers"] and "x-extra" not in sent["headers"]
        assert "example-environment" not in json.dumps(sent)


def test_only_anthropics_address_is_used():
    assert claude_api.API == "https://api.anthropic.com"
    with claude_api._client(sub(), 5) as c:
        assert str(c.base_url).rstrip("/") == claude_api.API and c.max_retries == 0


def test_models_put_opus_first_and_leave_out_retired_ones(anthropic_api):
    assert [m["id"] for m in claude_api.models(sub())] == ["claude-opus-5-5", "claude-haiku-5-5", "claude-fable-5-2"]
    assert claude_api.models(sub())[0]["name"] == "Claude Opus 5 5"
    anthropic_api.replies = [(200, {}, "<html>Blocked by a firewall</html>")]
    with pytest.raises(ValueError, match="couldn't answer"):
        claude_api.models(sub())


def test_key_is_tested_saved_kept_and_removed(anthropic_api, client, caplog):
    caplog.set_level(logging.DEBUG)
    listed = client.post(URL + "/models", json={"provider": "claude_api", "api_key": KEY})
    assert listed.json()[0]["id"] == "claude-opus-5-5"
    assert client.get(URL).json()["provider"] == "azure"  # listing saves nothing
    assert client.post(URL + "/test", json=CLAUDE).json()["ok"]
    saved = client.put(URL, json=CLAUDE)
    assert saved.json()["provider"] == "claude_api" and saved.json()["enabled"]
    for response in [saved, client.get(URL), client.get("/api/status")]:
        assert KEY not in response.text and AZURE["api_key"] not in response.text
    assert secret.unprotect(settings._subscription.credential) == KEY
    assert KEY not in repr(settings._subscription)

    again = client.put(URL, json={**CLAUDE, "model": "claude-haiku-5-5", "api_key": ""})
    assert again.json()["active_model"] == "claude-haiku-5-5"
    assert secret.unprotect(settings._subscription.credential) == KEY

    removed = client.delete(URL + "/claude-api").json()
    assert removed["provider"] == "claude_api" and not removed["enabled"]
    assert not settings.llm_enabled and settings._subscription.credential == ""
    assert client.post(URL + "/models", json={"provider": "claude_api"}).json()["detail"] == "Enter an Anthropic API key."
    assert KEY not in caplog.text


def test_a_refused_key_or_model_changes_nothing(anthropic_api, client):
    refused = client.put(URL, json={**CLAUDE, "api_key": "sk-ant-example-wrong"})  # gitleaks:allow
    assert refused.status_code == 400 and "didn't accept the API key" in refused.json()["detail"]
    for bad in ("sk-ant example", "sk-ant-\nexample", "sk-ant-’example"):
        got = client.put(URL, json={**CLAUDE, "api_key": bad})
        assert got.status_code == 400 and "doesn't look like an API key" in got.json()["detail"]
    assert client.get(URL).json()["provider"] == "azure"
    assert client.delete(URL + "/claude-api").json()["provider"] == "azure"  # nothing of Claude's to remove
