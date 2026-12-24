"""Client for the Logic App proxy that fronts the Work IQ MCP connectors.

The proxy takes ``{server, path, rpc}`` and relays the JSON-RPC body to the
named connector, returning ``{status, code, headers, body}``. The connector
answers with an SSE frame (base64 in ``body.$content``).
"""

import base64
import itertools
import json
import logging
import re

import httpx

log = logging.getLogger(__name__)

PATHS = {
    "mail": "/servers/mcp_MailTools",
    "me": "/servers/mcp_MeServer",
    "calendar": "/servers/mcp_CalendarTools",
    "teams": "/servers/mcp_TeamsServer",
    "copilot": "/servers/mcp_M365Copilot",
    "onedrive": "/servers/mcp_OneDriveRemoteServer",
    "sharepoint": "/servers/mcp_SharePointRemoteServer",
    "word": "/servers/mcp_WordServer",
    "ppadmin": "/mcp/EnvironmentManagement",
}
# WorkStation never changes anything in Microsoft 365: tools that send, create or change are refused here,
# whatever the connector offers (Work IQ Word, for example, can create documents and add comments). The exceptions,
# each behind its own setting and only on my click: ``draft`` (an email draft in Outlook, never sent, #194),
# ``post_chat`` / ``unpost_chat`` (a reply I've written and checked, posted in its own Teams chat, and taken back), and
# ``block_event`` / ``unblock_event`` (a block of time on my own calendar with no one invited, and taken back, #11).
WRITE_TOOL = re.compile(
    r"^(?:\w+_)?(send|create|update|delete|add|reply|forward|post|move|accept|decline|cancel|set|upload|share|"
    r"patch|remove|mark|flag|copy|rename|invite|tentative)", re.I)
# The only tools that write, and only through ``draft``: each makes a draft in my mailbox and sends nothing.
DRAFT_TOOLS = {"CreateDraftMessage", "ReplyToMessage", "ReplyAllToMessage"}
# Never passed on: sendImmediately sends the reply, and the reply tools' recipient overrides "patch before sending".
DRAFT_NEVER = {"sendImmediately", "toRecipients", "ccRecipients", "bccRecipients"}
# Read-only REST connectors behind the same proxy (always GET).
REST = {"planner", "todo", "engage", "onenote", "users"}
# Tool names as a connector lists them (tools/list), per server: the proxy's names differ from Microsoft's published ones
# ("CreateEvent" or "mcp_CalendarTools_graph_createEvent"), so they're looked up rather than assumed.
TOOLS_FOR = 3600  # seconds a tool list is kept
_tools: dict[str, tuple[float, dict[str, dict]]] = {}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name or "").lower())


class McpError(RuntimeError):
    pass


class McpProxyHttpError(McpError):
    """The proxy itself returned an HTTP error, not an error inside the connector response."""

    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        super().__init__(f"proxy HTTP {status_code}: {text[:300]}")


class McpToolError(McpError):
    """The connector answered, and the tool said no (or there's no such tool, or WorkStation didn't call it): nothing
    was done. Any other McpError (a timeout, a server error) leaves it open whether a write happened."""


def _decode_body(raw) -> str | dict | None:
    if isinstance(raw, dict) and "$content" in raw:
        return base64.b64decode(raw["$content"]).decode("utf-8", errors="replace")
    return raw


def _sse_payload(txt: str) -> str:
    data = "".join(line[5:].strip() for line in txt.splitlines() if line.startswith("data:"))
    return data or txt


def parse_tool_text(text: str):
    """Tool results are text, sometimes prefixed with prose, sometimes wrapping
    the Graph response in ``rawResponse``."""
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        return {"text": text}
    obj, _ = json.JSONDecoder().raw_decode(text[min(starts):])
    if isinstance(obj, dict) and isinstance(obj.get("rawResponse"), str):
        obj = json.loads(obj["rawResponse"])
    return obj


class McpClient:
    direct = False

    def __init__(self, url: str, timeout: float = 180.0):
        if not url:
            raise McpError("SAW_PROXY_URL is not configured")
        self.url = url
        self.http = httpx.Client(timeout=timeout)
        self._ids = itertools.count(1)
        self.calls = 0

    def close(self):
        self.http.close()

    def rpc(self, server: str, method: str, params: dict | None = None):
        body = {
            "server": server,
            "path": PATHS[server],
            "rpc": {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params or {}},
        }
        self.calls += 1
        r = self.http.post(self.url, json=body)
        if r.status_code >= 400:
            raise McpProxyHttpError(r.status_code, r.text)
        env = r.json()
        raw = _decode_body(env.get("body"))
        if env.get("status") != "Succeeded":
            raise McpError(f"{server}.{method}: connector {env.get('status')} {env.get('code')}: {str(raw)[:400]}")
        if isinstance(raw, dict):
            return raw.get("result", raw)
        msg = json.loads(_sse_payload(raw or "{}"))
        if "error" in msg:
            raise McpError(f"{server}.{method}: {msg['error']}")
        return msg.get("result", {})

    def call(self, server: str, tool: str, args: dict | None = None):
        if WRITE_TOOL.match(tool):
            raise McpError(f"{server}.{tool}: WorkStation is read-only")
        return self._tool(server, tool, args)

    def draft(self, tool: str, args: dict):
        """Save an email draft in my Outlook Drafts (saw/drafts.py, #194), only when Settings → Email drafts is on. Only
        the draft tools, only on the mail connector, and never sent: sendImmediately is always false and the reply tools'
        recipient overrides (which patch the draft "before sending") are dropped."""
        if tool not in DRAFT_TOOLS:
            raise McpError(f"mail.{tool}: WorkStation only saves drafts")
        args = {k: v for k, v in args.items() if k not in DRAFT_NEVER}
        if tool != "CreateDraftMessage":
            args["sendImmediately"] = False
        return self._tool("mail", tool, args)

    def post_chat(self, chat_id: str, html: str):
        """Post my reply in a Teams chat (saw/drafts.py ``post``, Settings → Teams replies): the one message WorkStation
        sends, and only the one I've read, edited and clicked Post on. The arguments are built here, never passed
        through: no mentions, cards, attachments or importance."""
        if not chat_id or not html:
            raise McpError("teams.SendMessageToChat: a chat and a message are needed")
        return self._tool("teams", "SendMessageToChat", {"chatId": chat_id, "content": html, "contentType": "html"})

    def unpost_chat(self, chat_id: str, message_id: str):
        """Take back a message ``post_chat`` posted (Undo, shortly after): saw/drafts.py checks it's one of mine."""
        if not chat_id or not message_id:
            raise McpError("teams.DeleteChatMessage: a chat and a message are needed")
        return self._tool("teams", "DeleteChatMessage", {"chatId": chat_id, "messageId": message_id})

    def tools(self, server: str) -> dict[str, dict]:
        """The connector's tools by name, each {"name", "schema"}: from tools/list, kept for TOOLS_FOR seconds."""
        import time

        cached = _tools.get(server)
        if cached and time.monotonic() - cached[0] < TOOLS_FOR:
            return cached[1]
        res = self.rpc(server, "tools/list")
        found = {t["name"]: {"name": t["name"], "schema": t.get("inputSchema") or {}}
                 for t in (res.get("tools") or []) if isinstance(t, dict) and t.get("name")}
        _tools[server] = (time.monotonic(), found)
        return found

    def find_tool(self, server: str, name: str) -> dict:
        """The tool whose name ends in ``name`` (any case, any prefix), e.g. "getSchedule" finds "GetSchedule" or
        "mcp_CalendarTools_graph_getSchedule". McpError if the connector has none."""
        want = _norm(name)
        for tool in self.tools(server).values():
            if _norm(tool["name"]).endswith(want):
                return tool
        raise McpToolError(f"{server}: the connector has no {name} tool")

    def free_busy(self, emails: list[str], start: str, end: str, interval: int = 15):
        """Free/busy for these people (saw/availability.py): Graph getSchedule, a read."""
        tool = self.find_tool("calendar", "getSchedule")
        return self.call("calendar", tool["name"], {
            "schedules": emails, "startTime": {"dateTime": start.rstrip("Z"), "timeZone": "UTC"},
            "endTime": {"dateTime": end.rstrip("Z"), "timeZone": "UTC"}, "availabilityViewInterval": interval})

    def get_event(self, event_id: str):
        """One event on my calendar, as Graph has it now (a read)."""
        tool = self.find_tool("calendar", "getEvent")
        return self.call("calendar", tool["name"], {"eventId": event_id})

    def block_event(self, subject: str, start: str, end: str, body_html: str = "", transaction_id: str | None = None):
        """Book a block of time on my own calendar (saw/schedule.py ``book``, #11), only when Settings → Scheduling →
        Book blocks is on and I've clicked Book. The arguments are built here, never passed through: no one invited (an
        empty attendee list, never even me), no online meeting, Busy and private where the connector takes them, and a
        transaction id so a retry can't book it twice. Times are UTC ("2026-12-09T03:00:00Z")."""
        if not subject or not start or not end:
            raise McpToolError("calendar.createEvent: a title, a start and an end are needed")
        tool = self.find_tool("calendar", "createEvent")
        props = set((tool["schema"].get("properties") or {}))
        args = {"subject": subject, "start": {"dateTime": start.rstrip("Z"), "timeZone": "UTC"},
                "end": {"dateTime": end.rstrip("Z"), "timeZone": "UTC"}}
        for key in ("attendees_addresses", "attendees_types", "attendees_names", "attendees"):
            if key in props or (key == "attendees_addresses" and not props):
                args[key] = []
        for key, value in (("isOnlineMeeting", False), ("showAs", "busy"), ("sensitivity", "private"),
                           ("transactionId", transaction_id)):
            if key in props and value is not None:
                args[key] = value
        if body_html and "body" in props:
            args["body"] = {"contentType": "HTML", "content": body_html}
        return self._tool("calendar", tool["name"], args)

    def block_dedupes(self) -> bool:
        """Whether the connector's createEvent takes a transactionId, so the server keeps a retry from booking twice."""
        props = self.find_tool("calendar", "createEvent")["schema"].get("properties") or {}
        return "transactionId" in props

    def unblock_event(self, event_id: str):
        """Delete a block ``block_event`` booked (Undo, or Delete block). saw/schedule.py ``unbook`` reads it first and
        refuses if anyone has been added (deleting would send them a cancellation) or it's been changed."""
        if not event_id:
            raise McpToolError("calendar.deleteEvent: an event is needed")
        tool = self.find_tool("calendar", "deleteEvent")
        return self._tool("calendar", tool["name"], {"eventId": event_id})

    def _tool(self, server: str, tool: str, args: dict | None):
        res = self.rpc(server, "tools/call", {"name": tool, "arguments": args or {}})
        texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
        if res.get("isError"):
            raise McpToolError(f"{server}.{tool}: {' '.join(texts)[:500]}")
        return parse_tool_text(texts[0] if texts else "")

    def rest_bytes(self, server: str, path: str) -> tuple[bytes | None, str | None]:
        """GET a binary resource (e.g. a profile photo) through a REST connector: (bytes, content type), or (None, None)."""
        if server not in REST:
            raise McpError(f"{server} is not a REST connector")
        self.calls += 1
        r = self.http.post(self.url, json={"server": server, "path": path, "queries": {}})
        if r.status_code >= 400:
            raise McpError(f"proxy HTTP {r.status_code}: {r.text[:300]}")
        env = r.json()
        body = env.get("body")
        if env.get("status") != "Succeeded" or not isinstance(body, dict) or "$content" not in body:
            return None, None
        return base64.b64decode(body["$content"]), body.get("$content-type") or "image/jpeg"

    def rest(self, server: str, path: str, queries: dict | None = None):
        """GET through a read-only REST connector. Returns the connector's JSON body (or text, e.g. HTML)."""
        if server not in REST:
            raise McpError(f"{server} is not a REST connector")
        self.calls += 1
        r = self.http.post(self.url, json={"server": server, "path": path, "queries": queries or {}})
        if r.status_code >= 400:
            raise McpError(f"proxy HTTP {r.status_code}: {r.text[:300]}")
        env = r.json()
        body = _decode_body(env.get("body"))
        if env.get("status") != "Succeeded":
            raise McpError(f"{server} GET {path.split('?')[0][:80]}: {env.get('code')} {str(body)[:300]}")
        if isinstance(body, str):
            try:
                body = json.loads(body or "null")
            except json.JSONDecodeError:
                pass  # e.g. OneNote page content is HTML
        return body


def m365_client(timeout: float = 180) -> McpClient:
    """Use the chosen connection only. A failed request must never switch accounts or transports."""
    from .config import settings

    if settings.direct_outlook:
        from .graph import GraphClient

        return GraphClient(timeout=min(timeout, 60))
    return McpClient(settings.proxy_url, timeout=timeout)
