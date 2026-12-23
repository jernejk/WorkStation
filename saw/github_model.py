"""GitHub Copilot subscription via the official SDK, with only WorkStation's own tools."""

import asyncio
import json
import os
import tempfile
import threading
from contextlib import asynccontextmanager

from . import llm_usage, secret
from .config import Subscription

# A runtime per request keeps credentials, prompts and files isolated. Limit concurrent collectors.
_slots = threading.BoundedSemaphore(2)


@asynccontextmanager
async def _client(sub: Subscription):
    from copilot import CopilotClient, RuntimeConnection

    # No inherited GitHub login, alternate model provider, project instructions or WorkStation secrets.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "USERPROFILE",
        "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS",
    }}
    env["COPILOT_TELEMETRY_DISABLED"] = "true"
    with tempfile.TemporaryDirectory(prefix="workstation-") as folder:
        env["HOME"] = folder
        runtime = RuntimeConnection.for_spawned_stdio(base_directory=folder, working_directory=folder, env=env)
        auth = {"token": secret.unprotect(sub.credential), "use_logged_in_user": False}
        async with CopilotClient(mode="empty", runtime=runtime, github=auth, observability={"log_level": "error"}) as client:
            yield client


def _run(sub: Subscription, operation, timeout):
    async def run():
        async with asyncio.timeout(timeout):
            async with _client(sub) as client:
                return await operation(client)

    try:
        with _slots:
            return asyncio.run(run())
    except TimeoutError:
        raise ValueError("GitHub Copilot took too long to answer. Check your connection and try again.") from None
    except Exception as e:
        # SDK errors can contain response bodies. Don't put those in the UI or logs.
        if any(word in str(e).lower() for word in ("quota", "limit exceeded", "429", "credits")):
            raise ValueError("GitHub Copilot has reached a usage limit. Check your plan and try again later.") from None
        raise ValueError("Couldn't reach GitHub Copilot. Check the runtime download, your Copilot Requests token, "
                         "model access and your organisation’s Copilot policy.") from None


def models(sub: Subscription) -> list[dict]:
    async def available(client):
        return [{"id": m.id, "name": m.name} for m in await client.list_models()
                if not m.policy or m.policy.state.value != "disabled"]

    return _run(sub, available, 90)


def _prompt(items):
    system, *history, question = items
    parts = question["content"]
    attachments = []
    if isinstance(parts, list):
        for part in parts:
            if part["type"] == "input_image":
                mime, data = part["image_url"].split(";base64,", 1)
                attachments.append({"type": "blob", "mimeType": mime.removeprefix("data:"), "data": data})
        parts = "\n".join(p["text"] for p in parts if p["type"] == "input_text")
    if history:
        parts = f"Earlier conversation (JSON):\n{json.dumps(history, ensure_ascii=False)}\n\nCurrent question:\n{parts}"
    return system["content"], parts, attachments


def complete(sub: Subscription, body: dict, timeout: float, lookup=None) -> dict:
    from copilot import Tool, ToolResult, ToolSet
    from copilot.session_events import AssistantUsageData

    from .ask import MAX_TOOL_ROUNDS

    system, prompt, attachments = _prompt(body["input"])
    usage = {"input_tokens": 0, "output_tokens": 0}
    job = llm_usage.current()

    def observe(event):
        if isinstance(event.data, AssistantUsageData):
            usage["input_tokens"] += event.data.input_tokens or 0
            usage["output_tokens"] += event.data.output_tokens or 0

    async def handle(call):
        # Run on the caller's event loop so the database session stays on its thread.
        return ToolResult(text_result_for_llm=lookup(call.tool_name, call.arguments or {}))

    tools = [Tool(t["name"], t["description"], parameters=t["parameters"], handler=handle,
                  skip_permission=True, defer="never") for t in body.get("tools", [])] if lookup else []

    async def send(client):
        async with await client.create_session(
            model=sub.model, system_message={"mode": "replace", "content": system},
            tools={"available_tools": ToolSet().add_custom("*") if tools else [], "definitions": tools,
                   "large_output": {"enabled": False}},
            github={"telemetry_enabled": False, "interactive_user": job.name == "ask"},
            events={"on_event": observe}, enable_config_discovery=False,
        ) as session:
            answer = await session.send_and_wait(prompt, attachments=attachments, timeout=timeout,
                                                 max_tool_turns=MAX_TOOL_ROUNDS if tools else None)
            return answer.data.content if answer else ""

    text = _run(sub, send, timeout).strip()
    if not text:
        raise ValueError("GitHub Copilot returned no answer. Check model access and remaining credits.")
    if body.get("text") and text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return {"output_text": text, "usage": usage}
