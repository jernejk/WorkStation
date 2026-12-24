"""Fictional Outlook mailbox and Microsoft identity endpoints, entirely in process."""

import base64
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import msal

from saw.text import iso_z, parse_dt

APP_ID = "00000000-0000-4000-8000-000000000056"
PROFILE = {"id": "00000000-demo-4a1e-9000-000000000001", "mail": "alex.morgan@strantheavy.example",
           "displayName": "Alex Morgan", "givenName": "Alex", "jobTitle": "Principal Consultant"}


class Identity:
    """MSAL HTTP client. A demo authorisation code replaces just the browser interaction."""

    def __init__(self):
        self.error = None
        self.requests = []
        self.account = "demo"
        self.wait = 0  # seconds the pretend browser takes to answer
        self.nonce = ""

    def application(self, info, cache):
        authority = "https://login.microsoftonline.com/" + (info["tenant"] or "common")
        app = msal.PublicClientApplication(info["client_id"], authority=authority, token_cache=cache,
                                           http_client=self, instance_discovery=False)

        def browser(scopes, auth_code_receiver=None, **kwargs):
            if self.wait and auth_code_receiver:
                closed, close = threading.Event(), auth_code_receiver.close
                auth_code_receiver.close = lambda: (closed.set(), close())  # Cancel closes the listener
                if closed.wait(self.wait):
                    return {}
            flow = app.initiate_auth_code_flow(scopes, redirect_uri="http://localhost")
            self.client = info["client_id"]
            self.nonce = hashlib.sha256(flow["nonce"].encode("ascii")).hexdigest()  # how MSAL sends it
            return app.acquire_token_by_auth_code_flow(flow, {"state": flow["state"], "code": "demo"})

        app.acquire_token_interactive = browser
        return app

    def get(self, url, **kwargs):
        base = url.split("/v2.0/.well-known")[0]
        return httpx.Response(200, json={"authorization_endpoint": base + "/oauth2/v2.0/authorize",
                                         "token_endpoint": base + "/oauth2/v2.0/token", "issuer": base + "/v2.0"})

    def post(self, url, data, **kwargs):
        self.requests.append((url, data["grant_type"], data["scope"].split()))
        error, self.error = self.error, None
        if error:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": f"AADSTS{error}: demo"})
        def encode(value):
            return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

        answer = {"access_token": "demo-access", "refresh_token": "demo-refresh",  # gitleaks:allow
                  "client_info": encode({"uid": self.account, "utid": "strant"}), "token_type": "Bearer",
                  "scope": data["scope"], "expires_in": 3600}
        if data["grant_type"] == "authorization_code":  # says who signed in
            claims = {"iss": url.split("/oauth2/")[0] + "/v2.0", "aud": self.client, "sub": self.account,
                      "exp": int(time.time()) + 3600, "iat": int(time.time()), "nonce": self.nonce,
                      "preferred_username": PROFILE["mail"]}
            answer["id_token"] = f"{encode({'alg': 'none'})}.{encode(claims)}."
        return httpx.Response(200, json=answer)


def _person(name, address):
    return {"emailAddress": {"name": name, "address": address}}


class Mailbox:
    profile = PROFILE
    attachments = [{"name": "Friday roster.xlsx", "size": 65000, "isInline": False}]

    def __init__(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.requests = []
        self.failures = []
        self.messages = [
            {"id": "demo-first", "conversationId": "depot", "subject": "Kestrel depot roster",
             "receivedDateTime": iso_z(now - timedelta(hours=2)), "from": _person("Sam Hill", "sam@kestrel.example"),
             "uniqueBody": {"contentType": "html", "content": "<p>Could you check the <b>Friday roster</b>?</p>"},
             "hasAttachments": True},
            {"id": "demo-next", "conversationId": "depot", "subject": "RE: Kestrel depot roster",
             "receivedDateTime": iso_z(now - timedelta(hours=1)), "from": _person(PROFILE["displayName"], PROFILE["mail"]),
             "toRecipients": [_person("Sam Hill", "sam@kestrel.example")],
             "uniqueBody": {"contentType": "text", "content": "I'll check the shift times today."}},
            {"id": "demo-brief", "subject": "Meridian site visit", "receivedDateTime": iso_z(now - timedelta(minutes=5)),
             "from": _person("Mei Lee", "mei@meridian.example"),
             "uniqueBody": {"contentType": "text", "content": "Can you confirm the visitor list by Thursday?"}}]
        day = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0)
        self.events = [
            {"id": "visit", "subject": "Meridian site visit", "isAllDay": True, "type": "singleInstance",
             "start": {"dateTime": day.isoformat(), "timeZone": "UTC"},
             "end": {"dateTime": (day + timedelta(days=1)).isoformat(), "timeZone": "UTC"}},
            {"id": "shift", "subject": "Kestrel shift handover", "type": "occurrence", "iCalUId": "shift-today",
             "start": {"dateTime": day.strftime("%Y-%m-%dT11:30:00.0000000"), "timeZone": "E. Australia Standard Time"},
             "end": {"dateTime": day.strftime("%Y-%m-%dT12:00:00.0000000"), "timeZone": "E. Australia Standard Time"}}]

    def _page(self, request, rows):
        # Preserve the entire query, including an opaque continuation.
        if "$skiptoken" in request.url.params:
            return {"value": rows[1:]}
        if len(rows) <= 1:
            return {"value": rows}
        return {"value": rows[:1], "@odata.nextLink": str(request.url) + "&$skiptoken=demo%2B%2F%3D"}

    def handle(self, request):
        from saw.schedule import _event_time

        self.requests.append(request)
        if self.failures:
            return self.failures.pop(0)
        path = request.url.path.removeprefix("/v1.0/me")
        params = request.url.params
        data = json.loads(request.content or b"{}")
        if not path:
            body = PROFILE
        elif path == "/messages" and request.method == "GET":
            bounds = re.findall(r"receivedDateTime (ge|lt) (\S+?Z)", params.get("$filter", ""))
            rows = [m for m in self.messages if all((m["receivedDateTime"] >= dt) == (op == "ge") for op, dt in bounds)]
            body = self._page(request, rows)
        elif path.endswith("/attachments"):
            body = {"value": self.attachments}
        elif path.startswith("/messages") and request.method == "POST":
            return httpx.Response(201, json={"id": "draft", "isDraft": True})
        elif path.startswith("/messages/"):
            message = next(m for m in self.messages if path.endswith("/" + m["id"]))
            body = {**message, "body": message["uniqueBody"]}
        elif path == "/calendarView":
            rows = [e for e in self.events if _event_time(e["start"]) < parse_dt(params["endDateTime"])
                    and _event_time(e["end"]) > parse_dt(params["startDateTime"])]
            body = self._page(request, rows)
        elif path == "/calendar/getSchedule":
            body = {"value": [{"scheduleId": address, "availabilityView": "0" * 1344} for address in data["schedules"]]}
        elif path == "/events" and request.method == "POST":
            body = {"id": "block-" + str(data["transactionId"]), "type": "singleInstance", **data}
            if not any(e["id"] == body["id"] for e in self.events):
                self.events.append(body)
            return httpx.Response(201, json=body)
        elif path.startswith("/events/"):
            body = next((e for e in self.events if path.endswith("/" + e["id"])), None)
            if not body:
                return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
            if request.method == "DELETE":
                self.events.remove(body)
                return httpx.Response(204)
        else:
            raise AssertionError("Unexpected Graph route")
        return httpx.Response(200, json=body)

    def http(self, timeout):
        return httpx.Client(transport=httpx.MockTransport(self.handle), timeout=timeout)


def stand_ins(direct, proxy_url):
    from saw import graph, graph_auth, mcp, setup_azure as az
    from saw.config import settings

    identity, mailbox = Identity(), Mailbox()
    graph._http = mailbox.http
    graph_auth._application = identity.application
    settings.graph_client_id = APP_ID
    if not direct:
        return

    import world

    from saw import pipeline
    from saw.db import init_db

    init_db()
    identity.error = 90094  # show administrator approval once, then allow a retry
    identity.wait = 3  # long enough to see the waiting state, and to cancel it
    state = {"signin": "none", "account": None, "deploy": "none", "error": None, "deploy_error": None}
    az.public_state = lambda: state
    az.start_signin = lambda: state.update(signin="done", account={"username": PROFILE["mail"]}) or state
    az.subscriptions_status = lambda: {"status": "done", "subscriptions": [{"name": "Strant Heavy Industries", "id": APP_ID}],
                                       "checked": 1, "total": 1, "skipped": []}
    az.proxy_regions = lambda *args: {"regions": [{"name": "australiaeast", "label": "Australia East", "group": ""}]}
    az.start_deploy = lambda *args: state.update(deploy="done") or state
    az.connections = lambda *args: [{"name": k, "label": v, "connected": True} for k, v in az.LABELS.items()]
    az.callback_url = lambda *args: proxy_url

    world.FakeMcp.mailbox = mailbox
    mcp.McpClient = world.FakeMcp
    # Only the Outlook steps have demo data here. Keep real collection, assignment and thread rebuilding.
    pipeline.STEPS = [(name, fn) for name, fn in pipeline.STEPS if name in ("mail", "calendar", "shared files", "scheduled blocks")]
    for name in ("run_followup_rules", "run_followup_check", "suggest_topics", "reflect", "refresh_copilot_usage",
                 "refresh_azure_usage", "refresh_updates", "refresh_ai_model"):
        setattr(pipeline, name, lambda s: {})


def collect_requests(stop):
    from saw import pipeline
    from saw.db import SessionLocal
    from saw.models import Run

    while not stop.wait(.25):
        with SessionLocal() as s:
            run = s.query(Run).filter(Run.status == "requested").first()
        if run:
            pipeline.run_once(run.id)
