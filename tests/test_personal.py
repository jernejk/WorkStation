"""Personal contacts: never collected (mail or Teams), and purged once marked."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw.collect.base import Ctx, Me
from saw.collect.teams import collect_teams
from saw.db import Base, SessionLocal, engine
from saw.models import Item, Thread
from saw.purge import excluded_threads
from saw.rules import Exclusions, load_exclusions_for
from saw.state import set_state

NOW = datetime.now(timezone.utc).replace(microsecond=0)
ME = Me(id="u-me", email="me@strantheavy.example", name="Pat Me", given="Pat")
Z = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": ME.email, "name": ME.name})
        session.commit()
        yield session


class FakeTeams:
    """Two 1:1 chats: one with a colleague, one with a family member on their work account."""

    def __init__(self):
        self.message_calls = []

    def call(self, server, tool, args=None):
        if tool == "ListChats":
            return {"chats": [{"id": c, "lastMessagePreview": {"createdDateTime": Z(NOW)}} for c in ("work", "home")]}
        if tool == "ListChatMembers":
            other = {"work": ("u-col", "Colleague", "col@strantheavy.example"), "home": ("u-fam", "Family", "fam@elsewhere.com.au")}[args["chatId"]]
            return {"members": [{"userId": "u-me", "displayName": ME.name, "email": ME.email},
                                {"userId": other[0], "displayName": other[1], "email": other[2]}]}
        if tool == "ListChatMessages":
            self.message_calls.append(args["chatId"])
            uid = "u-col" if args["chatId"] == "work" else "u-fam"
            return {"messages": [{"id": "m1", "createdDateTime": Z(NOW - timedelta(minutes=5)),
                                  "from": {"id": uid, "displayName": "Them"}, "body": {"content": "Hello"}}]}
        raise AssertionError(tool)


def test_personal_address_is_personal():
    ex = Exclusions(personal_addresses={"fam@elsewhere.com.au"})
    assert ex.drop_reason("", "", [{"email": "fam@elsewhere.com.au"}], "", ME.email) == "personal"
    # A group chat that also has a colleague in it is still work.
    assert ex.drop_reason("", "", [{"email": "fam@elsewhere.com.au"}, {"email": "col@strantheavy.example"}], "", ME.email) is None


def test_teams_skips_personal_chats_without_reading_them(s):
    fake = FakeTeams()
    collect_teams(Ctx(s=s, client=fake, me=ME, excl=Exclusions(personal_addresses={"fam@elsewhere.com.au"}), now=NOW))
    s.commit()
    assert fake.message_calls == ["work"]
    assert {i.thread_key for i in s.query(Item)} == {"chat:work"}


def test_teams_honours_excluded_domains(s):
    fake = FakeTeams()
    collect_teams(Ctx(s=s, client=fake, me=ME, excl=Exclusions(drop_sender_domains={"elsewhere.com.au"}), now=NOW))
    assert fake.message_calls == ["work"]


def _thread(s, key, other):
    s.add(Item(id=f"{key}-1", source="chat", thread_key=key, title=key, sender_name="x", sender_email=other,
               from_me=False, ts=NOW, participants=[{"email": ME.email}, {"email": other}]))
    s.add(Thread(key=key, source="chat", title=key, last_ts=NOW))
    s.commit()


def test_marking_a_conversation_personal_purges_it_and_others_with_them(s):
    _thread(s, "chat:home", "fam@elsewhere.com.au")
    _thread(s, "mail:home2", "fam@elsewhere.com.au")
    _thread(s, "chat:work", "col@strantheavy.example")
    c = TestClient(app)
    out = c.post("/api/personal", json={"thread_key": "chat:home"}).json()
    assert out["added"] == ["fam@elsewhere.com.au"] and out["removed"] == 2
    s.expire_all()
    assert {t.key for t in s.query(Thread)} == {"chat:work"}
    assert c.get("/api/personal").json() == {"addresses": ["fam@elsewhere.com.au"]}
    assert "fam@elsewhere.com.au" in load_exclusions_for(s).personal_addresses
    assert c.delete("/api/personal/fam@elsewhere.com.au").json() == {"addresses": []}


def test_dry_run_lists_reasons(s):
    _thread(s, "chat:home", "fam@elsewhere.com.au")
    assert excluded_threads(s, Exclusions(personal_addresses={"fam@elsewhere.com.au"})) == {"chat:home": "personal"}


def test_bad_requests(s):
    c = TestClient(app)
    assert c.post("/api/personal", json={}).status_code == 400
    assert c.post("/api/personal", json={"thread_key": "nope"}).status_code == 404
