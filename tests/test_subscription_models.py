"""A subscription is opt-in. Testing, saving, loading and Ask all use the same provider."""

import json
import os
from contextlib import asynccontextmanager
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
