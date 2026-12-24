"""The language model's settings. .env gives the defaults (SAW_LLM_*); Settings can change them, saved in the database.

Azure settings stay in ``settings.llm_*``. An optional subscription takes precedence for model requests. The API loads them at
startup and after a change; the worker checks the database before each run, so a worker in another process picks
up a change within a minute. The API key is saved with ``saw.secret`` and never sent back to the browser.
"""

import logging
import re
import time

import httpx
from sqlalchemy.orm import Session

from . import secret
from .config import Subscription, settings
from .state import get_state, set_state

log = logging.getLogger(__name__)

KEY = "llm.config"
FIELDS = ("base_url", "model", "reasoning_effort", "api_key")
EFFORTS = ("", "none", "minimal", "low", "medium", "high", "xhigh")
# As .env set them, before anything saved in Settings.
ENV = {f: getattr(settings, f"llm_{f}") for f in FIELDS}


def clean_base_url(url: str) -> str:
    """An endpoint as pasted: trims spaces, a trailing slash and a trailing /responses (added for each call)."""
    url = (url or "").strip().rstrip("/")
    return url[: -len("/responses")] if url.endswith("/responses") else url


def _saved(s: Session) -> dict:
    return get_state(s, KEY) or {}


def effective(s: Session) -> tuple[dict, dict]:
    """(values, source per field: "saved" or "env")."""
    saved = _saved(s)
    values, sources = {}, {}
    for f in FIELDS:
        values[f], sources[f] = ENV[f], "env"
        if f not in saved:
            continue
        if f == "api_key":
            try:
                values[f], sources[f] = secret.unprotect(saved[f]) if saved[f] else "", "saved"
            except ValueError as e:
                log.warning("the saved model API key can't be used (%s); using .env's", e)
        else:
            values[f], sources[f] = saved[f], "saved"
    return values, sources


def subscription(s: Session) -> Subscription | None:
    sub = _saved(s).get("subscription")
    return Subscription(**sub) if sub else None


def load(s: Session) -> None:
    values, _ = effective(s)
    for f in FIELDS:
        setattr(settings, f"llm_{f}", values[f])
    settings._subscription = subscription(s)


_last_check = 0.0


def refresh(s: Session, every: float = 60) -> None:
    """For a separate worker process: load again, at most every ``every`` seconds."""
    global _last_check
    if time.monotonic() - _last_check < every:
        return
    _last_check = time.monotonic()
    load(s)


def view(s: Session) -> dict:
    values, sources = effective(s)
    sub = subscription(s)
    key = values["api_key"]
    return {
        "provider": sub.provider if sub else "azure",
        "active_model": sub.model if sub else values["model"],
        "base_url": values["base_url"],
        "model": values["model"],
        "reasoning_effort": values["reasoning_effort"],
        "api_key_set": bool(key),
        "api_key_hint": f"…{key[-4:]}" if len(key) >= 12 else None,
        "sources": sources,
        "enabled": bool(sub.model and sub.credential) if sub else bool(values["base_url"] and key and values["model"]),
        "key_encrypted": secret.encrypted(),
        "efforts": list(EFFORTS),
    }


def validate(base_url: str, model: str, effort: str) -> tuple[str, str, str]:
    base_url, model, effort = clean_base_url(base_url), (model or "").strip(), (effort or "").strip().lower()
    if base_url and not re.match(r"^https?://[^\s/]+", base_url):
        raise ValueError("The endpoint should be a URL starting https://")
    if len(model) > 120 or re.search(r"\s", model):
        raise ValueError("The model (deployment name) can't contain spaces")
    if effort not in EFFORTS:
        raise ValueError(f"Reasoning effort should be one of: {', '.join(e for e in EFFORTS if e)}, or blank")
    return base_url, model, effort


def save(s: Session, base_url: str, model: str, effort: str, api_key: str | None, *, select: bool = False) -> dict:
    """Saves all three fields; the API key only when one is given (None or blank keeps the current one)."""
    base_url, model, effort = validate(base_url, model, effort)
    saved = dict(_saved(s))
    if "subscription" in saved and not select:
        # A deployment or daily check started before the user switched away.
        raise ValueError("The AI provider changed. Your selection has been kept.")
    saved.pop("subscription", None)
    saved.update(base_url=base_url, model=model, reasoning_effort=effort)
    if api_key and api_key.strip():
        saved["api_key"] = secret.protect(api_key.strip())
    set_state(s, KEY, saved)
    s.flush()
    load(s)
    return view(s)


def choose(s: Session, sub: Subscription) -> dict:
    saved = dict(_saved(s))
    saved["subscription"] = {"provider": sub.provider, "model": sub.model, "credential": sub.credential}
    set_state(s, KEY, saved)
    s.flush()
    load(s)
    return view(s)


def reset(s: Session) -> dict:
    """Back to .env's values."""
    set_state(s, KEY, None)
    s.flush()
    load(s)
    return view(s)


def test(base_url: str, model: str, effort: str, api_key: str, timeout: float = 60) -> dict:
    """One small Responses API call with these values: {ok, message, seconds}."""
    base_url, model, effort = validate(base_url, model, effort)
    if not (base_url and model and api_key):
        return {"ok": False, "message": "Needs an endpoint, a model and an API key.", "seconds": None}
    body: dict = {"model": model, "input": "Reply with the single word OK.", "max_output_tokens": 400}
    if effort:
        body["reasoning"] = {"effort": effort}
    started = time.monotonic()
    try:
        with httpx.Client(timeout=timeout) as http:
            r = http.post(base_url + "/responses", headers={"api-key": api_key, "Content-Type": "application/json"}, json=body)
            if r.status_code == 400 and "reasoning" in r.text:
                body.pop("reasoning", None)
                r = http.post(base_url + "/responses", headers={"api-key": api_key, "Content-Type": "application/json"}, json=body)
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"Couldn't reach the endpoint: {e}", "seconds": None}
    seconds = round(time.monotonic() - started, 1)
    if r.status_code >= 400:
        try:
            detail = (r.json().get("error") or {}).get("message") or r.text
        except ValueError:
            detail = r.text
        return {"ok": False, "message": f"HTTP {r.status_code}: {detail[:300]}", "seconds": seconds}
    note = "" if effort == "" or "reasoning" in body else f" (it doesn't accept reasoning effort '{effort}'; calls go without it)"
    return {"ok": True, "message": f"{model} answered in {seconds}s{note}.", "seconds": seconds}
