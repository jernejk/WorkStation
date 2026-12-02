import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-search-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import BrowsePage, Event, File, Item, Note, Project, Thread  # noqa: E402
from saw.search import HL_START, HL_STOP, parse  # noqa: E402

NOW = datetime.now(timezone.utc)


@pytest.mark.parametrize("q,expected", [
    ("cowork", "cowork:*"),
    ("cowork ", "cowork"),
    ("copilot licen", "copilot & licen:*"),
    ('"change request" saltbush', "(change <-> request) & saltbush:*"),
    ('saltbush "change request"', "saltbush & (change <-> request)"),
    ("meridian OR fernwood -agent", "(meridian | fernwood) & !agent"),
    ("co-work", "(co <-> work)"),
    ("-agent", ""),
    ("OR", ""),
    ("a'; DROP TABLE item; --", "a & drop & table & item"),
    ("", ""),
])
def test_parse(q, expected):
    assert parse(q).tsquery == expected


def test_parse_collects_plain_terms():
    p = parse('Sharepoint "data migration" -teams')
    assert p.include == ["sharepoint", "data migration"] and p.exclude == ["teams"]


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add(Project(id=1, name="Kestrel", domains=[], keywords=[]))
        s.flush()  # no relationship() links the models, so Postgres could otherwise get a file before its project
        s.add_all([
            Thread(key="mail:a", source="mail", title="Cowork pilot", last_ts=NOW - timedelta(days=1), project_id=1,
                   summary="Ravi wants the Cowork rollout plan by Friday.", status="waiting_on_me"),
            Thread(key="chat:b", source="chat", title="Ravi Menon", last_ts=NOW - timedelta(days=40),
                   summary="Lunch plans.", status="fyi"),
            Thread(key="mail:c", source="mail", title="Newsletter", last_ts=NOW, automated=True, status="fyi"),
            Thread(key="mail:d", source="mail", title="Budget", last_ts=NOW - timedelta(days=2),
                   summary="Agreed the Cowork budget with finance.", status="done"),
        ])
        s.add_all([
            Item(id="1", source="mail", thread_key="mail:a", title="Cowork pilot", sender_name="Ravi Menon",
                 sender_email="ravi@kestrel.example", ts=NOW - timedelta(days=1), body="Can we start the cowork pilot?",
                 participants=[], project_id=1),
            Item(id="2", source="mail", thread_key="mail:a", title="RE: Cowork pilot", sender_name="Me", from_me=True,
                 sender_email="me@strantheavy.example", ts=NOW - timedelta(hours=20), body="Yes, cowork starts Monday.",
                 participants=[], project_id=1),
            Item(id="3", source="chat", thread_key="chat:b", title="Ravi Menon", sender_name="Ravi Menon",
                 sender_email="ravi@kestrel.example", ts=NOW - timedelta(days=40), body="Cowork chat from ages ago",
                 participants=[]),
            Item(id="4", source="mail", thread_key="mail:c", title="Cowork newsletter", sender_name="News",
                 sender_email="news@x.com", ts=NOW, body=None, automated=True, participants=[]),
            Item(id="5", source="mail", thread_key="mail:d", title="Budget", sender_name="Fin Ance",
                 sender_email="fin@strantheavy.example", ts=NOW - timedelta(days=2), body="Numbers attached.", participants=[]),
        ])
        s.add(Event(id="e1", subject="Cowork stand-up", start=NOW - timedelta(days=1), end=NOW, attendees=[]))
        s.add(Event(id="e2", subject="Cowork dentist", start=NOW, end=NOW, attendees=[], personal=True))
        s.add(File(id="f1", source="sharepoint", name="Cowork_Plan.pptx", modified_at=NOW - timedelta(days=3), is_folder=False))
        s.add(File(id="f2", source="sharepoint", name="Deliverables.docx", modified_at=NOW - timedelta(days=5),
                   location="ClientWork/Kestrel/Cowork/Deliverables", is_folder=False, project_id=1))
        # Opened in my browser: one is the stored deck, one isn't stored anywhere else.
        for bid, name, hours in (("b1", "Cowork_Plan", 2), ("b2", "Cowork training flow.pptx", 1)):
            s.add(BrowsePage(id=bid, key=bid, url=f"https://strantheavy.sharepoint.com/{bid}", name=name, title=name, domain="strantheavy.sharepoint.com",
                             kind="doc", first_seen=NOW - timedelta(days=9), last_seen=NOW - timedelta(hours=hours), visits=3))
        s.add(BrowsePage(id="b3", key="b3", url="https://x/cowork", name="cowork", title="Cowork - Search", domain="bing.com",
                         kind="search", first_seen=NOW, last_seen=NOW, visits=1))
        s.add(Note(id="n1", notebook="Work", section="Kestrel", title="Pilot notes", text="Cowork pilot risks: licences and training.",
                   web_url="https://onenote/n1", modified_at=NOW - timedelta(days=4), project_id=1))
        s.add(Note(id="n2", notebook="Work", section="Misc", title="Old ideas", text="Nothing relevant", modified_at=NOW))
        s.commit()
    from api.main import app

    yield TestClient(app)
    Base.metadata.drop_all(engine)


def test_search_groups_by_conversation_and_finds_summaries(client):
    r = client.get("/api/search", params={"q": "cowork"}).json()
    keys = [c["key"] for c in r["conversations"]]
    assert set(keys) == {"mail:a", "chat:b", "mail:d"}  # automated newsletter excluded
    a = next(c for c in r["conversations"] if c["key"] == "mail:a")
    assert a["hits"] == 2 and a["thread"]["project"] == "Kestrel" and a["match"] == "message"
    assert f"{HL_START}" in a["snippet"] and HL_STOP in a["snippet"]
    d = next(c for c in r["conversations"] if c["key"] == "mail:d")
    assert d["match"] == "summary" and "budget" in d["snippet"].lower()
    assert [m["event"]["id"] for m in r["meetings"]] == ["e1"]  # personal hidden
    files = {f["id"]: f for f in r["files"]}
    assert [f["id"] for f in r["files"]] == ["web:b2", "f1", "f2"]  # most recent activity first; searches aren't documents
    assert files["f1"]["opened_visits"] == 3 and files["f1"]["opened_at"]  # opened and stored: shown once
    assert files["web:b2"]["source"] == "browser" and files["f2"]["project"] == "Kestrel"  # f2 by where it lives
    assert [n["id"] for n in r["notes"]] == ["n1"] and r["notes"][0]["where"] == "Work › Kestrel"
    assert HL_START in r["notes"][0]["snippet"] and r["notes"][0]["project"] == "Kestrel"
    assert r["total_conversations"] == 3 and isinstance(r["took_ms"], int)


def test_search_filters(client):
    get = lambda **p: [c["key"] for c in client.get("/api/search", params=p).json()["conversations"]]  # noqa: E731
    assert set(get(q="cowork", days=30)) == {"mail:a", "mail:d"}
    assert get(q="cowork", source="chat") == ["chat:b"]
    assert get(q="cowork", project_id=1) == ["mail:a"]
    assert set(get(q="cowork", project_id=0)) == {"chat:b", "mail:d"}
    assert get(q="cowork -pilot", days=30) == ["mail:d"]
    assert set(get(q="cowork", include_automated="true")) == {"mail:a", "chat:b", "mail:c", "mail:d"}
    assert set(get(person="ravi@kestrel.example")) == {"mail:a", "chat:b"}
    assert get(q="cowork", sort="recent")[0] == "mail:a"
    assert client.get("/api/search", params={"q": "cowork", "source": "mail"}).json()["meetings"] == []
    notes = client.get("/api/search", params={"q": "cowork", "source": "note"}).json()
    assert [n["id"] for n in notes["notes"]] == ["n1"] and notes["files"] == [] and notes["conversations"] == []
    scoped = client.get("/api/search", params={"q": "cowork", "project_id": 1}).json()
    assert [f["id"] for f in scoped["files"]] == ["f2"] and [n["id"] for n in scoped["notes"]] == ["n1"]
    assert client.get("/api/search", params={"q": "cowork", "days": 3}).json()["notes"] == []


def test_search_people_and_empty(client):
    r = client.get("/api/search", params={"q": "ravi"}).json()
    assert r["people"][0]["email"] == "ravi@kestrel.example" and r["people"][0]["count"] == 2
    empty = client.get("/api/search", params={"q": "  "}).json()
    assert empty["conversations"] == [] and empty["total_conversations"] == 0
