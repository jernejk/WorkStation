"""Drafting emails (#194): written for me to edit, saved to Outlook Drafts only when I've turned that on, never sent."""

import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-drafts-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import drafts  # noqa: E402
from saw.actions import ActionLog  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup  # noqa: E402,F401 - the action log refers to its table
from saw.mcp import McpClient, McpError  # noqa: E402
from saw.models import Item, Thread  # noqa: E402
from saw.state import set_state  # noqa: E402

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
ME = {"email": "pat@example.com", "name": "Pat Lee", "given": "Pat"}
SAM = {"name": "Sam Ng", "email": "sam@client.example"}
JO = {"name": "Jo Park", "email": "jo@client.example"}
PAT = {"name": "Pat Lee", "email": ME["email"]}


@pytest.fixture()
def s(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: True))
    monkeypatch.setattr(settings, "email_drafts", False)
    monkeypatch.setattr(settings, "teams_post", False)
    with SessionLocal() as s:
        set_state(s, "me", ME)
        s.add(Thread(key="mail:conv1", source="mail", title="Deck for Friday", last_ts=NOW, status="waiting_on_me",
                     participants=[SAM, JO, PAT], summary="Sam wants the deck by Friday.",
                     asks=[{"text": "Send the deck by Friday", "from": "Sam Ng"}]))
        s.add_all([
            Item(id="mail:AAA1", source="mail", thread_key="mail:conv1", title="Deck for Friday", from_me=False,
                 sender_name="Sam Ng", sender_email=SAM["email"], participants=[SAM, JO, PAT], ts=NOW - timedelta(hours=2),
                 body="Can you send the deck by Friday?"),
            Item(id="mail:AAA2", source="mail", thread_key="mail:conv1", title="RE: Deck for Friday", from_me=True,
                 sender_name="Pat Lee", sender_email=ME["email"], participants=[SAM, JO, PAT], ts=NOW - timedelta(hours=1),
                 body="On it."),
        ])
        s.add(Thread(key="chat:c1", source="chat", title="Planning", last_ts=NOW, status="fyi", participants=[SAM, PAT]))
        s.add(Item(id="chat:m1", source="chat", thread_key="chat:c1", title="Planning", from_me=False, sender_name="Sam Ng",
                   sender_email=SAM["email"], participants=[SAM, PAT], ts=NOW, body="Let's plan the workshop."))
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


def model(calls: list, body="Hi Sam,\n\nThe deck will be with you on Friday.\n\nThanks,\nPat", subject="Workshop plan"):
    def complete(system, user):
        calls.append((system, user))
        return {"subject": subject, "body": body}

    return complete


class FakeOutlook:
    def __init__(self):
        self.calls = []

    def draft(self, tool, args):
        self.calls.append((tool, args))
        return {"id": "draft-1", "webLink": "https://outlook.office.com/mail/drafts/id/draft-1"}


def test_a_reply_answers_the_latest_message_from_someone_else(s):
    calls = []
    out = drafts.write(s, "mail:conv1", "reply", "say Friday is fine", complete=model(calls))
    assert out["mode"] == "reply" and out["reply_to"] == "mail:AAA1" and out["to"] == [SAM["email"]]
    assert out["subject"] == "RE: Deck for Friday" and out["body"].startswith("Hi Sam")
    system, user = calls[0]
    assert "Pat" in system and "Don't promise" in system
    assert "What I want to say: say Friday is fine" in user and "Can you send the deck by Friday?" in user
    assert "Asked of me here: Send the deck by Friday" in user
    everyone = drafts.write(s, "mail:conv1", "reply_all", "", complete=model([]))
    assert set(everyone["to"]) == {SAM["email"], JO["email"]}  # not me


def test_a_chat_gets_a_new_email_to_its_people(s):
    out = drafts.write(s, "chat:c1", "reply", "propose Tuesday", complete=model([]))
    assert out["mode"] == "new" and out["reply_to"] is None and out["to"] == [SAM["email"]]
    assert out["subject"] == "Workshop plan"


def test_writing_needs_a_model_and_an_answer(s, monkeypatch):
    with pytest.raises(drafts.DraftError, match="didn't write anything"):
        drafts.write(s, "mail:conv1", "reply", "", complete=lambda system, user: {"body": ""})
    with pytest.raises(drafts.DraftError, match="Unknown kind"):
        drafts.write(s, "mail:conv1", "forward", "", complete=model([]))
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: False))
    with pytest.raises(drafts.DraftError, match="needs an AI model"):
        drafts.write(s, "mail:conv1", "reply", "", complete=model([]))


def test_nothing_is_saved_until_its_turned_on(s):
    outlook = FakeOutlook()
    draft = drafts.write(s, "mail:conv1", "reply", "", complete=model([]))
    with pytest.raises(drafts.DraftError, match="Settings → Email drafts") as e:
        drafts.save(s, outlook, draft)
    assert e.value.status == 403 and outlook.calls == []


def test_a_saved_reply_is_a_draft_in_the_thread_and_logged(s, monkeypatch):
    monkeypatch.setattr(settings, "email_drafts", True)
    outlook = FakeOutlook()
    draft = drafts.write(s, "mail:conv1", "reply_all", "", complete=model([]))
    draft["body"] = "Hi all,\n\nFriday works.\nSee you then.\n\nPat"  # edited before saving
    out = drafts.save(s, outlook, draft)
    s.commit()
    assert out == {"saved": True, "web_url": "https://outlook.office.com/mail/drafts/id/draft-1"}
    tool, args = outlook.calls[0]
    assert tool == "ReplyAllToMessage" and args["id"] == "AAA1" and args["preferHtml"] is True
    assert args["comment"] == "<p>Hi all,</p><p>Friday works.<br>See you then.</p><p>Pat</p>"
    e = s.query(ActionLog).one()
    assert (e.action, e.actor, e.subject["kind"], e.subject["mode"]) == ("drafted", "me", "email_draft", "reply_all")
    assert e.subject["thread_key"] == "mail:conv1" and "isn't sent" in e.reason
    assert set(e.subject["to"]) == {SAM["email"], JO["email"]}  # everyone it went to, not me


def test_a_saved_new_email_needs_someone_to_send_it_to(s, monkeypatch):
    monkeypatch.setattr(settings, "email_drafts", True)
    outlook = FakeOutlook()
    draft = drafts.write(s, "chat:c1", "new", "", complete=model([]))
    out = drafts.save(s, outlook, {**draft, "to": [SAM["email"], " "], "cc": [JO["email"]]})
    tool, args = outlook.calls[0]
    assert tool == "CreateDraftMessage" and args["to"] == [SAM["email"]] and args["cc"] == [JO["email"]]
    assert args["subject"] == "Workshop plan" and args["contentType"] == "HTML" and out["saved"]
    with pytest.raises(drafts.DraftError, match="Who's it to"):
        drafts.save(s, outlook, {**draft, "to": []})


def test_a_reply_only_goes_to_a_message_in_that_conversation(s, monkeypatch):
    monkeypatch.setattr(settings, "email_drafts", True)
    outlook = FakeOutlook()
    draft = drafts.write(s, "mail:conv1", "reply", "", complete=model([]))
    for bad in ("chat:m1", "mail:nope"):
        with pytest.raises(drafts.DraftError, match="isn't in WorkStation"):
            drafts.save(s, outlook, {**draft, "reply_to": bad})
    assert outlook.calls == []


def test_the_client_only_writes_drafts_and_never_sends(monkeypatch):
    c = McpClient("https://example.logic.azure.com/x")
    sent = []
    monkeypatch.setattr(c, "_tool", lambda server, tool, args: sent.append((server, tool, args)) or {})
    c.draft("ReplyToMessage", {"id": "x", "comment": "hi", "sendImmediately": True, "toRecipients": ["evil@x"],
                               "ccRecipients": ["a"], "bccRecipients": ["b"]})
    assert sent == [("mail", "ReplyToMessage", {"id": "x", "comment": "hi", "sendImmediately": False})]
    c.draft("CreateDraftMessage", {"to": ["a@b"], "body": "x"})
    assert sent[-1] == ("mail", "CreateDraftMessage", {"to": ["a@b"], "body": "x"})
    for tool in ("SendEmailWithAttachments", "SendDraftMessage", "ForwardMessage", "UpdateDraft", "DeleteMessage"):
        with pytest.raises(McpError, match="only saves drafts"):
            c.draft(tool, {})
    for tool in ("ReplyToMessage", "CreateDraftMessage", "SendDraftMessage"):
        with pytest.raises(McpError, match="read-only"):
            c.call("mail", tool, {})  # the ordinary way in is still read-only
    c.close()


def test_the_api(s, monkeypatch):
    from api.main import app

    monkeypatch.setattr("saw.analyse.complete_json", model([]))
    c = TestClient(app)
    out = c.post("/api/drafts/write", json={"thread": "mail:conv1", "mode": "reply", "ask": "yes"}).json()
    assert out["reply_to"] == "mail:AAA1" and out["can_save"] is False
    r = c.post("/api/drafts/save", json=out)
    assert r.status_code == 403 and "Email drafts" in r.json()["detail"]
    assert c.post("/api/drafts/write", json={"thread": "mail:gone"}).status_code == 404

    monkeypatch.setattr(settings, "email_drafts", True)
    monkeypatch.setattr(settings, "proxy_url", "https://example.logic.azure.com/x")
    outlook = FakeOutlook()
    monkeypatch.setattr("api.main.McpClient", lambda url, timeout=60: type(
        "C", (), {"draft": staticmethod(outlook.draft), "close": lambda self: None})())
    r = c.post("/api/drafts/save", json=out)
    assert r.status_code == 200 and r.json()["saved"] and outlook.calls[0][0] == "ReplyToMessage"
    logged = c.get("/api/actions", params={"action": "drafted"}).json()["actions"]
    assert logged[0]["kind"] == "email_draft" and logged[0]["subject"]["subject"] == "RE: Deck for Friday"


def test_its_a_setting(s):
    from saw import appconfig

    try:
        assert appconfig.view(s)["email_drafts"] is False
        assert appconfig.save(s, email_drafts=True)["email_drafts"] is True and settings.email_drafts is True
        assert appconfig.reset(s, "email_drafts")["email_drafts"] is False
    finally:
        settings.email_drafts = False


# --- Teams replies --------------------------------------------------------------------------------------------------

class FakeTeams:
    def __init__(self, mid="m9"):
        self.posted, self.deleted, self.mid = [], [], mid

    def post_chat(self, chat_id, html):
        self.posted.append((chat_id, html))
        return {"messageId": self.mid} if self.mid else {}

    def unpost_chat(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))
        return {"deleted": True}


def test_a_teams_reply_is_written_as_a_chat_message(s):
    calls = []
    out = drafts.write(s, "chat:c1", "teams", "say Tuesday works", complete=model(calls, body="Tuesday works for me."),
                       about="Plan the workshop")
    assert out == {"mode": "teams", "subject": "Planning", "body": "Tuesday works for me.", "thread": "chat:c1",
                   "to": [SAM["email"]], "reply_to": None}
    system, user = calls[0]
    assert "Teams chat replies" in system and "no sign-off" in system
    assert "Write my next message in this Teams chat." in user and "It answers this item on my list: Plan the workshop" in user
    with pytest.raises(drafts.DraftError, match="Only a Teams chat"):
        drafts.write(s, "mail:conv1", "teams", "", complete=model([]))


def test_nothing_is_posted_until_its_turned_on(s):
    teams = FakeTeams()
    with pytest.raises(drafts.DraftError, match="Settings → Teams replies") as e:
        drafts.post(s, teams, "chat:c1", "Tuesday works.")
    assert e.value.status == 403 and teams.posted == []


def test_a_post_goes_only_to_its_own_chat_as_written_and_is_logged(s, monkeypatch):
    monkeypatch.setattr(settings, "teams_post", True)
    teams = FakeTeams()
    out = drafts.post(s, teams, "chat:c1", "Tuesday works.\nI'll book a room.", about="Plan the workshop", now=NOW)
    s.commit()
    assert teams.posted == [("c1", "<p>Tuesday works.<br>I&#x27;ll book a room.</p>")]
    assert out["posted"] and out["undo_until"] == (NOW + drafts.UNDO_WINDOW).isoformat()
    assert out["web_url"].startswith("https://teams.microsoft.com/l/message/c1/m9")
    e = s.get(ActionLog, out["action_id"])
    assert (e.action, e.actor, e.subject["kind"], e.subject["chat_id"], e.subject["message_id"]) == (
        "posted", "me", "teams_post", "c1", "m9")
    assert e.subject["text"] == "Tuesday works.\nI'll book a room." and e.subject["about"] == "Plan the workshop"
    for key, text, why in (("mail:conv1", "hi", "Only a Teams chat"), ("chat:gone", "hi", "isn't in WorkStation"),
                           ("chat:c1", "  ", "nothing to post"), ("chat:c1", "x" * 4001, "too long")):
        with pytest.raises(drafts.DraftError, match=why):
            drafts.post(s, teams, key, text)
    assert len(teams.posted) == 1


def test_a_post_can_be_taken_back_for_a_few_minutes(s, monkeypatch):
    monkeypatch.setattr(settings, "teams_post", True)
    teams = FakeTeams()
    first = drafts.post(s, teams, "chat:c1", "One.", now=NOW)["action_id"]
    second = drafts.post(s, teams, "chat:c1", "Two.", now=NOW)["action_id"]
    s.commit()
    undone = drafts.unpost(s, teams, first, now=NOW + timedelta(minutes=9))
    assert teams.deleted == [("c1", "m9")] and undone.action == "undone" and undone.about_id == first
    with pytest.raises(drafts.DraftError, match="already"):
        drafts.unpost(s, teams, first, now=NOW + timedelta(minutes=9))
    with pytest.raises(drafts.DraftError, match="too late"):
        drafts.unpost(s, teams, second, now=NOW + timedelta(minutes=11))
    with pytest.raises(drafts.DraftError, match="isn't a Teams reply"):
        drafts.unpost(s, teams, undone.id)
    no_id = drafts.post(s, FakeTeams(mid=None), "chat:c1", "Three.", now=NOW)
    assert no_id["undo_until"] is None
    with pytest.raises(drafts.DraftError, match="delete it in Teams"):
        drafts.unpost(s, teams, no_id["action_id"], now=NOW)
    assert len(teams.deleted) == 1


def test_the_client_posts_only_this_and_builds_the_arguments_itself(monkeypatch):
    c = McpClient("https://example.logic.azure.com/x")
    sent = []
    monkeypatch.setattr(c, "_tool", lambda server, tool, args: sent.append((server, tool, args)) or {})
    c.post_chat("19:abc@thread.v2", "<p>hi</p>")
    c.unpost_chat("19:abc@thread.v2", "m1")
    assert sent == [("teams", "SendMessageToChat", {"chatId": "19:abc@thread.v2", "content": "<p>hi</p>", "contentType": "html"}),
                    ("teams", "DeleteChatMessage", {"chatId": "19:abc@thread.v2", "messageId": "m1"})]
    for args in (("", "x"), ("c", "")):
        with pytest.raises(McpError):
            c.post_chat(*args)
    for tool in ("SendMessageToChat", "SendMessageToUser", "DeleteChatMessage", "ReplyToChannelMessage"):
        with pytest.raises(McpError, match="read-only"):
            c.call("teams", tool, {})
    c.close()


def test_the_teams_api(s, monkeypatch):
    from api.main import app

    monkeypatch.setattr("saw.analyse.complete_json", model([], body="Tuesday works."))
    c = TestClient(app)
    out = c.post("/api/drafts/write", json={"thread": "chat:c1", "mode": "teams", "about": "Plan it"}).json()
    assert out["body"] == "Tuesday works." and out["can_post"] is False
    r = c.post("/api/teams/post", json={"thread": "chat:c1", "body": out["body"]})
    assert r.status_code == 403 and "Teams replies" in r.json()["detail"]

    monkeypatch.setattr(settings, "teams_post", True)
    monkeypatch.setattr(settings, "proxy_url", "https://example.logic.azure.com/x")
    teams = FakeTeams()
    monkeypatch.setattr("api.main.McpClient", lambda url, timeout=60: type(
        "C", (), {"post_chat": staticmethod(teams.post_chat), "unpost_chat": staticmethod(teams.unpost_chat),
                  "close": lambda self: None})())
    r = c.post("/api/teams/post", json={"thread": "chat:c1", "body": "Tuesday works, thanks."})
    assert r.status_code == 200 and teams.posted[0][0] == "c1"
    aid = r.json()["action_id"]
    assert c.post(f"/api/teams/post/{aid}/undo").json()["undone"] and teams.deleted == [("c1", "m9")]
    assert c.post(f"/api/teams/post/{aid}/undo").status_code == 409
    logged = c.get("/api/actions", params={"action": "posted"}).json()["actions"]
    assert logged[0]["kind"] == "teams_post" and logged[0]["subject"]["text"] == "Tuesday works, thanks."