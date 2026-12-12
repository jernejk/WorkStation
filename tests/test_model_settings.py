"""Settings → AI model: .env's values unless changed in Settings; the key is saved encrypted and never returned."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import llmconfig, secret
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.state import get_state

ENV = {"base_url": "https://env.example.com/openai/v1", "model": "env-model", "reasoning_effort": "low", "api_key": "env-key-0000000000001111"}


@pytest.fixture()
def client(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(llmconfig, "ENV", dict(ENV))
    for f, v in ENV.items():
        monkeypatch.setattr(settings, f"llm_{f}", v)  # restored after the test, whatever load() set
    monkeypatch.setattr(llmconfig, "_last_check", 0.0)
    return TestClient(app)


def test_defaults_come_from_env(client):
    r = client.get("/api/settings/model").json()
    assert r["base_url"] == ENV["base_url"] and r["model"] == "env-model" and r["reasoning_effort"] == "low"
    assert r["api_key_set"] and r["api_key_hint"] == "…1111" and "api_key" not in r
    assert set(r["sources"].values()) == {"env"} and r["enabled"]


def test_save_applies_now_and_keeps_the_key_secret(client):
    r = client.put("/api/settings/model", json={
        "base_url": " https://new.example.com/openai/v1/responses/ ", "model": "gpt-new", "reasoning_effort": "Medium", "api_key": "new-key-abcdefgh2222",
    })
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["base_url"] == "https://new.example.com/openai/v1"  # tidied
    assert out["reasoning_effort"] == "medium" and out["api_key_hint"] == "…2222"
    assert set(out["sources"].values()) == {"saved"}
    assert "new-key-abcdefgh2222" not in r.text
    # In use straight away.
    assert settings.llm_base_url == "https://new.example.com/openai/v1" and settings.llm_model == "gpt-new"
    assert settings.llm_api_key == "new-key-abcdefgh2222" and settings.llm_reasoning_effort == "medium"
    # Only Windows uses DPAPI.
    with SessionLocal() as s:
        stored = get_state(s, llmconfig.KEY)
    assert secret.unprotect(stored["api_key"]) == settings.llm_api_key
    if secret.encrypted():
        assert settings.llm_api_key not in json.dumps(stored)
    assert stored["api_key"].startswith(secret.DPAPI if secret.encrypted() else secret.PLAIN)


def test_blank_key_keeps_the_current_one(client):
    client.put("/api/settings/model", json={"base_url": "https://a.example.com", "model": "m1", "reasoning_effort": "", "api_key": "first-key-333333333"})
    out = client.put("/api/settings/model", json={"base_url": "https://b.example.com", "model": "m2", "reasoning_effort": "high", "api_key": ""}).json()
    assert out["base_url"] == "https://b.example.com" and out["api_key_hint"] == "…3333"
    assert settings.llm_api_key == "first-key-333333333"


def test_blank_key_with_nothing_saved_keeps_env_key(client):
    out = client.put("/api/settings/model", json={"base_url": "https://b.example.com", "model": "m2", "reasoning_effort": ""}).json()
    assert out["sources"]["api_key"] == "env" and out["sources"]["model"] == "saved"
    assert out["reasoning_effort"] == "" and settings.llm_api_key == ENV["api_key"]


@pytest.mark.parametrize("body", [
    {"base_url": "not a url", "model": "m"},
    {"base_url": "https://x.example.com", "model": "has space"},
    {"base_url": "https://x.example.com", "model": "m", "reasoning_effort": "turbo"},
])
def test_rejects_bad_values(client, body):
    assert client.put("/api/settings/model", json=body).status_code == 400
    assert settings.llm_model == "env-model"


def test_reset_goes_back_to_env(client):
    client.put("/api/settings/model", json={"base_url": "https://a.example.com", "model": "m1", "api_key": "k-444444444444"})
    out = client.delete("/api/settings/model").json()
    assert out["model"] == "env-model" and set(out["sources"].values()) == {"env"}
    assert settings.llm_model == "env-model" and settings.llm_api_key == ENV["api_key"]


def test_unreadable_saved_key_falls_back_to_env(client):
    with SessionLocal() as s:
        from saw.state import set_state

        set_state(s, llmconfig.KEY, {"model": "m1", "api_key": "dpapi:bm90LWEtcmVhbC1ibG9i"})  # gitleaks:allow (fake)
        s.commit()
        llmconfig.load(s)
    assert settings.llm_model == "m1" and settings.llm_api_key == ENV["api_key"]


def test_worker_refresh_picks_up_a_change(client):
    with SessionLocal() as s:
        llmconfig.save(s, "https://w.example.com", "worker-model", "", None)
        s.commit()
    settings.llm_model = "stale"  # as a separate worker process would still have it
    with SessionLocal() as s:
        llmconfig.refresh(s)
        assert settings.llm_model == "worker-model"
        settings.llm_model = "stale"
        llmconfig.refresh(s)  # throttled: not again within the minute
    assert settings.llm_model == "stale"


def test_secret_round_trip():
    assert secret.unprotect(secret.protect("s3cret")) == "s3cret"
    assert secret.unprotect("plain:abc") == "abc"
    with pytest.raises(ValueError):
        secret.unprotect("other:abc")


def _fake_http(monkeypatch, handler):
    real = httpx.Client
    monkeypatch.setattr(llmconfig.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_test_uses_current_key_and_drops_unsupported_effort(client, monkeypatch):
    seen = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen.append((str(req.url), req.headers["api-key"], body.get("reasoning")))
        if body.get("reasoning"):
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'reasoning.effort'"}})
        return httpx.Response(200, json={"output_text": "OK"})

    _fake_http(monkeypatch, handler)
    r = client.post("/api/settings/model/test", json={"base_url": "https://t.example.com/v1/", "model": "m", "reasoning_effort": "high"}).json()
    assert r["ok"] and "doesn't accept reasoning effort" in r["message"]
    assert seen[0] == ("https://t.example.com/v1/responses", ENV["api_key"], {"effort": "high"})
    assert seen[1][2] is None
    assert settings.llm_model == "env-model"  # testing doesn't save


def test_test_reports_errors(client, monkeypatch):
    _fake_http(monkeypatch, lambda req: httpx.Response(401, json={"error": {"message": "Access denied due to invalid subscription key."}}))
    r = client.post("/api/settings/model/test", json={"base_url": "https://t.example.com", "model": "m", "api_key": "wrong"}).json()
    assert not r["ok"] and r["message"].startswith("HTTP 401: Access denied")


def test_status_reflects_saved_model(client):
    client.put("/api/settings/model", json={"base_url": "https://a.example.com", "model": "shown-model", "api_key": "k-555555555555"})
    assert client.get("/api/status").json()["llm"] == {"enabled": True, "model": "shown-model"}
