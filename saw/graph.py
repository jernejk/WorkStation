"""The Outlook subset of the connector interface, over delegated Microsoft Graph v1.0."""

import logging
import time
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import httpx

from . import graph_auth
from .mcp import DRAFT_TOOLS, McpClient, McpError, McpToolError
from .schedule import _event_time
from .text import iso_z

ME = "https://graph.microsoft.com/v1.0/me"
NOT_CONNECTED = "Not connected with direct sign-in"
TOOLS = {
    "me": ("GetMyDetails",),
    "mail": ("SearchMessagesQueryParameters", "SearchMessages", "GetMessage", "GetAttachments", *DRAFT_TOOLS),
    "calendar": ("ListCalendarView", "getSchedule", "getEvent", "createEvent", "deleteEvent"),
}
BLOCK_FIELDS = ("body", "attendees", "transactionId", "isOnlineMeeting", "showAs", "sensitivity")
# Query strings may contain searches or exclusions. The desktop and worker already suppress HTTP request logging.
logging.getLogger("httpx").setLevel(logging.WARNING)


def _id(value):
    if not value or value in (".", ".."):
        raise McpToolError("Missing Outlook item ID.")
    return quote(value, safe="")


def _delay(value, attempt):
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                return max(0, parsedate_to_datetime(value).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError):
                pass
    return 2 ** attempt


def _http(timeout):
    return httpx.Client(timeout=timeout, follow_redirects=False)


class GraphClient(McpClient):
    """Reuse the connector's read/write gates, draft sanitisation and private block builder."""

    direct = True

    def __init__(self, timeout=60):
        self.http = _http(timeout)
        self.tokens = graph_auth.Tokens()
        self.calls = 0

    def rpc(self, *args, **kwargs):
        raise McpToolError(NOT_CONNECTED)

    rest = rest_bytes = post_chat = unpost_chat = rpc

    def tools(self, server):
        return {name: {"name": name, "schema": {"properties": dict.fromkeys(BLOCK_FIELDS, {})}
                       if name == "createEvent" else {}} for name in TOOLS.get(server, ())}

    def _request(self, url, *, params=None, method="GET", data=None, write=None, prefer='outlook.timezone="UTC"'):
        try:
            target = httpx.URL(url)
        except (TypeError, httpx.InvalidURL):
            raise McpError("Invalid Microsoft Graph page address.") from None
        if (target.scheme != "https" or target.host != "graph.microsoft.com" or target.port not in (None, 443)
                or target.userinfo or target.fragment):
            raise McpError("Refused a page outside Microsoft Graph.")
        refreshed = False
        status = None
        for attempt in range(4):
            token = self.tokens.access(write, refresh=status == 401)
            self.calls += 1
            try:
                response = self.http.request(method, target, params=params, json=data,
                                             headers={"Authorization": f"Bearer {token}", "Prefer": prefer})
            except httpx.HTTPError:
                raise McpError("Microsoft Graph didn't answer. Try again later.") from None
            status = response.status_code
            if status == 401:
                if refreshed or attempt == 3:
                    raise graph_auth.SignInRequired(graph_auth.EXPIRED)
                refreshed = True
                continue
            if status in (429, 503):
                delay = _delay(response.headers.get("Retry-After"), attempt)
                # A 503 after a non-idempotent draft could mean it was saved. Don't risk a second copy.
                if attempt < 3 and delay <= 60 and (status == 429 or write != "email_drafts"):
                    time.sleep(delay)
                    continue
            if not response.is_success:
                if status == 404:
                    # Only Outlook's explicit item-not-found can settle a deletion in Schedule.
                    try:
                        code = response.json()["error"]["code"]
                    except (ValueError, TypeError, KeyError):
                        code = None
                    if code == "ErrorItemNotFound":
                        raise McpToolError("Outlook: ErrorItemNotFound")
                error = McpToolError if status in (400, 403, 404, 409, 422) else McpError
                raise error(f"Microsoft Graph HTTP {status}")
            if status == 204:
                return {}
            try:
                body = response.json()
            except ValueError:
                raise McpError("Microsoft Graph returned an unreadable answer.") from None
            if not isinstance(body, dict) or body.get("error"):
                raise McpError("Microsoft Graph returned an incomplete answer.")
            return body

    def _pages(self, url, params):
        rows = []
        for _ in range(100):
            page = self._request(url, params=params)
            if not isinstance(page.get("value"), list):
                raise McpError("Microsoft Graph returned an incomplete list.")
            rows.extend(page["value"])
            url, params = page.get("@odata.nextLink"), None
            if not url:
                return rows
        raise McpError("Too many pages from Microsoft Graph. Try a shorter window.")

    def _tool(self, server, tool, args):
        a = args or {}
        if tool not in TOOLS.get(server, ()):
            raise McpToolError(NOT_CONNECTED)
        if server == "me":
            return self._request(ME)
        if server == "mail":
            return self._mail(tool, a)
        return self._calendar(tool, a)

    def _mail(self, tool, a):
        url = ME + "/messages"
        if tool == "SearchMessagesQueryParameters":
            # Return one page at a time. The collector owns the watermark and page limit.
            # Keep Graph's default ids: the Logic App uses these ids and conversationIds too.
            link = a.get("nextLink") or url + a["queryParameters"]
            page = self._request(link, prefer='outlook.body-content-type="text"')
            if not isinstance(page.get("value"), list):
                raise McpError("Microsoft Graph returned an incomplete message list.")
            return page
        if tool == "SearchMessages":
            return self._request(url, params={"$search": '"' + a["message"].replace('"', '') + '"',
                                              "$select": "id,subject,from,receivedDateTime,bodyPreview,webLink", "$top": 20})
        if tool == "GetMessage":
            return self._request(url + "/" + _id(a["id"]), prefer='outlook.body-content-type="text"')
        if tool == "GetAttachments":
            rows = self._pages(url + "/" + _id(a["messageId"]) + "/attachments",
                               {"$select": "name,size,isInline,contentType"})
            return {"value": rows}
        if tool == "CreateDraftMessage":
            def recipients(field):
                return [{"emailAddress": {"address": addr}} for addr in a.get(field, [])]

            data = {"subject": a["subject"], "body": {"contentType": "HTML", "content": a["body"]},
                    "toRecipients": recipients("to"), "ccRecipients": recipients("cc")}
        else:
            action = "createReplyAll" if tool == "ReplyAllToMessage" else "createReply"
            url += "/" + _id(a["id"]) + "/" + action
            data = {"message": {"body": {"contentType": "HTML", "content": a["comment"]}}}
        return self._request(url, method="POST", data=data, write="email_drafts")

    def _calendar(self, tool, a):
        if tool == "ListCalendarView":
            rows = self._pages(ME + "/calendarView", {"startDateTime": a["startDateTime"], "endDateTime": a["endDateTime"],
                                                      "$select": a["select"], "$top": a["top"]})
            for event in rows:
                for key in ("start", "end"):
                    value = _event_time(event.get(key))
                    if value is None:
                        raise McpError("Outlook returned an unreadable event time.")
                    event[key] = {"dateTime": iso_z(value), "timeZone": "UTC"}
            return {"value": rows}
        if tool == "getSchedule":
            return self._request(ME + "/calendar/getSchedule", method="POST", data=a)
        if tool == "getEvent":
            return self._request(ME + "/events/" + _id(a["eventId"]))
        if tool == "createEvent":
            return self._request(ME + "/events", method="POST", data=a, write="schedule_calendar_blocks")
        return self._request(ME + "/events/" + _id(a["eventId"]), method="DELETE", write="schedule_calendar_blocks")
