"""Waiting for the AI model: how long, when to try again, and what it says when there's no answer."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-llm-call-test.db")

from datetime import datetime, timedelta, timezone  # noqa: E402
from email.utils import format_datetime

import httpx
import pytest

from saw import analyse, llm_call, llm_usage
from saw.config import settings

ANSWER = {"output_text": '{"ok": true}'}


class Azure:
    """Stands in for Azure and the clock. Each reply is a status, (status, Retry-After), an httpx.Response or an error;
    after the last one, it answers. ``slept`` is what WorkStation waited, in seconds."""

    def __init__(self):
        self.replies, self.requests, self.slept, self.now = [], [], [], 0.0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else httpx.Response(200, json=ANSWER)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        status, after = reply if isinstance(reply, tuple) else (reply, None)
        return httpx.Response(status, headers={"Retry-After": after} if after else {})

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds))
        self.now += seconds


@pytest.fixture()
def azure(monkeypatch):
    fake, real = Azure(), httpx.Client
    monkeypatch.setattr(settings, "llm_base_url", "https://example.test/openai/v1")
    monkeypatch.setattr(settings, "llm_model", "gpt-test")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(analyse, "_NO_FLEX", set())
    monkeypatch.setattr(llm_usage, "_pending", {})
    monkeypatch.setattr(llm_call.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake), **kw))
    monkeypatch.setattr(llm_call.time, "sleep", fake.sleep)
    monkeypatch.setattr(llm_call.time, "monotonic", lambda: fake.now)
    return fake


def refused(azure, *replies) -> str:
    """The reason given when the model never answers."""
    azure.replies = list(replies)
    with pytest.raises(httpx.HTTPError) as e:
        llm_call.post({"model": "gpt-test"})
    return str(e.value)


@pytest.mark.parametrize("after, waited", [
    ("20", 20), ("1.5", 2), (None, 2),
    ("soon", 2), ("0", 2), ("-5", 2), ("nan", 2), ("inf", 2), ("Wed, 21 Oct 2015 07:28:00 GMT", 2),
])
def test_waits_as_long_as_azure_asks(azure, after, waited):
    azure.replies = [(429, after)]
    assert llm_call.post({}) == ANSWER
    assert azure.slept == [waited]


def test_retry_after_can_be_a_date(azure):
    azure.replies = [(503, format_datetime(datetime.now(timezone.utc) + timedelta(seconds=40), usegmt=True))]
    assert llm_call.post({}) == ANSWER
    assert 37 <= azure.slept[0] <= 40


def test_every_busy_status_is_tried_again_then_it_gives_up(azure):
    assert refused(azure, 500, 502, 503, 504) == "it's having trouble (HTTP 504)"
    assert azure.slept == [2, 4, 8] and len(azure.requests) == 4


def test_a_long_wait_isnt_sat_through_when_someone_is_waiting(azure):
    assert refused(azure, (429, "300")) == "it's busy, and asked WorkStation to wait 5 minutes"
    assert azure.slept == [] and len(azure.requests) == 1


def test_waits_that_add_up_to_too_long_stop(azure):
    assert refused(azure, *[(429, "40")] * 4) == "it's busy, and asked WorkStation to wait 40 seconds"
    assert azure.slept == [40, 40]


def test_background_work_waits_longer_but_not_forever(azure):
    with llm_usage.task("analysis", background=True):
        azure.replies = [(503, "300")]
        assert llm_call.post({}) == ANSWER
        assert azure.slept == [300]
        assert refused(azure, (503, "86400")) == "it's having trouble (HTTP 503), and asked WorkStation to wait 24 hours"
        assert azure.slept == [300]


def test_a_dropped_connection_is_tried_again_only_when_someone_is_waiting(azure):
    azure.replies = [httpx.ConnectError("[WinError 10054]"), httpx.RemoteProtocolError("closed")]
    assert llm_call.post({}) == ANSWER
    assert azure.slept == [2, 4]
    with llm_usage.task("analysis", background=True):
        assert refused(azure, httpx.ConnectError("[WinError 10054]")) == "WorkStation couldn't reach it"
    assert azure.slept == [2, 4]


def test_no_answer_in_two_minutes_isnt_asked_again(azure):
    assert refused(azure, httpx.ReadTimeout("The read operation timed out")) == "it took longer than 2 minutes"
    assert len(azure.requests) == 1


@pytest.mark.parametrize("reply, reason", [
    (401, "it didn't accept the API key. Check it in Settings → AI model"),
    (404, "it couldn't be found. Check the endpoint and model in Settings → AI model"),
    (httpx.Response(400, json={"error": {"message": "The prompt is too long."}}), "The prompt is too long (HTTP 400)"),
    (httpx.Response(403, text="<html>Blocked by the proxy</html>"), "it refused the request (HTTP 403)"),
    (httpx.UnsupportedProtocol("Request URL is missing an 'http://' or 'https://' protocol."),
     "its endpoint should start https://. Check it in Settings → AI model"),
])
def test_says_what_to_do_about_the_rest(azure, reply, reason):
    assert refused(azure, reply) == reason
    assert len(azure.requests) == 1


def test_says_when_its_waiting(azure):
    said = []
    azure.replies = [(429, "20"), httpx.ConnectError("no")]
    with llm_usage.task("ask", on_wait=said.append):
        llm_call.post({})
    assert said == ["The AI model is busy. Trying again in 20 seconds…", None,
                    "Couldn't reach the AI model. Trying again in 4 seconds…", None]


def test_a_task_can_have_less_patience(azure):
    azure.replies = [429, 429]
    with llm_usage.task("ask_title", patience=5), pytest.raises(httpx.HTTPStatusError):
        llm_call.post({})
    assert azure.slept == [2]


def test_the_default_tier_doesnt_keep_the_flex_time_limit(azure):
    """Flex may queue a request for ten minutes. The call that replaces it shouldn't take that long to give up."""
    azure.replies = [httpx.ReadTimeout("queued too long"), httpx.ReadTimeout("still nothing")]
    with llm_usage.task("analysis", background=True), pytest.raises(httpx.ReadTimeout):
        analyse.complete_json("sys", "user")
    assert [r.extensions["timeout"]["read"] for r in azure.requests] == [analyse.FLEX_TIMEOUT, llm_call.TIMEOUT]
