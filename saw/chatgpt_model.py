"""ChatGPT plan usage on the public Responses API. Consume the complete stream, including terminal errors."""

import json

import httpx

from . import chatgpt_auth
from .config import Subscription


def _failure(status: int, error: dict) -> ValueError:
    code = error.get("code")
    if status == 429 or code in ("subscription_sharing_usage_limit_exceeded", "rate_limit_exceeded"):
        return ValueError("ChatGPT has reached a usage limit. Check your plan and credits in ChatGPT Settings.")
    if status in (401, 403) or code == "subscription_sharing_usage_unavailable":
        return ValueError("ChatGPT plan access is unavailable. Check your permissions and sign in again.")
    return ValueError("ChatGPT couldn't answer. Check that your plan supports this model and request.")


def _completed(response: httpx.Response) -> dict:
    for line in response.iter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        event = json.loads(data)
        result = event.get("response") or {}
        if event.get("type") == "response.completed" and result.get("status") == "completed":
            return result
        if event.get("type") in ("error", "response.failed", "response.incomplete"):
            raise _failure(200, result.get("error") or event.get("error") or event)
    raise ValueError("The ChatGPT response ended before it was complete. Please try again.")


def _request(sub: Subscription, body: dict | None, timeout: float):
    path = "/models" if body is None else "/responses"
    rejected = ""
    try:
        with httpx.Client(timeout=timeout) as http:
            for attempt in range(2):
                token = chatgpt_auth.access(sub, rejected)
                with http.stream("GET" if body is None else "POST", chatgpt_auth.RESOURCE + path,
                                 headers={"Authorization": f"Bearer {token}"}, json=body) as response:
                    if response.status_code == 401 and not attempt:
                        rejected = token
                        continue
                    if not response.is_success:
                        response.read()
                        try:
                            error = response.json().get("error") or {}
                        except (ValueError, AttributeError):
                            error = {}
                        raise _failure(response.status_code, error if isinstance(error, dict) else {})
                    if body is not None:
                        return _completed(response)
                    response.read()
                    return response.json()
    except (httpx.HTTPError, json.JSONDecodeError, AttributeError, TypeError):
        raise ValueError("Couldn't read the reply from ChatGPT. Check your connection and try again.") from None


def models(sub: Subscription) -> list[dict]:
    data = _request(sub, None, 30)
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise ValueError("ChatGPT didn't return a model list. Sign in again and retry.")
    return [{"id": m["slug"], "name": m.get("display_name") or m["slug"]}
            for m in data.get("models", []) if m.get("slug") and m.get("visibility") == "list"]


def complete(sub: Subscription, body: dict, timeout: float) -> dict:
    # No Azure deployment name, reasoning settings, service tier or key. Keep Ask's tool calls stateless.
    system, *items = body["input"]
    payload = {"model": sub.model, "instructions": system["content"], "input": items, "store": False, "stream": True}
    if body.get("tools"):
        payload.update(tools=body["tools"], include=["reasoning.encrypted_content"])
    else:
        payload["instructions"] += "\nReturn only the requested JSON object, without Markdown fences."
    return _request(sub, payload, timeout)
