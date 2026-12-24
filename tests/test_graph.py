"""Real MSAL cache, Outlook collectors and API. Only Microsoft and unrelated pipeline work are local stand-ins."""

import json
import os
import threading
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-graph-test.db")

from api.main import app
from saw import appconfig, graph, graph_auth as auth, history, mcp, pipeline, secret, setup_azure
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import Event, File, Item, Run, Thread
from saw.state import get_state, set_state
from scripts.demo.outlook import APP_ID, Identity, Mailbox
from scripts.demo.world import FakeMcp

PROXY = "https://demo.logic.azure.com/workflows/demo"
PATH = "/api/setup/outlook/"
READ = {"User.Read", "Mail.Read", "Calendars.Read", "offline_access", "openid", "profile"}


@pytest.fixture
def demo(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    identity, mailbox = Identity(), Mailbox()
    for field in appconfig.FIELDS:
        monkeypatch.setattr(settings, field, appconfig.ENV[field])
    settings._graph_id = ""
    monkeypatch.setattr(settings, "graph_client_id", APP_ID)
    monkeypatch.setattr(auth, "_application", identity.application)
    monkeypatch.setattr(graph, "_http", mailbox.http)
    monkeypatch.setattr(FakeMcp, "mailbox", mailbox)
    monkeypatch.setattr(mcp, "McpClient", FakeMcp)
    monkeypatch.setattr(setup_azure, "public_state", lambda: {})
    monkeypatch.setattr(pipeline, "scan_crimes", lambda s: {"crimes_found": 0})
    monkeypatch.setattr(pipeline, "analyse_threads", lambda *_: {})
    for name in ("run_followup_rules", "run_followup_check", "suggest_topics", "reflect", "refresh_copilot_usage",
                 "refresh_azure_usage", "refresh_updates", "refresh_ai_model"):
        monkeypatch.setattr(pipeline, name, lambda s: {})
    yield TestClient(app), identity, mailbox
    settings._graph_id = ""


def sign(c, **body):
    response = c.post(PATH + "signin", json=body)
    assert response.status_code == 200 and "demo-access" not in response.text
    return response.json()


def collect():
    with SessionLocal() as s:
        run = Run(trigger="manual", status="requested")
        s.add(run)
        s.commit()
        pipeline.run_once(run.id)
        s.refresh(run)
        return run


def snapshot():
    with SessionLocal() as s:
        return [
            s.query(Item.id, Item.thread_key, Item.ts, Item.title, Item.body, Item.from_me, Item.participants,
                    Item.meta).order_by(Item.id).all(),
            s.query(Thread.key, Thread.title, Thread.first_ts, Thread.last_ts, Thread.item_count,
                    Thread.participants).order_by(Thread.key).all(),
            s.query(Event.id, Event.ical_uid, Event.subject, Event.start, Event.end, Event.all_day,
                    Event.attendees).order_by(Event.id).all(),
            s.query(File.id, File.name, File.size).all(),
        ]


def test_upgrade_and_switch_both_ways_preserve_items_and_settings(demo, monkeypatch):
    c, identity, mailbox = demo
    with SessionLocal() as s:
        # An installation from before connection choice existed.
        set_state(s, appconfig.KEY, {"proxy_url": secret.protect(PROXY), "email_drafts": True})
        s.commit()
        appconfig.load(s)
    old = c.get("/api/setup").json()
    assert not old["needed"] and not old["app"]["outlook"]["connected"]
    assert isinstance(mcp.m365_client(), FakeMcp)
    steps = pipeline.STEPS
    monkeypatch.setattr(pipeline, "STEPS", [(n, f) for n, f in steps if n in ("mail", "calendar", "shared files")])
    assert collect().status == "ok"
    expected = snapshot()
    assert list(map(len, expected)) == [3, 2, 2, 1]
    assert sign(c) == {"connected": True}
    assert settings.direct_outlook and not settings.email_drafts and settings.proxy_url == PROXY
    monkeypatch.setattr(pipeline, "STEPS", steps)
    # Re-read the entire window to catch mismatched ids as well as ordinary incremental collection.
    with SessionLocal() as s:
        set_state(s, "mail.watermark", None)
        s.commit()
    run = collect()
    assert run.status == "ok" and run.stats["mail_pages"] == 2 and run.stats["events_stored"] == 2
    assert not {"teams_seconds", "tasks_seconds", "files_seconds", "recaps_seconds"} & run.stats.keys()
    assert snapshot() == expected
    assert all("ImmutableId" not in r.headers["Prefer"] for r in mailbox.requests)
    assert any(b"demo%2B%2F%3D" in r.url.query for r in mailbox.requests)
    assert c.post(PATH + "proxy").json()["outlook"]["connected"]
    assert not settings.direct_outlook and settings.email_drafts
    monkeypatch.setattr(pipeline, "STEPS", [(n, f) for n, f in steps if n in ("mail", "calendar", "shared files")])
    assert collect().status == "ok" and snapshot() == expected
    assert c.post(PATH + "direct").json()["outlook"]["active"]
    with SessionLocal() as s:
        appconfig.load(s)
    assert settings.direct_outlook and not settings.email_drafts
    assert collect().status == "ok" and snapshot() == expected and len(identity.requests) == 1
    client = mcp.m365_client()
    assert not c.post(PATH + "disconnect").json()["outlook"]["connected"]
    assert snapshot() == expected and settings.proxy_url == PROXY
    with SessionLocal() as s:
        assert not get_state(s, auth.CACHE)
    with pytest.raises(mcp.McpError):
        client.call("me", "GetMyDetails")
    client.close()


def test_direct_only_and_history(demo):
    c, identity, mailbox = demo
    assert c.get("/api/setup").json()["needed"]
    assert sign(c)["connected"] and set(identity.requests[0][2]) == READ
    assert not c.get("/api/setup").json()["needed"]
    assert c.get("/api/settings/app").json()["outlook"]["account"] == "alex.morgan@strantheavy.example"
    assert c.post(PATH + "proxy").status_code == 400
    run = collect()
    assert run.status == "ok"
    items, threads, events, files = snapshot()
    assert list(map(len, (items, threads, events, files))) == [3, 2, 2, 1]
    assert any("Friday roster" in i.body and "<b>" not in i.body for i in items)
    assert any(i.from_me and i.thread_key == "mail:depot" for i in items)
    assert any(t.item_count == 2 for t in threads)
    assert any(e.all_day for e in events) and any(e.ical_uid and e.start.hour == 1 for e in events)
    with SessionLocal() as s:
        history.request(s, 21)
        s.commit()
    assert history.run_slice()["status"] == "done"
    assert c.get("/api/status").json()["direct_outlook"]
    assert not c.post(PATH + "disconnect").json()["outlook"]["active"]
    assert c.get("/api/setup").json()["needed"]


@pytest.mark.parametrize("code", [90093, 90094, 90095, 65001, 53003, 65004])
def test_approval_or_blocked_then_logic_app(demo, monkeypatch, code):
    c, identity, _ = demo
    identity.error = code
    out = sign(c, tenant="strantheavy.example")
    if code == 53003:
        assert "error" in out and "approval" not in out
    else:
        assert ("error" in out) == (code == 65004)  # declining isn't always a need for approval
        link = urlsplit(out["approval"])
        params = parse_qs(link.query)
        assert link.path == "/strantheavy.example/v2.0/adminconsent"
        assert params["client_id"] == [APP_ID] and params["redirect_uri"] == ["http://localhost"]
        assert {s.split("/")[-1] for s in params["scope"][0].split()} == set(auth.READ)
    assert c.get("/api/setup").json()["needed"]
    monkeypatch.setattr(setup_azure, "callback_url", lambda *args: PROXY)
    with SessionLocal() as s:
        set_state(s, "setup.target", {"subscription": "demo", "resource_group": "example"})
        s.commit()
    assert c.post("/api/setup/finish").json()["proxy_set"]
    identity.error = 90094
    assert "/organizations/" in sign(c)["approval"]
    assert not c.get("/api/setup").json()["needed"] and settings.proxy_url == PROXY and not settings.direct_outlook


def test_permission_boundaries_and_draft_and_block_payloads(demo):
    c, identity, mailbox = demo
    assert sign(c)["connected"]
    client = mcp.m365_client()
    for tool in ("CreateDraftMessage", "ReplyToMessage", "ReplyAllToMessage", "SendMail"):
        with pytest.raises(mcp.McpError):
            client.call("mail", tool, {})
    with pytest.raises(mcp.McpError):
        client.draft("ReplyToMessage", {"id": "demo", "comment": "Example"})
    assert not mailbox.requests
    assert c.put("/api/settings/app", json={"email_drafts": True}).status_code == 400
    identity.error = 90094
    assert "approval" in sign(c, enable="email_drafts")
    assert not settings.email_drafts and client.call("me", "GetMyDetails")["id"]
    identity.account = "someone-else"
    assert "error" in sign(c, enable="email_drafts")
    identity.account = "demo"
    assert sign(c, enable="email_drafts")["connected"]
    client.close()
    assert set(identity.requests[-1][2]) == READ | {"Mail.ReadWrite"}
    client = mcp.m365_client()
    client.draft("CreateDraftMessage", {"subject": "Roster", "body": "Demo", "to": ["sam@kestrel.example"]})
    assert json.loads(mailbox.requests[-1].content)["toRecipients"][0]["emailAddress"]["address"] == "sam@kestrel.example"
    for tool, route in [("ReplyToMessage", "createReply"), ("ReplyAllToMessage", "createReplyAll")]:
        client.draft(tool, {"comment": "Thanks", "id": "demo", "sendImmediately": True, "bccRecipients": ["ignored"]})
        req = mailbox.requests[-1]
        assert req.url.path.endswith("/messages/demo/" + route)
        assert json.loads(req.content) == {"message": {"body": {"contentType": "HTML", "content": "Thanks"}}}
    start, end = "2026-12-15T05:00:00Z", "2026-12-15T06:00:00Z"
    with pytest.raises(mcp.McpError):
        client.block_event("Focus", start, end)
    assert c.put("/api/settings/app", json={"email_drafts": False}).status_code == 200
    client.close()
    assert sign(c, enable="schedule_calendar_blocks")["connected"]
    assert set(identity.requests[-1][2]) == READ | {"Calendars.ReadWrite"}
    client = mcp.m365_client()
    assert client.free_busy(["sam@kestrel.example"], start, end)["value"]
    event = client.block_event("Focus", start, end, transaction_id="demo")
    assert event["attendees"] == [] and not event["isOnlineMeeting"] and event["transactionId"] == "demo"
    assert client.get_event(event["id"]) == event
    client.unblock_event(event["id"])
    with pytest.raises(mcp.McpToolError, match="ErrorItemNotFound"):
        client.get_event(event["id"])
    client.close()


@pytest.mark.parametrize("bad", ["http://graph.microsoft.com/v1.0/me", "https://graph.microsoft.com.evil.example/",
                                  "https://graph.microsoft.com@evil.example/", "https://graph.microsoft.com:8080/",
                                  "//other.example/page"])
def test_never_forward_credentials(demo, bad):
    c, _, mailbox = demo
    sign(c)
    client = mcp.m365_client()
    with pytest.raises(mcp.McpError):
        client.call("mail", "SearchMessagesQueryParameters", {"nextLink": bad})
    assert not mailbox.requests
    mailbox.failures.append(httpx.Response(302, headers={"Location": bad}))
    with pytest.raises(mcp.McpError):
        client.call("me", "GetMyDetails")
    assert len(mailbox.requests) == 1
    client.close()


def test_throttling_refresh_and_revocation(demo, monkeypatch):
    c, identity, mailbox = demo
    sign(c)
    waits = []
    monkeypatch.setattr(graph.time, "sleep", waits.append)
    mailbox.failures.extend([httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(503, headers={"Retry-After": "4"}),
                             httpx.Response(401)])
    client = mcp.m365_client()
    assert client.call("me", "GetMyDetails")["id"] and waits == [3, 4]
    assert identity.requests[-1][1] == "refresh_token"
    assert all(r.headers.get("Authorization") and r.url.host == "graph.microsoft.com" for r in mailbox.requests)
    client.close()
    identity.error = 700082
    mailbox.failures.append(httpx.Response(401, text="private content"))
    run = collect()
    assert auth.EXPIRED in run.error and "private" not in run.error
    health = c.get("/api/status").json()["collection"]
    assert health["kind"] == "signin" and health["direct"] and not health["portal"]
    assert sign(c)["connected"] and c.get("/api/status").json()["collection"] is None
    assert collect().status == "ok"


def test_published_registration_and_bad_input_do_not_expose_credentials(demo, monkeypatch):
    c, identity, _ = demo
    assert "error" in sign(c, client_id="not an id")
    assert "error" in sign(c, tenant="example/redirect")
    assert not identity.requests
    monkeypatch.setattr(auth, "PUBLISHED_CLIENT_ID", APP_ID)
    monkeypatch.setattr(settings, "graph_client_id", "")
    assert c.get("/api/setup").json()["app"]["outlook"]["published"]
    assert sign(c, client_id="ignored")["connected"]
    with SessionLocal() as s:
        saved = get_state(s, auth.CACHE)
        assert saved.startswith(secret.DPAPI if secret.encrypted() else secret.PLAIN)
        assert get_state(s, auth.CONNECTION)["client_id"] == APP_ID
    for route in ("/api/setup", "/api/settings/app", "/api/status"):
        assert "demo-refresh" not in c.get(route).text


def test_repeated_401_with_cached_profile_and_failed_page(demo):
    c, _, mailbox = demo
    assert sign(c)["connected"] and collect().status == "ok"
    mailbox.failures.extend([httpx.Response(401), httpx.Response(401)])
    run = collect()
    assert run.status == "partial" and c.get("/api/status").json()["collection"]["direct"]
    assert sign(c)["connected"]
    client = mcp.m365_client()
    assert client.call("mail", "GetMessage", {"id": "demo-first"})["body"]["contentType"] == "html"
    mailbox.failures.extend([httpx.Response(200, json={"value": [], "@odata.nextLink": "https://evil.example/"}),
                             httpx.Response(503, headers={"Retry-After": "1"})])
    with pytest.raises(mcp.McpError):
        client.call("calendar", "ListCalendarView", {"startDateTime": "2026-12-24T00:00:00Z",
                    "endDateTime": "2026-12-25T00:00:00Z", "select": "id", "top": 10})
    assert len(mailbox.failures) == 1
    client.close()


def test_a_closed_tab_can_be_cancelled_and_tried_again(demo, monkeypatch):
    """Microsoft's own library waits here, with nothing opened."""
    from msal.oauth2cli import authcode

    c, identity, _ = demo
    opened = []
    monkeypatch.setattr(authcode, "_browse", lambda uri, **_: bool(opened.append(uri)) or True)
    standin = identity.application

    def application(info, cache):
        app = standin(info, cache)
        del app.acquire_token_interactive  # the real one
        return app

    monkeypatch.setattr(auth, "_application", application)
    out = {}
    waiting = threading.Thread(target=lambda: out.update(sign(c)), daemon=True)
    waiting.start()
    for _ in range(100):
        if opened:
            break
        time.sleep(0.05)
    again = sign(c) if opened else {}
    assert again["busy"] and "already open" in again["error"]
    assert c.post(PATH + "cancel").json() == {"ok": True}
    waiting.join(5)
    assert out["error"] == auth.UNFINISHED and out["approval"] and not settings.direct_outlook
    monkeypatch.setattr(auth, "_application", standin)
    assert sign(c)["connected"]


def test_the_tray_says_which_sign_in_stopped():
    from saw.connection_health import notification

    assert "Outlook" in notification({"kind": "signin", "direct": True})[0]
    assert "connections" in notification({"kind": "signin"})[1]


def test_a_personal_account_can_come_back():
    assert auth._same_person("0a1b2c3d4e5f6071", "00000000-0000-0000-0A1B-2C3D4E5F6071")
    assert auth._same_person("a1b2c3d4e5f6071", "00000000-0000-0000-0a1b-2c3d4e5f6071")
    assert not auth._same_person("0a1b2c3d4e5f6071", "5f3a0000-0000-4000-8a1b-2c3d4e5f6071")
    assert not auth._same_person("5f3a0000-0000-4000-8a1b-2c3d4e5f6071", "5f3a0000-0000-4000-8a1b-2c3d4e5f6072")
