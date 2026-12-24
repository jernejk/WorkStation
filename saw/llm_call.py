"""One request to the AI model: how long to wait for it, when to try again, and what to say when it doesn't answer.

``analyse.complete_json`` and Ask's ``call_model`` both send through ``post``, so every feature behaves the same way:

- Busy (HTTP 429, 500, 502, 503 or 504): it tries again up to three times, never sooner than Azure asked (Retry-After).
- There's a limit on the waiting: another try starts within 90 seconds of the first when someone's waiting, or ten
  minutes for background work. When Azure asks for longer than that, it stops straight away and says so.
- A connection that fails is tried again only when someone's waiting. Background work is picked up by the next run.
- No answer in two minutes isn't tried again: whoever asked has waited long enough.

Asking the model changes nothing in Azure, so sending a request again is safe: at worst, each try uses its tokens.
"""

from __future__ import annotations

import logging
import math
import textwrap
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from . import llm_usage
from .config import Subscription, settings

log = logging.getLogger(__name__)

TIMEOUT = 120  # seconds to wait for an answer
CONNECT = 15  # seconds to wait to reach Azure at all
WAITS = (2, 4, 8)  # seconds before each new try, when Azure doesn't say how long
WAITING, BACKGROUND = 90, 600  # seconds after the first try that another may start: someone's waiting, or no one is
BUSY = frozenset({429, 500, 502, 503, 504})
SLOW = (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)


def subscribed(sub: Subscription, body: dict, timeout: float = TIMEOUT, lookup=None) -> dict:
    from . import chatgpt_model, claude_api, claude_code, github_model

    if sub.provider == "claude_api":
        return claude_api.complete(sub, body, timeout, lookup)

    if sub.provider == "claude_code":
        return claude_code.complete(sub, body, timeout, lookup)

    if sub.provider == "chatgpt":
        return chatgpt_model.complete(sub, body, timeout)

    if sub.provider == "copilot":
        return github_model.complete(sub, body, timeout, lookup)
    raise ValueError("Choose an AI provider in Settings.")


def post(body: dict, timeout: float = TIMEOUT, retry: frozenset[int] = BUSY) -> dict:
    """Azure's answer to one Responses API request. When there isn't one, this raises httpx's own error, worded to read
    on from "The AI model didn't answer: ..."; the technical detail goes to the log."""
    sub = settings._subscription
    if sub:
        return subscribed(sub, body, timeout)
    job = llm_usage.current()
    url = settings.llm_base_url.rstrip("/") + "/responses"
    headers = {"api-key": settings.llm_api_key, "Content-Type": "application/json"}
    started, tries = time.monotonic(), 0
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=CONNECT)) as http:
        while True:
            try:
                r = http.post(url, headers=headers, json=body)
            except httpx.TransportError as e:
                what, asked = "Couldn't reach the AI model", None
                again = not job.background and not isinstance(e, (*SLOW, httpx.UnsupportedProtocol))
                detail = f"{e.__class__.__name__}: {e}"
                failed = type(e)(_no_answer(e, timeout))
                failed.__cause__ = e
            else:
                if r.is_success:
                    return r.json()
                if r.status_code == 400 and "reasoning" in r.text and body.pop("reasoning", None):
                    continue  # not every model takes a reasoning effort
                what, asked = "The AI model is busy", _asked(r)
                again = r.status_code in retry
                detail = f"HTTP {r.status_code}: {_message(r) or ' '.join(r.text[:200].split())}"
                failed = httpx.HTTPStatusError(_reason(r, asked), request=r.request, response=r)
            flex = " on Flex" if "service_tier" in body else ""
            if not try_again(job, tries, started, asked, again, what, detail, flex):
                raise failed
            tries += 1


def try_again(job: llm_usage.Task, tries: int, started: float, asked: float | None, busy: bool,
              what: str, detail: str, note: str = "") -> bool:
    """Waits before another try and says so. False when this failure isn't worth another, or there's no time or tries
    left. ``asked``: the seconds the provider asked WorkStation to wait."""
    patience = job.patience if job.patience is not None else BACKGROUND if job.background else WAITING
    wait = asked or WAITS[min(tries, len(WAITS) - 1)]
    again = busy and tries < len(WAITS) and time.monotonic() - started + wait <= patience
    log.info("AI model: no answer for %s%s (%s)%s", job.name, note, detail,
             f"; trying again in {_length(wait)}" if again else "")
    if not again:
        return False
    if job.on_wait:
        job.on_wait(f"{what}. Trying again in {_length(wait)}…")
    time.sleep(wait)
    if job.on_wait:
        job.on_wait(None)
    return True


def _asked(r: httpx.Response) -> float | None:
    """How many seconds Azure asked WorkStation to wait (Retry-After: seconds or a date), or None if it didn't say."""
    raw = r.headers.get("retry-after") or ""
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):
            return None
    return seconds if 0 < seconds < math.inf else None


def _no_answer(e: httpx.TransportError, timeout: float) -> str:
    if isinstance(e, SLOW):
        return f"it took longer than {_length(timeout)}"
    if isinstance(e, httpx.UnsupportedProtocol):  # .env can hold an address that Settings would refuse
        return "its endpoint should start https://. Check it in Settings → AI model"
    return "WorkStation couldn't reach it"


def _reason(r: httpx.Response, asked: float | None) -> str:
    code = r.status_code
    if code == 401:
        return "it didn't accept the API key. Check it in Settings → AI model"
    if code == 404:
        return "it couldn't be found. Check the endpoint and model in Settings → AI model"
    if code != 429 and code < 500:
        return f"{_message(r) or 'it refused the request'} (HTTP {code})"
    text = "it's busy" if code == 429 else f"it's having trouble (HTTP {code})"
    return f"{text}, and asked WorkStation to wait {_length(asked)}" if asked else text


def _message(r: httpx.Response) -> str:
    """Azure's own words for what went wrong, or "" when it sent something else (a web page from a firewall, say)."""
    try:
        got = r.json()
        error = got.get("error", got)
        text = error.get("message") if isinstance(error, dict) else error
    except (AttributeError, ValueError):
        return ""
    return textwrap.shorten(str(text or ""), 150, placeholder="…").rstrip(".")


def _length(seconds: float) -> str:
    """20 seconds, 5 minutes, 24 hours: rounded up, so nobody's told to come back too soon."""
    size, unit = next(((n, u) for n, u in ((3600, "hour"), (60, "minute")) if seconds > 1.5 * n), (1, "second"))
    n = math.ceil(seconds / size)
    return f"{n} {unit}{'' if n == 1 else 's'}"
