"""Background AI work on Azure's Flex tier, falling back to the default tier, and the per-task token counts."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-llm-usage-test.db")

import json  # noqa: E402
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import analyse, llm_call, llm_usage
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.state import get_state

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)
USAGE = {"input_tokens": 1200, "input_tokens_details": {"cached_tokens": 200}, "output_tokens": 80}


@pytest.fixture(autouse=True)
def model(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://example.test/openai/v1")
    monkeypatch.setattr(settings, "llm_model", "gpt-test")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_reasoning_effort", "low")
    monkeypatch.setattr(settings, "llm_flex", True)
    monkeypatch.setattr(analyse, "_NO_FLEX", set())
    monkeypatch.setattr(llm_usage, "_pending", {})
    monkeypatch.setattr(llm_call.time, "sleep", lambda _s: None)


def azure(monkeypatch, answer):
    """Stand in for Azure: ``answer(body)`` returns an httpx.Response or raises. Returns the bodies sent."""
    sent: list[dict] = []
    real = httpx.Client

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        return answer(body)

    monkeypatch.setattr(analyse.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    return sent


def ok(body: dict) -> httpx.Response:
    return httpx.Response(200, json={"output_text": '{"ok": true}', "usage": USAGE,
                                     "service_tier": body.get("service_tier") or "default"})


def counted(name: str) -> dict:
    return next(v for (day, task), v in llm_usage._pending.items() if task == name)


def test_background_work_asks_for_flex_and_is_counted(monkeypatch):
    sent = azure(monkeypatch, ok)
    with llm_usage.task("analysis", background=True):
        assert analyse.complete_json("sys", "user") == {"ok": True}
    assert sent[0]["service_tier"] == "flex"
    assert counted("analysis") == {"calls": 1, "input": 1200, "cached": 200, "output": 80, "flex": 1, "fell_back": 0, "failed": 0}


def test_what_someone_clicked_stays_on_the_default_tier(monkeypatch):
    sent = azure(monkeypatch, ok)
    with llm_usage.task("drafts"):
        analyse.complete_json("sys", "user")
    analyse.complete_json("sys", "user")  # unlabelled
    assert all("service_tier" not in b for b in sent)
    assert counted("drafts")["flex"] == 0 and counted("other")["calls"] == 1


def test_flex_off_in_settings(monkeypatch):
    monkeypatch.setattr(settings, "llm_flex", False)
    sent = azure(monkeypatch, ok)
    with llm_usage.task("analysis", background=True):
        analyse.complete_json("sys", "user")
    assert "service_tier" not in sent[0]


def test_flex_busy_falls_back_to_the_default_tier(monkeypatch):
    sent = azure(monkeypatch, lambda b: httpx.Response(429, json={"error": "busy"}) if b.get("service_tier") else ok(b))
    with llm_usage.task("followup_check", background=True):
        assert analyse.complete_json("sys", "user") == {"ok": True}
    assert [b.get("service_tier") for b in sent] == ["flex", None]
    c = counted("followup_check")
    assert c["calls"] == 1 and c["fell_back"] == 1 and c["flex"] == 0
    assert "gpt-test" not in analyse._NO_FLEX  # busy isn't "not offered": try Flex again next time


def test_model_without_flex_is_remembered(monkeypatch):
    def answer(b):
        if b.get("service_tier"):
            return httpx.Response(400, json={"error": {"message": "Unsupported value: 'service_tier'"}})
        return ok(b)

    sent = azure(monkeypatch, answer)
    with llm_usage.task("analysis", background=True):
        analyse.complete_json("sys", "user")
        analyse.complete_json("sys", "user")
    assert [b.get("service_tier") for b in sent] == ["flex", None, None]
    assert "gpt-test" in analyse._NO_FLEX


def test_flex_timeout_falls_back(monkeypatch):
    def answer(b):
        if b.get("service_tier"):
            raise httpx.ReadTimeout("queued too long")
        return ok(b)

    sent = azure(monkeypatch, answer)
    with llm_usage.task("learning", background=True):
        assert analyse.complete_json("sys", "user") == {"ok": True}
    assert [b.get("service_tier") for b in sent] == ["flex", None]
    assert counted("learning")["fell_back"] == 1


def test_a_failed_call_is_counted_and_still_raises(monkeypatch):
    azure(monkeypatch, lambda b: httpx.Response(401, json={"error": "no"}))
    with llm_usage.task("prep"), pytest.raises(httpx.HTTPStatusError):
        analyse.complete_json("sys", "user")
    assert counted("prep")["failed"] == 1


def test_analysis_threads_are_labelled(monkeypatch):
    """The analysis runs in a thread pool, which doesn't carry the caller's context."""
    seen = []
    monkeypatch.setattr(analyse, "complete_json", lambda system, user: seen.append(llm_usage.current()) or {})
    analyse._safe_complete("sys", "user")
    assert seen == [llm_usage.Task("analysis", True)]


def test_saved_per_day_and_task_and_totals():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        llm_usage.record("analysis", USAGE, flex=True, now=NOW)
        llm_usage.record("ask", USAGE, now=NOW)
        llm_usage.save(s, now=NOW)
        llm_usage.record("analysis", USAGE, flex=True, now=NOW)
        llm_usage.record("analysis", USAGE, now=datetime(2026, 11, 1, tzinfo=timezone.utc))  # older than 14 days
        days = llm_usage.save(s, now=NOW)
        s.commit()
        assert set(days) == {"2026-12-08"}
        assert get_state(s, llm_usage.KEY)["2026-12-08"]["analysis"]["calls"] == 2
        t = llm_usage.totals(days, last=7, now=NOW)
        assert list(t) == ["analysis", "ask"]
        assert t["analysis"]["input"] == 2400 and t["analysis"]["flex"] == 2


def test_usage_endpoint():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    llm_usage.record("analysis", USAGE, flex=True)
    with TestClient(app) as c:
        r = c.get("/api/llm/usage")
    assert r.status_code == 200
    body = r.json()
    assert body["flex"] is True and body["tasks"]["analysis"]["calls"] == 1
