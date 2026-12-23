"""Exercise a local OAuth callback and signed test identity. No live account or external network."""

import base64
import hashlib
import json
import os
import threading
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-chatgpt-test.db")

from api.main import app
from saw import analyse, ask, chatgpt_auth as auth, chatgpt_model as model, llmconfig
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.state import get_state

URL = "/api/settings/model"
ACCOUNT = URL + "/chatgpt"
FORM = {"provider": "chatgpt", "model": "plan-model"}


@pytest.fixture
def client(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    old = settings._subscription
    settings._subscription = None
    for f in llmconfig.FIELDS:
        monkeypatch.setattr(settings, f"llm_{f}", getattr(settings, f"llm_{f}"))
    monkeypatch.setattr(auth, "_error", "")
    yield TestClient(app)
    auth.cancel()
    settings._subscription = old


def credentials(**overrides):
    return {"connection": "test-session", "client_id": "test-client", "host": "example", "sub": "demo",
            "access_token": "example-access", "refresh_token": "example-refresh", "expires": time.time() + 3600,
            "scope": f"resource.invoke {auth.PLAN}", **overrides}


def save(**overrides):
    with SessionLocal() as s:
        auth._store(s, credentials(**overrides))
        return auth.candidate(s, FORM["model"])


def test_sign_in_and_revoke(client, monkeypatch):
    opened, event = [], threading.Event()
    monkeypatch.setattr(auth.webbrowser, "open", lambda url: opened.append(url) or event.set() or True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(jwt.PyJWKClient, "get_signing_key_from_jwt", lambda *_: SimpleNamespace(key=key.public_key()))
    assert client.post(ACCOUNT, json={"action": "signin"}).json()["pending"]
    assert event.wait(3)
    url = urlsplit(opened[0])
    params = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.hostname == "auth.openai.com" and params["client_id"] == auth.REGISTER
    assert params["agent_name_hint"] == "WorkStation" and params["ext_agent_host_id"].startswith("urn:uuid:")
    redirect = params["redirect_uri"]
    assert urlsplit(redirect).hostname == "127.0.0.1"
    assert httpx.get(redirect + "?state=wrong&code=ignored", trust_env=False).status_code == 400

    def exchange(url, data, timeout):
        assert data["client_id"] == "test-client"
        if url.endswith("/revoke"):
            assert data["token"] == "example-refresh"
            return httpx.Response(200)
        assert data["redirect_uri"] == redirect and data["resource"] == auth.RESOURCE
        assert base64.urlsafe_b64encode(hashlib.sha256(data["code_verifier"].encode()).digest()).decode().rstrip("=") == params["code_challenge"]
        claims = {"exp": time.time() + 120, "iat": time.time(), "sub": "demo", "iss": auth.ISSUER,
                  "nonce": params["nonce"], "aud": "test-client", "email": "alex@northwind.example"}
        encoded = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "demo"})
        return httpx.Response(200, json={**credentials(), "id_token": encoded, "token_type": "Bearer", "expires_in": 3600},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", exchange)
    callback = redirect + "?" + urlencode({"code": "demo", "state": params["state"], "client_id": "test-client"})
    assert "connected" in httpx.get(callback, trust_env=False).text
    for _ in range(50):
        if not auth.status()["pending"]:
            break
        time.sleep(.01)
    result = client.get(ACCOUNT)
    assert result.json()["email"] == "alex@northwind.example" and "example-access" not in result.text
    assert client.get(URL).json()["provider"] == "azure"
    with SessionLocal() as s:
        profile = auth._read(s)
        assert profile["host"] == params["ext_agent_host_id"]
        assert list(get_state(s, auth.KEY)) == ["protected"]
        llmconfig.choose(s, auth.candidate(s, "plan-model"))
        s.commit()
    out = client.post(ACCOUNT, json={"action": "signout"}).json()
    assert not out["connected"] and out["registered"] and not out["error"]
    assert not settings.llm_enabled and not client.get(URL).json()["enabled"]
    with SessionLocal() as s:
        assert set(auth._read(s)) == {"host", "client_id", "sub"}


def test_declined_or_confused_logins_do_not_replace_settings(client, monkeypatch):
    with pytest.raises(auth.SignInError):
        auth._exchange({"error": "access_denied"}, {"client_id": auth.REGISTER})
    with pytest.raises(auth.SignInError):
        auth._exchange({"code": "demo"}, {"client_id": auth.REGISTER})
    with pytest.raises(auth.SignInError):
        auth._exchange({"code": "demo", "client_id": "new"}, {"client_id": "existing"})
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(200, request=httpx.Request("POST", url),
                                                                      json={"scope": "openid profile email"}))
    with pytest.raises(auth.SignInError, match="Allow WorkStation"):
        auth._tokens("test-client", {}, {})
    assert client.put(URL, json=FORM).status_code == 400
    assert not settings._subscription


def stream(output):
    result = {"status": "completed", "output": output, "usage": {"input_tokens": 8, "output_tokens": 3}}
    event = json.dumps({"type": "response.completed", "response": result})
    return httpx.Response(200, text=f'event: response.completed\ndata: {event}\n\ndata: [DONE]\n\n')


def reply(text):
    return stream([{"type": "message", "content": [{"type": "output_text", "text": text}]}])


def test_catalog_test_save_analysis_ask_and_rotation(client, monkeypatch):
    save()
    sent, renewed = [], []

    def post(url, data, timeout):
        assert data["grant_type"] == "refresh_token" and data["refresh_token"] == "example-refresh"
        renewed.append(True)
        return httpx.Response(200, request=httpx.Request("POST", url), json={"access_token": "replacement",
                              "refresh_token": "rotated", "expires_in": 3600, "token_type": "Bearer"})

    def handle(req):
        assert req.url.host == "api.openai.com" and "api-key" not in req.headers
        if req.headers["authorization"] == "Bearer example-access":
            return httpx.Response(401)
        assert req.headers["authorization"] == "Bearer replacement"
        if req.method == "GET":
            assert req.url.path == "/v1/models"
            return httpx.Response(200, json={"models": [{"slug": "hidden"}, {"slug": "plan-model", "display_name": "Plan",
                                                                             "visibility": "list"}]})
        assert req.url.path == "/v1/responses"
        body = json.loads(req.content)
        assert body["stream"] and not body["store"] and body["model"] == "plan-model"
        assert not {"service_tier", "max_output_tokens", "reasoning"} & body.keys()
        sent.append(body)
        if "tools" in body:
            if body["input"][-1].get("type") == "function_call_output":
                return reply("Here it is")
            return stream([{"type": "function_call", "name": "search_mail", "arguments": "{}", "call_id": "tool-1"}])
        return reply('{"ok":true}')

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(httpx, "post", post)
    assert client.post(URL + "/models", json=FORM).json() == [{"id": "plan-model", "name": "Plan"}]
    assert client.put(URL, json=FORM).json()["active_model"] == "plan-model"
    assert analyse.complete_json("system", "user") == {"ok": True}
    monkeypatch.setattr(ask, "run_tool", lambda *args: "[]")
    answer, steps = ask.run_agent(None, "system", [], "Find a message")
    assert answer == "Here it is" and steps[0]["tool"] == "search_mail" and len(sent) == 4
    assert len(renewed) == 1 and "example-refresh" not in client.get(URL).text
    with SessionLocal() as s:
        assert auth._read(s)["refresh_token"] == "rotated"


@pytest.mark.parametrize("event", [
    {"type": "response.output_text.delta", "delta": "Partial"},
    {"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}},
    {"type": "error", "message": "private detail"},
    {"type": "response.incomplete"},
])
def test_partial_or_failed_responses_are_never_success(event):
    response = httpx.Response(200, text="data: " + json.dumps(event) + "\n\n")
    with pytest.raises(ValueError) as failure:
        model._completed(response)
    assert "private detail" not in str(failure.value)


def test_expired_grant_fails_closed(client, monkeypatch):
    sub = save(expires=0)
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(400, request=httpx.Request("POST", url)))
    with pytest.raises(auth.SignInError):
        auth.access(sub)
    save(connection="different-account")
    with pytest.raises(auth.SignInError):
        auth.access(sub)
