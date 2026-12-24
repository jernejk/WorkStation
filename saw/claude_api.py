"""Claude through Anthropic's API, with the user's own API key (pay as you go).

Only the key saved in Settings and Anthropic's own address are used: an ``ANTHROPIC_*`` variable or an Anthropic
sign-in on this PC never changes who is billed or where work content goes. Errors are worded here from their type and
status, so a response body or the key never reaches the screen or the log.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from . import llm_call, llm_usage, secret
from .claude_code import add_usage, effort, unfence
from .config import Subscription
from .github_model import _prompt

API = "https://api.anthropic.com"
SUGGESTED = "claude-opus-5-5"  # listed first; the person chooses
MAX_TOKENS = 16000  # the model's thinking counts towards it
# These can hand a declined request to another Claude model, which Anthropic chooses.
FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-")
FALLBACK_BETA = "server-side-fallback-2026-07-01"
BUSY = llm_call.BUSY | {529}
_JSON = "\n\nReply with the JSON object only: no introduction and no Markdown fences."


@contextmanager
def _client(sub: Subscription, timeout: float):
    import anthropic  # loaded only when this provider is used

    # ANTHROPIC_LOG=debug would otherwise log what's sent.
    logging.getLogger("anthropic").setLevel(logging.WARNING)
    # An explicit key and address stop the SDK reading either from the environment or an Anthropic profile.
    with anthropic.Anthropic(api_key=secret.unprotect(sub.credential), base_url=API, max_retries=0,
                             timeout=anthropic.Timeout(timeout, connect=llm_call.CONNECT), open_telemetry=False) as client:
        client._custom_headers = {}  # it adds ANTHROPIC_CUSTOM_HEADERS, which could replace the key
        yield client


def _send(call, request: dict):
    """One request, waiting and trying again as ``llm_call`` does for Azure."""
    import anthropic

    job = llm_usage.current()
    started, tries = time.monotonic(), 0
    while True:
        try:
            return call(**request)
        except anthropic.APIConnectionError as e:
            error, asked, what = e, None, "Couldn't reach Claude"
            busy = not job.background and not isinstance(e, anthropic.APITimeoutError)
            detail = e.__class__.__name__
        except anthropic.APIStatusError as e:
            if e.status_code == 400 and "effort" in e.message and request.pop("output_config", None):
                continue  # not every model takes a reasoning effort
            error, asked, what = e, llm_call._asked(e.response), "Claude is busy"
            busy = e.status_code in BUSY
            detail = f"HTTP {e.status_code} {e.type or ''}".strip()
        except (anthropic.AnthropicError, AttributeError):  # the latter: a web page where the model list should be
            raise ValueError("Claude couldn't answer. Please try again.") from None
        if not llm_call.try_again(job, tries, started, asked, busy, what, detail):
            raise ValueError(_reason(error, asked)) from None
        tries += 1


def _reason(e, asked: float | None) -> str:
    import anthropic

    if isinstance(e, anthropic.APITimeoutError):
        return "Claude didn't answer in time. Try again or ask a narrower question."
    if isinstance(e, anthropic.APIConnectionError):
        return "Couldn't reach Anthropic. Check your internet connection and try again."
    code = e.status_code
    if code == 401:
        return "Anthropic didn't accept the API key. Check it under Settings → AI model."
    if code == 402 or e.type == "billing_error" or "credit balance" in e.message.lower():
        return "Anthropic couldn't bill this key. Check the credit and billing in the Claude Console, then try again."
    if code == 403:
        return "This API key isn't allowed to do that. Check its workspace and permissions in the Claude Console."
    if code == 404:
        return "That model isn't available to this API key. Load the models and choose another."
    if code == 413:
        return "That's too much to send at once. Remove an attachment or ask a narrower question."
    if code == 429:
        when = f"in {llm_call._length(asked)}" if asked else "in a few minutes"
        return f"This API key has reached Anthropic's rate limit. Try again {when}."
    if code == 529:
        return "Claude is busy. Try again in a few minutes."
    if code >= 500:
        return f"Anthropic is having trouble (HTTP {code}). Try again in a few minutes."
    return f"Anthropic refused the request (HTTP {code}). Try another model."


def models(sub: Subscription) -> list[dict]:
    with _client(sub, 60) as client:
        found = _send(lambda: list(client.models.list(limit=1000)), {})
    found = [m for m in found if getattr(m, "lifecycle", None) != "retired"]
    found.sort(key=lambda m: (m.id == SUGGESTED, m.created_at), reverse=True)
    return [{"id": m.id, "name": m.display_name} for m in found]


def complete(sub: Subscription, body: dict, timeout: float, lookup=None) -> dict:
    from .ask import MAX_TOOL_ROUNDS

    system, prompt, images = _prompt(body["input"])
    if body.get("text"):
        system += _JSON
    content = [{"type": "image", "source": {"type": "base64", "media_type": i["mimeType"], "data": i["data"]}}
               for i in images]
    content.append({"type": "text", "text": prompt})
    request = {
        "model": sub.model, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": content}],
        # Caches the tools and instructions, which are the same for every lookup in an answer.
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
    }
    if level := effort(body):
        request["output_config"] = {"effort": level}
    if sub.model.startswith(FALLBACK_MODELS):
        request.update(betas=[FALLBACK_BETA], fallbacks="default")
    tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
             for t in body.get("tools", [])] if lookup else []
    if tools:
        request["tools"] = tools
    usage = {"input_tokens": 0, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 0}
    with _client(sub, timeout) as client:
        for turn in range(MAX_TOOL_ROUNDS + 1):
            reply = _send(client.beta.messages.create, request)
            if not hasattr(reply, "stop_reason"):
                raise ValueError("Claude couldn't answer. Please try again.")  # a firewall's web page, say
            add_usage(usage, reply.usage.model_dump())
            if reply.stop_reason == "refusal":
                raise ValueError("Claude declined to answer this. Reword the question or choose another model.")
            if reply.stop_reason in ("max_tokens", "model_context_window_exceeded"):
                raise ValueError("Claude couldn't fit the whole answer. Try a narrower question.")
            calls = [b for b in reply.content if b.type == "tool_use"]
            if not calls or not tools:
                text = "".join(b.text for b in reply.content if b.type == "text").strip()
                if not text:
                    raise ValueError("Claude returned no answer. Please try again.")
                return {"output_text": unfence(text) if body.get("text") else text, "usage": usage}
            if turn == MAX_TOOL_ROUNDS:
                break
            # The reply goes back exactly as it came, thinking included, with every result in one message.
            request["messages"] += [
                {"role": "assistant", "content": reply.content},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": c.id,
                                              "content": lookup(c.name, dict(c.input))} for c in calls]},
            ]
    return {"output_text": "I ran out of lookups before I could finish. Try a narrower question.", "usage": usage}
