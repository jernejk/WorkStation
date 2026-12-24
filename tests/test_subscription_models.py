"""A subscription is opt-in. Testing, saving, loading and Ask all use the same provider."""

import json
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-subscription-test.db")

from api.main import app
from saw import analyse, ask, github_model, llm_usage, llmconfig, model_keeper, secret, telemetry
from saw.config import settings
from saw.db import Base, SessionLocal, engine

URL = "/api/settings/model"
AZURE = {"model": "deployment", "base_url": "https://model.example/v1", "api_key": "azure-example", "reasoning_effort": "low"}
COPILOT = {"provider": "copilot", "model": "example-model", "copilot_token": "example-subscription"}


@pytest.fixture
def client(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    before = settings._subscription
    settings._subscription = None
    for f in llmconfig.FIELDS:
        monkeypatch.setattr(settings, f"llm_{f}", getattr(settings, f"llm_{f}"))
    monkeypatch.setattr(llm_usage, "_pending", {})
    c = TestClient(app)
    assert c.put(URL, json=AZURE).is_success
    yield c
    settings._subscription = before


def test_switch_and_worker_refresh(client, monkeypatch):
    sent = []

    def complete(sub, body, timeout, lookup):
        sent.append((sub, body))
        return {"output_text": '{"ok":true}'}

    monkeypatch.setattr(github_model, "complete", complete)
    assert client.post(URL + "/test", json=COPILOT).json()["ok"]
    assert settings.active_model == "deployment" and not settings._subscription
    saved = client.put(URL, json=COPILOT)
    assert saved.json()["active_model"] == "example-model"
    for response in [saved, client.get(URL), client.get("/api/status")]:
        assert COPILOT["copilot_token"] not in response.text and AZURE["api_key"] not in response.text
    settings._subscription = None
    with SessionLocal() as s:
        llmconfig.refresh(s, every=0)
        assert settings.llm_enabled and settings.active_model == "example-model"
        assert model_keeper.refresh(s, force=True) == {}
        assert model_keeper._keep(None)["status"] == "left_alone"
        with pytest.raises(ValueError):
            llmconfig.save(s, AZURE["base_url"], "late-deployment", "", "example")
        assert telemetry.ai(s) == ("other", "own")
    assert not client.get("/api/llm/usage").json()["flex"]
    with llm_usage.task("analysis", background=True):
        assert analyse.complete_json("System", "Question") == {"ok": True}
    sub, body = sent[-1]
    assert secret.unprotect(sub.credential) == COPILOT["copilot_token"]
    assert "service_tier" not in body and "azure-example" not in json.dumps(body)
    assert client.put(URL, json={**AZURE, "api_key": ""}).json()["provider"] == "azure"
    assert not settings._subscription and settings.llm_api_key == AZURE["api_key"]


def test_no_credential_fallback_or_failed_switch(client, monkeypatch):
    monkeypatch.setattr(settings, "github_token", "credits-only")
    assert client.post(URL + "/models", json={"provider": "copilot"}).status_code == 400
    assert client.put(URL, json={"provider": "other"}).status_code == 422
    monkeypatch.setattr(github_model, "complete", lambda *a: {"output_text": "not JSON"})
    assert client.put(URL, json=COPILOT).status_code == 400
    assert client.get(URL).json()["provider"] == "azure"


def test_sdk_contract_and_ask_tools(client, monkeypatch):
    sessions, lookups = [], []

    class SDK:
        async def list_models(self):
            return [SimpleNamespace(id=state, name=state, policy=SimpleNamespace(state=SimpleNamespace(value=state)))
                    for state in ("enabled", "disabled")]

        async def create_session(self, **config):
            sessions.append(config)

            async def send(prompt, attachments, **kw):
                tools = config["tools"]["definitions"]
                if tools:
                    assert "Earlier" in prompt and "Hello" in prompt
                    assert attachments[0]["mimeType"] == "image/png"
                    assert config["tools"]["available_tools"].to_list() == ["custom:*"]
                    assert {t.name for t in tools} == set(ask.TOOLS)
                    result = await tools[0].handler(SimpleNamespace(tool_name=tools[0].name, arguments={}))
                    assert result.text_result_for_llm == "[]"
                    text = "Done"
                else:
                    assert config["tools"]["available_tools"] == []
                    text = '```json\n{"ok":true}\n```'
                return SimpleNamespace(data=SimpleNamespace(content=text))
            from contextlib import nullcontext
            return nullcontext(SimpleNamespace(send_and_wait=send))

    @asynccontextmanager
    async def sdk(sub):
        assert sub.model == COPILOT["model"]
        yield SDK()

    monkeypatch.setattr(github_model, "_client", sdk)
    assert client.post(URL + "/models", json=COPILOT).json() == [{"id": "enabled", "name": "enabled"}]
    assert client.put(URL, json=COPILOT).is_success
    monkeypatch.setattr(ask, "run_tool", lambda s, name, args: lookups.append(name) or "[]")
    content = [{"type": "input_text", "text": "Hello"}, {"type": "input_image", "image_url": "data:image/png;base64,AA=="}]
    text, steps = ask.run_agent(None, "System", [{"role": "assistant", "content": "Earlier"}], content)
    assert text == "Done" and [step["tool"] for step in steps] == lookups and len(lookups) == 1
    assert all(c["model"] == COPILOT["model"] and not c["enable_config_discovery"] for c in sessions)
    assert client.delete(URL).json()["provider"] == "azure"


def test_sdk_failure_does_not_echo_provider_detail(client, monkeypatch):
    @asynccontextmanager
    async def fail(sub):
        raise RuntimeError("quota exceeded " + COPILOT["copilot_token"])
        yield

    monkeypatch.setattr(github_model, "_client", fail)
    result = client.put(URL, json=COPILOT)
    assert result.status_code == 400 and "usage limit" in result.text
    assert COPILOT["copilot_token"] not in result.text and not settings._subscription


CLAUDE = {"provider": "claude_code", "model": "haiku"}


def test_claude_code_check_switch_worker_and_disconnect(client, monkeypatch):
    from saw import claude_code

    replies = iter(["not JSON", '{"ok":true}', '```json\n{"ok":true}\n```'])
    monkeypatch.setattr(claude_code, "_binary", lambda: "claude")
    monkeypatch.setattr(claude_code, "_run", lambda *a: {"subtype": "success", "result": next(replies)})
    assert client.put(URL, json=CLAUDE).status_code == 400
    assert not settings._subscription and settings.active_model == "deployment"
    assert client.put(URL, json={**CLAUDE, "copilot_token": "ignored"}).json()["enabled"]
    settings._subscription = None
    with SessionLocal() as s:
        llmconfig.refresh(s, every=0)
        assert settings.llm_enabled and settings.active_model == "haiku"
        # Copied to another PC, the choice alone isn't enough to start using the account signed in there.
        assert not replace(settings._subscription, credential="").enabled
        assert model_keeper.refresh(s, force=True) == {}
        assert analyse._safe_complete("System", "Question") == ({"ok": True}, None)
    assert not client.delete(URL + "/claude-code").json()["enabled"]
    assert not settings.llm_enabled and settings.llm_api_key == AZURE["api_key"]
    assert client.put(URL, json=AZURE).is_success
    assert client.delete(URL + "/claude-code").json()["provider"] == "azure"


def test_claude_code_ask_only_calls_lookups_and_sums_usage(client, monkeypatch):
    from saw import claude_code

    calls = []
    replies = iter(['{"ok":true}', '{"tool":"get_calendar","arguments":{}}',
                    '{"tool":"list_tasks","arguments":{}}', '{"tool":"","arguments":{},"answer":"Done"}'])

    def run(binary, args, timeout, system, prompt):
        assert "--effort" in args and "low" in args
        if "Available lookups" in system:
            assert '"name": "remember"' not in system and "Earlier" in prompt
            assert all(name in prompt for name in calls)
        return {"subtype": "success", "result": next(replies),
                "usage": {"input_tokens": 2, "cache_creation_input_tokens": 3,
                          "cache_read_input_tokens": 5, "output_tokens": 4}}

    monkeypatch.setattr(claude_code, "_binary", lambda: "claude")
    monkeypatch.setattr(claude_code, "_run", run)
    monkeypatch.setattr(ask, "run_tool", lambda s, name, args: calls.append(name) or "[]")
    assert client.put(URL, json=CLAUDE).is_success
    answer, steps = ask.run_agent(None, "System", [{"role": "assistant", "content": "Earlier"}], "What's due?")
    assert answer == "Done" and [s["tool"] for s in steps] == calls == ["get_calendar", "list_tasks"]
    with SessionLocal() as s:
        totals = llm_usage.totals(llm_usage.save(s))["ask"]
        assert (totals["input"], totals["cached"], totals["output"]) == (30, 15, 12)
    with monkeypatch.context() as m:  # disconnected during a lookup: Claude Code isn't asked again
        m.setattr(claude_code, "_run", lambda *a: {"subtype": "success", "result": '{"tool":"get_calendar","arguments":{}}'})
        m.setattr(ask, "run_tool", lambda *a: client.delete(URL + "/claude-code") and "[]")
        with pytest.raises(RuntimeError, match="provider changed"):
            ask.run_agent(None, "System", [], "Question")
    monkeypatch.setattr(claude_code, "_run", lambda *a: {"subtype": "success", "result": '{"ok":true}'})
    assert client.put(URL, json=CLAUDE).is_success
    with pytest.raises(ValueError, match="images"):
        ask.run_agent(None, "System", [], [{"type": "input_image", "image_url": "data:image/png;base64,AA=="}])
    for forbidden in ("remember", "Bash"):
        monkeypatch.setattr(claude_code, "_run", lambda *a: {
            "subtype": "success", "result": json.dumps({"tool": forbidden, "arguments": {}})})
        with pytest.raises(ValueError, match="invalid lookup"):
            ask.run_agent(None, "System", [], "Question")
    assert len(calls) == 2


def test_claude_code_status_and_missing_install(client, monkeypatch):
    from saw import claude_code

    monkeypatch.setattr(claude_code, "_binary", lambda: None)
    assert not client.get(URL + "/claude-code").json()["installed"]
    assert "installed" in client.put(URL, json=CLAUDE).text
    monkeypatch.setattr(claude_code, "_binary", lambda: "claude")
    monkeypatch.setattr(claude_code, "_run", lambda *a: {"loggedIn": True, "authMethod": "api_key",
                                                       "configDirectory": "private", "extra": "private"})
    status = client.get(URL + "/claude-code")
    assert status.json()["authMethod"] == "api_key" and "private" not in status.text
    with claude_code._slots, claude_code._slots:  # two analyses running don't hold up the page
        assert client.get(URL + "/claude-code").json()["loggedIn"]
    for bad in ("haiku&echo", "--version", "haiku%PATH%", "model with spaces", 'sonnet"'):
        assert client.put(URL, json={**CLAUDE, "model": bad}).status_code == 400


def test_claude_code_process_isolation_and_errors(monkeypatch):
    import subprocess
    from pathlib import Path

    from saw import claude_code
    from saw.config import Subscription

    monkeypatch.setenv("SAW_PRIVATE", "private")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setattr(claude_code, "_binary", lambda: "claude.cmd")
    sub = Subscription("claude_code", "haiku", "")
    body = {"input": [{"content": "Private system"}, {"content": "Private input"}]}
    folders, killed = [], []
    response = {"subtype": "success", "result": "Done"}

    class Child:
        returncode = 0

        def __init__(self, args, cwd, env, **kwargs):
            folders.append(Path(cwd))
            assert not list(cwd.iterdir())
            assert (cwd / args[args.index("--system-prompt-file") + 1]).read_text() == "Private system"
            assert not any("Private" in arg for arg in args)
            assert args[args.index("--tools") + 1] == "" and not kwargs.get("shell")
            assert {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(args)
            assert "--bare" not in args and "SAW_PRIVATE" not in env and env["CLAUDE_CODE_USE_BEDROCK"] == "1"
            if os.name == "nt":
                assert kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def communicate(self, prompt, timeout):
            assert prompt == b"Private input"
            if not response:
                raise subprocess.TimeoutExpired("claude", timeout)
            return json.dumps(response).encode(), b"Private details"

    monkeypatch.setattr(subprocess, "Popen", Child)
    monkeypatch.setattr(claude_code, "_kill", killed.append)
    assert claude_code.complete(sub, body, 1)["output_text"] == "Done"
    for detail, reason in [("selected model", "available"), ("Not logged in", "Sign in"),
                           ("limit reached, resets 3pm", "3pm"), ("unknown option", "Update")]:
        response.update(is_error=True, result=detail + " Private")
        with pytest.raises(ValueError, match=reason) as error:
            claude_code.complete(sub, body, 1)
        assert "Private" not in str(error.value)
    response.clear()
    with pytest.raises(ValueError, match="too long"):
        claude_code.complete(sub, body, 1)
    assert len(killed) == 1 and not any(folder.exists() for folder in folders)


def test_claude_code_sign_in_opens_once_and_can_be_cancelled(client, monkeypatch):
    import subprocess
    import threading

    from saw import claude_code

    opened, closed = [], threading.Event()

    class Login:
        def __init__(self, args, cwd, env, **kwargs):
            opened.append(args)
            assert not os.listdir(cwd) and "SAW_PRIVATE" not in env and not kwargs.get("shell")
            assert "stdin" not in kwargs and "stdout" not in kwargs  # WorkStation never reads the sign-in
            self.ended = threading.Event()

        def poll(self):
            return 0 if self.ended.is_set() else None

        def wait(self, timeout=None):
            if not self.ended.wait(timeout):
                raise subprocess.TimeoutExpired("claude", timeout)
            closed.set()

    monkeypatch.setenv("SAW_PRIVATE", "private")
    monkeypatch.setattr(claude_code, "_login", None)
    monkeypatch.setattr(claude_code, "_binary", lambda: "claude")
    monkeypatch.setattr(claude_code, "_run", lambda *a: {"loggedIn": False})
    monkeypatch.setattr(claude_code, "_kill", lambda child: child.ended.set())
    monkeypatch.setattr(subprocess, "Popen", Login)
    start = URL + "/claude-code/signin"
    json_type = {"Content-Type": "application/json"}

    monkeypatch.setattr(claude_code, "can_sign_in", lambda: False)
    assert "claude auth login" in client.post(start, headers=json_type).text and not opened
    monkeypatch.setattr(claude_code, "can_sign_in", lambda: True)
    assert client.post(start).status_code == 415 and not opened  # a plain cross-site post
    assert client.post(start, headers=json_type).json()["signingIn"]
    assert client.post(start, headers=json_type).json()["signingIn"]
    assert opened == [["claude", "auth", "login"]]
    assert not client.delete(start).json()["signingIn"] and closed.wait(2)

    closed.clear()  # left open: closed after the time limit
    monkeypatch.setattr(claude_code, "LOGIN_SECONDS", 0.01)
    assert client.post(start, headers=json_type).is_success
    claude_code._login.ended.wait(2)
    assert claude_code._login.ended.is_set() and not client.get(URL + "/claude-code").json()["signingIn"]

    monkeypatch.setattr(claude_code, "_binary", lambda: None)
    assert "installed" in client.post(start, headers=json_type).text


def test_claude_code_limit_and_busy_messages():
    from saw import claude_code

    assert str(claude_code._failure("You've hit your limit · resets 3pm (Australia/Brisbane)")) == (
        "Claude Code has reached a usage limit. It resets at 3pm (Australia/Brisbane). "
        "Try again then, or choose another AI provider.")
    assert "busy" in str(claude_code._failure("API Error: 529 overloaded_error"))
