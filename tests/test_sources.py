"""Browser history, OneNote, directory profiles, the Files page and meeting prep."""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import prep
from saw.collect import browsing
from saw.collect.base import Ctx, Me
from saw.collect.browsing import collect_browsing, normalise
from saw.collect.notes import collect_notes
from saw.collect.people import collect_people
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.knowledge import Fact
from saw.mcp import McpClient, McpError
from saw.models import BrowseDay, BrowsePage, Client, Event, File, Item, Note, Project, Thread
from saw.rules import Exclusions
from saw.state import get_state, set_state

NOW = datetime.now(timezone.utc).replace(microsecond=0)
ME = Me(id="u-me", email="me@strantheavy.example", name="Pat Me", given="Pat")


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": ME.email, "name": ME.name, "given": "Pat"})
        c = Client(name="Meridian", domains=["meridian.example"], keywords=["meridian"], active=True)
        session.add(c)
        session.flush()
        session.add(Project(name="Meridian Q7 Transformation", keywords=["Q7"], domains=[], active=True, kind="engagement", client_id=c.id))
        session.commit()
        yield session


# ---------------------------------------------------------------- browser history


def test_normalise_keeps_what_identifies_a_page():
    d = normalise("https://strantheavy.sharepoint.com/:w:/r/sites/Meridian/_layouts/15/Doc.aspx?sourcedoc=%7BAB%7D&file=Plan.docx&action=default",
                  "Plan.docx - Microsoft Word Online")
    assert d["kind"] == "doc" and d["name"] == "Plan.docx" and d["key"] == "doc:strantheavy.sharepoint.com:{ab}"
    assert normalise("https://strantheavy.sharepoint.com/:p:/s/Meridian/EaBcD?e=xyz", "Q7 deck.pptx")["kind"] == "doc"
    assert normalise("https://strantheavy.sharepoint.com/sites/Meridian/Shared%20Documents/x.pdf", None)["name"] == "x.pdf"
    assert normalise("https://strantheavy.sharepoint.com/sites/Meridian/SitePages/Home.aspx?web=1", "Home")["kind"] == "site"
    assert normalise("https://www.bing.com/search?q=power+automate+expressions&form=QBLH", "x")["name"] == "power automate expressions"
    assert normalise("https://outlook.office.com/mail/inbox/id/AAMk", "Mail")["key"] == "app:outlook.office.com"
    assert normalise("https://kestrelintl.sharepoint.com/_forms/default.aspx?ReturnUrl=x", "Sign in") is None
    assert normalise("https://x.sharepoint.com/sites/a/Shared%20Documents", "Sign in to your account") is None
    assert browsing.tenant_client("kestrelintl.sharepoint.com", [Client(id=7, name="Kestrel", keywords=[])]) == 7
    assert browsing.tenant_client("strantheavy.sharepoint.com", [Client(id=7, name="Kestrel", keywords=[])]) is None
    assert normalise("https://learn.microsoft.com/en-us/graph/api/x?view=graph-rest-1.0#y", "Docs")["key"] == "web:learn.microsoft.com/en-us/graph/api/x"
    assert normalise("https://login.microsoftonline.com/common/oauth2", "Sign in") is None
    assert normalise("edge://settings", "Settings") is None


def _history(path: Path, visits: list[tuple[str, str, datetime, int]]):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT)")
    db.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, visit_duration INTEGER, transition INTEGER)")
    for i, (url, title, when, trans) in enumerate(visits):
        db.execute("INSERT INTO urls VALUES (?,?,?)", (i + 1, url, title))
        db.execute("INSERT INTO visits VALUES (?,?,?,?,?)", (i + 1, i + 1, browsing._us(when), 90_000_000, trans))
    db.commit()
    db.close()


def test_collects_work_profiles_only_and_matches(s, tmp_path, monkeypatch):
    # The two document visits straddle midnight UTC but fall on the same day in Sydney.
    monkeypatch.setattr(settings, "timezone", "Australia/Sydney")
    now = datetime(2026, 10, 23, 2, tzinfo=timezone.utc)
    doc = "https://strantheavy.sharepoint.com/sites/Meridian-Q7/_layouts/15/Doc.aspx?sourcedoc=%7B11%7D&file=Meridian%20Q7%20plan.docx"
    _history(tmp_path / "Default" / "History", [
        (doc, "Meridian Q7 plan.docx", now - timedelta(hours=3), 1),
        (doc, "Meridian Q7 plan.docx", now - timedelta(hours=1), 1),
        ("https://ads.example.com/frame", "ad", now - timedelta(hours=1), 3),  # an embedded frame, not a page
        ("https://login.microsoftonline.com/x", "Sign in", now - timedelta(hours=1), 1),
    ])
    _history(tmp_path / "Profile 1" / "History", [("https://personal.example.com/", "Personal", now, 1)])
    monkeypatch.setattr(settings, "browser_dir", str(tmp_path))
    monkeypatch.setattr(settings, "browser_profiles", ["Default", "Missing"])
    ctx = Ctx(s=s, client=None, me=ME, excl=Exclusions(), now=now)
    collect_browsing(ctx)
    s.commit()
    pages = s.query(BrowsePage).all()
    assert [(p.kind, p.name, p.visits) for p in pages] == [("doc", "Meridian Q7 plan.docx", 2)]
    assert pages[0].client_id and pages[0].project_id and pages[0].seconds == 180
    assert ctx.stats["browse_profiles_missing"] == 1
    assert s.query(BrowseDay).count() == 1
    # A second run picks up only what's new.
    s.query(BrowsePage).delete()
    set_state(s, "browse.last_run", None)
    collect_browsing(Ctx(s=s, client=None, me=ME, excl=Exclusions(), now=now))
    assert s.query(BrowsePage).count() == 0


# ---------------------------------------------------------------- OneNote and people


class FakeProxy:
    def __init__(self):
        self.calls = []

    def rest(self, server, path, queries=None):
        self.calls.append((server, path))
        if server == "onenote":
            if path == "/notebooks":
                return [{"FileName": "Clients", "Key": "Clients|$|x"}]
            if path.endswith("/sections"):
                return {"value": [
                    {"name": "Meridian", "pagesUrl": "p1", "lastModifiedTime": (NOW - timedelta(days=1)).isoformat()},
                    {"name": "Old", "pagesUrl": "p2", "lastModifiedTime": (NOW - timedelta(days=900)).isoformat()},
                ]}
            if path == "/sections/Dynamic/pages":
                assert queries["sectionId"] == "p1"
                return {"value": [{"id": "pg1", "title": "Q7 workshop notes", "contentUrl": "cu1", "createdTime": NOW.isoformat(),
                                   "lastModifiedTime": NOW.isoformat(), "links": {"oneNoteWebUrl": {"href": "https://on/1"}}}]}
            if path == "/pages/Dynamic/content":
                assert queries["pageId"] == "cu1" and queries["preAuthenticated"] == "true"
                return "<html><body><p>Agreed the pilot group with Meridian.</p></body></html>"
        if server == "users":
            if path.endswith("/manager"):
                return {"displayName": "Reid Thomas", "mail": "russell.todd@strantheavy.example", "jobTitle": "Director"}
            if "guest@" in path:
                raise McpError("users GET /codeless/v1.0/users/guest@x.com: 404 {'error': 'Request_ResourceNotFound'}")
            assert "onPremisesExtensionAttributes" not in queries["$select"]
            return {"displayName": "Someone", "jobTitle": "Manager", "department": "Advisory",
                    "onPremisesExtensionAttributes": {"extensionAttribute3": "AI Workforce", "extensionAttribute4": "Noah West"}}
        raise AssertionError((server, path))


def test_onenote_pages_are_read_and_matched(s):
    collect_notes(Ctx(s=s, client=FakeProxy(), me=ME, excl=Exclusions(), now=NOW))
    s.commit()
    n = s.query(Note).one()
    assert n.title == "Q7 workshop notes" and "pilot group" in n.text and n.web_url == "https://on/1"
    assert n.client_id and n.project_id and n.content_at
    # Unchanged pages aren't re-read.
    fake = FakeProxy()
    set_state(s, "notes.last_run", None)
    collect_notes(Ctx(s=s, client=fake, me=ME, excl=Exclusions(), now=NOW))
    assert ("onenote", "/pages/Dynamic/content") not in fake.calls


def test_people_profiles_and_manager_fact(s):
    s.add(Item(id="i1", source="mail", thread_key="t", title="x", sender_name="Penny", sender_email="penny@strantheavy.example",
               from_me=False, ts=NOW - timedelta(days=1), participants=[]))
    s.add(Item(id="i2", source="mail", thread_key="t", title="x", sender_name="G", sender_email="guest@x.com",
               from_me=False, ts=NOW - timedelta(days=1), participants=[]))
    s.commit()
    collect_people(Ctx(s=s, client=FakeProxy(), me=ME, excl=Exclusions(), now=NOW))
    s.commit()
    prof = get_state(s, "people.profiles")
    assert prof["penny@strantheavy.example"]["jobTitle"] == "Manager" and prof["penny@strantheavy.example"]["manager"] == "Reid Thomas"
    assert "team_lead" not in prof["penny@strantheavy.example"] and "team" not in prof["penny@strantheavy.example"]
    assert prof["guest@x.com"]["external"] is True
    leads = {f.meta["directory"]: f.text for f in s.query(Fact).filter(Fact.category == "role")}
    assert leads == {"manager": "Manager: Reid Thomas, Director"}
    # Running again doesn't propose them twice.
    set_state(s, "people.last_run", None)
    collect_people(Ctx(s=s, client=FakeProxy(), me=ME, excl=Exclusions(), now=NOW))
    assert s.query(Fact).filter(Fact.category == "role").count() == 1
    rows = TestClient(app).get("/api/people").json()
    assert next(r for r in rows if r["email"] == "penny@strantheavy.example")["title"] == "Manager"


def test_write_tools_are_refused():
    c = McpClient("http://proxy.invalid")
    for tool in ("CreateDocument", "SendEmail", "AddComment", "EnvironmentManagement_DeleteEnvironment"):
        with pytest.raises(McpError, match="read-only"):
            c.call("word", tool, {})


# ---------------------------------------------------------------- files page


def test_files_merge_opened_with_known_files(s):
    topic = s.query(Project).one()
    s.add(File(id="d:1", source="sharepoint", name="Meridian Q7 plan.docx", web_url="https://x/plan", origin="folder",
               project_id=topic.id, client_id=topic.client_id, modified_at=NOW - timedelta(days=2), folder_path="aaCLIENTS/Meridian - Q7"))
    s.add(BrowsePage(id="b1", key="doc:a", url="https://x/plan?web=1", name="Meridian Q7 plan.docx", domain="x", kind="doc",
                     first_seen=NOW, last_seen=NOW - timedelta(hours=1), visits=4, seconds=60))
    s.add(BrowsePage(id="b2", key="doc:b", url="https://x/other", name="Other deck.pptx", domain="x", kind="doc",
                     first_seen=NOW, last_seen=NOW - timedelta(hours=5), visits=1, seconds=10))
    s.add(Note(id="n1", notebook="Clients", section="Meridian", title="Q7 notes", text="pilot", modified_at=NOW - timedelta(days=3),
               project_id=topic.id))
    s.commit()
    c = TestClient(app)
    out = c.get("/api/files").json()
    names = [f["name"] for f in out["files"]]
    assert names == ["Meridian Q7 plan.docx", "Other deck.pptx", "Q7 notes"]
    plan = out["files"][0]
    assert plan["origins"] == ["folder", "opened"] and plan["opened_visits"] == 4 and plan["type"] == "word"
    assert out["facets"]["origin"] == {"folder": 1, "opened": 2, "note": 1}
    assert [f["name"] for f in c.get("/api/files?origin=opened").json()["files"]] == ["Meridian Q7 plan.docx", "Other deck.pptx"]
    assert [f["name"] for f in c.get(f"/api/files?project_id={topic.id}").json()["files"]] == ["Meridian Q7 plan.docx", "Q7 notes"]
    assert [f["name"] for f in c.get("/api/files?q=pilot").json()["files"]] == ["Q7 notes"]
    assert [f["name"] for f in c.get("/api/files?kind=powerpoint").json()["files"]] == ["Other deck.pptx"]


# ---------------------------------------------------------------- meeting prep


def test_meeting_prep_gathers_and_caches(s, monkeypatch):
    topic = s.query(Project).one()
    start = NOW + timedelta(hours=2)
    s.add(Event(id="ev/1==", subject="Q7 weekly", start=start, end=start + timedelta(hours=1), organizer_name="Alex",
                organizer_email="alex@meridian.example", attendees=[{"name": "Alex", "email": "alex@meridian.example", "response": "accepted"},
                                                                {"name": "Pat Me", "email": ME.email}],
                project_id=topic.id, client_id=topic.client_id, body_preview="Agenda: pilot group"))
    s.add(Event(id="ev0", subject="Q7 weekly", start=start - timedelta(days=7), end=start - timedelta(days=7, hours=-1),
                ical_uid="u0", organizer_email="Alex@meridian.example", project_id=topic.id, client_id=topic.client_id))
    s.add(Thread(key="event:u0", source="recap", title="Q7 weekly", summary="Agreed to pick a pilot group.", last_ts=start - timedelta(days=7)))
    s.add(Thread(key="t1", source="mail", title="Pilot group", summary="Alex asked for the pilot list.", status="waiting_on_me",
                 last_ts=NOW - timedelta(days=1), project_id=topic.id, asks=[{"text": "Send the pilot list"}]))
    s.add(Item(id="i1", source="mail", thread_key="t1", title="Pilot group", sender_name="Alex", sender_email="alex@meridian.example",
               from_me=False, ts=NOW - timedelta(days=1), participants=[]))
    s.add(File(id="d:1", source="sharepoint", name="Q7 plan.docx", web_url="https://x/plan", origin="folder", project_id=topic.id,
               modified_at=NOW - timedelta(days=2)))
    s.commit()
    seen = {}

    def fake_llm(system, user):
        seen["user"] = user
        return {"headline": "Agree the pilot group", "context": "Alex is waiting on the list.",
                "people": [{"name": "Alex", "role": "Meridian", "note": "Asked for the pilot list", "new": False}],
                "open_loops": [{"text": "Send the pilot list", "owner": "me", "ref": "c1"}, {"text": "bogus", "owner": "me", "ref": "zz"}],
                "talking_points": ["Confirm pilot group"], "watch_outs": [], "documents": [{"ref": "f1", "why": "The plan"}],
                "before": ["Read the plan"]}

    out = prep.prepare(s, "ev/1==", None, complete=fake_llm)
    s.commit()
    assert "Agenda: pilot group" in seen["user"] and "Agreed to pick a pilot group" in seen["user"]
    assert "Send the pilot list" in seen["user"] and "Q7 plan.docx" in seen["user"] and "alex@meridian.example" in seen["user"]
    b = out["brief"]
    assert b["headline"] == "Agree the pilot group" and b["open_loops"][1]["ref"] is None
    assert out["sources"]["f1"]["url"] == "https://x/plan" and out["sources"]["c1"]["type"] == "conversation"
    cached = TestClient(app).get("/api/events/ev%2F1%3D%3D/prep").json()
    assert cached["prep"]["brief"]["talking_points"] == ["Confirm pilot group"]
    assert TestClient(app).get("/api/events/nope/prep").status_code == 404


def test_plain_meeting_prep_is_local_sourced_and_cached(s, monkeypatch):
    def unexpected_call(*args, **kwargs):
        pytest.fail("Plain prep must use saved data only")

    monkeypatch.setattr(settings, "llm_base_url", "")
    monkeypatch.setattr("saw.analyse.complete_json", unexpected_call)
    monkeypatch.setattr("api.files.McpClient", unexpected_call)
    topic = s.query(Project).one()
    invitee = {"name": "Alex", "email": "alex@meridian.example"}
    s.add_all([
        Event(id="planning", subject="Planning", start=NOW, end=NOW + timedelta(hours=1), attendees=[invitee, {"email": ME.email}],
              body_preview="Pick dates", project_id=topic.id, client_id=topic.client_id, web_link="https://calendar.example/plan"),
        Event(id="previous", subject="Planning", start=NOW - timedelta(days=7), end=NOW - timedelta(days=7, hours=-1),
              attendees=[{"email": "Alex@meridian.example"}], client_id=topic.client_id, web_link="https://calendar.example/previous"),
        Event(id="unrelated", subject="Planning", start=NOW - timedelta(days=1), end=NOW - timedelta(hours=23),
              attendees=[invitee, {"email": ME.email}, {"email": "dana@kestrel.example"}],
              web_link="https://calendar.example/unrelated"),
        Thread(key="event:unrelated", source="recap", title="Planning", last_ts=NOW, summary="Other client."),
        Item(id="other", source="recap", thread_key="event:unrelated", ts=NOW, participants=[invitee]),
        Thread(key="event:previous", source="recap", title="Planning", last_ts=NOW, summary="Agreed on a pilot."),
        Thread(key="pilot", source="mail", title="Pilot dates", status="fyi", last_ts=NOW,
               my_commitments=[{"text": "Send dates"}]),
        Item(id="a", source="mail", thread_key="pilot", ts=NOW, sender_email=invitee["email"], participants=[]),
        Thread(key="closed", source="mail", title="Cancelled", status="done", last_ts=NOW, project_id=topic.id,
               asks=[{"text": "Already done"}]),
        File(id="plan", source="sharepoint", name="Plan.docx", origin="folder", project_id=topic.id,
             web_url="https://files.example/plan"),
    ])
    s.commit()
    api = TestClient(app)
    url = "/api/events/planning/prep"
    result = api.post(url)
    assert result.status_code == 200 and result.json()["enabled"] is False
    out = result.json()["prep"]
    brief, refs = out["brief"], out["sources"]
    assert not out["model"] and not brief["talking_points"] and not brief["headline"]
    assert brief["people"][0]["name"] == "Alex" and brief["context"] == "Pick dates"
    assert [o["text"] for o in brief["open_loops"]] == ["Send dates"]
    assert refs[brief["open_loops"][0]["ref"]]["key"] == "pilot"
    assert refs[brief["documents"][0]["ref"]]["name"] == "Plan.docx"
    assert len(brief["earlier"]) == out["counts"]["meeting"] == 1
    assert "unrelated" not in str(refs)
    assert "Other client" not in prep.gather(s, s.get(Event, "planning"), ME.email)[0]
    assert brief["earlier"][0]["summary"] == "Agreed on a pilot."
    assert refs[brief["earlier"][0]["ref"]]["url"] == "https://calendar.example/previous"
    assert api.get(url).json()["prep"] == out
    assert api.post("/api/events/missing/prep").status_code == 404


def test_common_subject_and_my_own_address_do_not_join_clients(s):
    topic = s.query(Project).one()
    current = Event(id="now", subject="Weekly sync", start=NOW, end=NOW + timedelta(hours=1),
                    organizer_email=ME.email, attendees=[{"email": "alex@meridian.example"}], client_id=topic.client_id)
    s.add_all([current, Client(id=20, name="Kestrel")])
    s.flush()
    for days in range(1, 9):
        # Seven more recent meetings are unrelated, even one with a colleague in common.
        address = "alex@meridian.example" if days in (1, 2, 8) else "dana@kestrel.example"
        s.add(Event(id=f"past{days}", subject=current.subject, start=NOW - timedelta(days=days),
                    end=NOW - timedelta(days=days, hours=-1), organizer_email=ME.email,
                    client_id=20 if days == 1 else topic.client_id if days == 8 else None, attendees=[{"email": address}],
                    web_link=f"https://calendar.example/{days}"))
        s.add(Thread(key=f"event:past{days}", source="recap", title=current.subject, last_ts=NOW,
                     summary="Our recap" if days == 8 else "Different client"))
    s.commit()
    material, refs = prep.gather(s, current, ME.email)
    assert "Different client" not in material and "Our recap" in material
    assert [v["url"] for v in refs.values() if v["type"] == "meeting"] == ["https://calendar.example/8"]


@pytest.mark.parametrize("current_series,other_series", [
    ("kestrel", "meridian"), ("kestrel", None), (None, "meridian"), (None, None),
])
def test_shared_people_and_subject_do_not_link_unassigned_meetings(s, monkeypatch, current_series, other_series):
    monkeypatch.setattr(settings, "llm_base_url", "")
    guest = {"email": "alex@strantheavy.example"}
    for days, series in enumerate((current_series, other_series)):
        start = NOW - timedelta(days=days * 7)
        s.add(Event(id=f"sync{days}", subject="Weekly sync", start=start, end=start + timedelta(hours=1),
                    organizer_email="sam@strantheavy.example", attendees=[guest], series_master_id=series))
    s.add_all([
        Thread(key="event:sync1", source="recap", title="Weekly sync", last_ts=NOW, summary="Meridian pricing"),
        Item(id="pricing", source="recap", thread_key="event:sync1", ts=NOW, participants=[guest]),
    ])
    s.commit()
    plain = prep.prepare(s, "sync0")
    assert not plain["brief"]["earlier"] and "event:sync1" not in str(plain["sources"])
    assert "Meridian pricing" not in prep.gather(s, s.get(Event, "sync0"), ME.email)[0]


def test_same_series_survives_a_subject_change_and_same_client_requires_the_same_subject(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    client = s.query(Client).one().id
    s.add(Client(id=20, name="Kestrel"))
    s.flush()
    s.add(Event(id="next", subject="Review", start=NOW, end=NOW + timedelta(hours=1),
                series_master_id="reviews", client_id=client))
    for days, (key, subject, series, assigned) in enumerate([
        ("series", "Earlier title", "reviews", None),
        ("client", "Review", None, client),
        ("unrelated", "Planning", None, client),
        ("different-client", "Review", "reviews", 20),
        ("different-series", "Review", "other", client),
    ], 1):
        start = NOW - timedelta(days=days * 60)
        s.add(Event(id=key, subject=subject, start=start, end=start + timedelta(hours=1),
                    series_master_id=series, client_id=assigned))
        s.add(Thread(key=f"event:{key}", source="recap", title=subject, last_ts=NOW, client_id=assigned, summary=key))
    s.commit()
    plain = prep.prepare(s, "next")
    assert [m["summary"] for m in plain["brief"]["earlier"]] == ["series", "client"]
    assert {ref["key"] for ref in plain["sources"].values()} == {"event:series", "event:client"}


def test_cached_plain_brief_from_before_client_matching_is_not_served(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    s.add(Event(id="sync", subject="Weekly sync", start=NOW, end=NOW + timedelta(hours=1)))
    set_state(s, prep._key("sync"), {"event_id": "sync", "model": False, "source_version": 4,
              "brief": {"earlier": [{"ref": "e1", "summary": "Unrelated meeting"}]},
              "sources": {"e1": {"type": "meeting", "key": "event:unrelated"}}})
    s.commit()
    api = TestClient(app)
    path = "/api/events/sync/prep"
    assert api.get(path).json()["prep"] is None
    assert "sync" not in api.get("/api/prep").json()
    rebuilt = api.post(path).json()["prep"]
    assert not rebuilt["brief"]["earlier"] and api.get(path).json()["prep"] == rebuilt
    assert "sync" in api.get("/api/prep").json()


@pytest.mark.parametrize("legacy", [False, True])
def test_cached_model_briefs_from_before_source_checks_are_not_served(s, monkeypatch, legacy):
    monkeypatch.setattr(settings, "proxy_url", "")
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda _: True))
    monkeypatch.setattr("saw.analyse.complete_json", lambda *_: {"headline": "Review delivery",
                       "talking_points": [{"text": "Discuss timing", "ref": "e1"}]})
    s.add(Event(id="sync", subject="Weekly sync", start=NOW, end=NOW + timedelta(hours=1)))
    saved = {"event_id": "sync", "brief": {"talking_points": [{"text": "Meridian pricing", "ref": "e1"}]},
             "sources": {"e1": {"type": "meeting", "key": "event:other"}}}
    if not legacy:
        saved["model"] = True
    set_state(s, prep._legacy_key("sync") if legacy else prep._key("sync"), saved)
    s.commit()
    api = TestClient(app)
    path = "/api/events/sync/prep"
    assert api.get(path).json()["prep"] is None
    assert "sync" not in api.get("/api/prep").json()
    rebuilt = api.post(path).json()["prep"]
    assert rebuilt["model"] and rebuilt["brief"]["talking_points"] == [{"text": "Discuss timing", "ref": None}]
    assert api.get(path).json()["prep"] == rebuilt
    assert "sync" in api.get("/api/prep").json()


def test_prep_points_only_link_to_sources_in_the_meeting():
    refs = {
        "c1": {"type": "conversation", "key": "pilot"},
        "f1": {"type": "file", "url": "https://files.example/plan"},
        "e1": {"type": "meeting", "url": "https://calendar.example/planning"},
        "e2": {"type": "meeting", "title": "No link"},
    }
    points = [
        {"text": "Ask about the pilot", "ref": "c1", "url": "https://outside.example/invented"},
        {"text": "Check dates", "ref": "e1"},
        {"text": "Review owners", "ref": "c99"},
        {"text": "Unlinked meeting", "ref": "e2"},
        {"text": "No source", "ref": ["c1"]},
        "Older suggestion",
    ]
    brief = prep._clean({"talking_points": points, "before": [
        {"text": "Read the plan", "ref": "f1"},
        {"text": "Foreign file", "ref": "https://outside.example/other"},
    ]}, refs)
    assert brief["talking_points"] == [
        {"text": "Ask about the pilot", "ref": "c1"}, {"text": "Check dates", "ref": "e1"},
        {"text": "Review owners", "ref": None}, {"text": "Unlinked meeting", "ref": None},
        {"text": "No source", "ref": None}, "Older suggestion",
    ]
    assert brief["before"] == [{"text": "Read the plan", "ref": "f1"}, {"text": "Foreign file", "ref": None}]
    assert prep._clean({"talking_points": points[:2]}, {})["talking_points"][0]["ref"] is None


def test_prep_keeps_both_briefs_when_long_ids_share_a_prefix(s):
    first, second = ("x" * 507 + suffix for suffix in ("first", "other"))
    for event_id in (first, second):
        s.add(Event(id=event_id, subject="Review", start=NOW, end=NOW + timedelta(hours=1)))
    s.commit()
    # Even a current brief stored under a short key is only readable by its exact owner.
    legacy = "prep:" + first[:507]
    set_state(s, legacy, {"event_id": first, "source_version": prep.SOURCE_VERSION, "brief": {"headline": "Saved"}})
    s.commit()
    assert prep.get_prep(s, first)["brief"]["headline"] == "Saved"
    assert prep.get_prep(s, second) is None
    prep.prepare(s, second, complete=lambda *_: {"headline": "Other"})
    s.commit()
    assert prep.get_prep(s, first)["brief"]["headline"] == "Saved"
    prep.prepare(s, first, complete=lambda *_: {"headline": "Updated"})
    s.commit()
    assert prep.get_prep(s, first)["brief"]["headline"] == "Updated"
    assert prep.get_prep(s, second)["brief"]["headline"] == "Other"
    assert get_state(s, legacy) is None
    assert set(TestClient(app).get("/api/prep").json()) == {first, second}


def test_prep_never_reuses_another_meetings_cached_sources(s):
    set_state(s, prep._key("current"), {"event_id": "different", "sources": {"c1": {"key": "other"}}})
    s.commit()
    assert prep.get_prep(s, "current") is None


def test_same_series_recap_filed_under_another_client_is_left_out(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    meridian = s.query(Client).one().id
    s.add(Client(id=20, name="Kestrel"))
    s.flush()
    s.add(Event(id="next", subject="Weekly sync", start=NOW, end=NOW + timedelta(hours=1), series_master_id="sync", client_id=20))
    s.add(Event(id="last", subject="Weekly sync", start=NOW - timedelta(days=7), end=NOW - timedelta(days=7, hours=-1),
                series_master_id="sync"))
    s.add(Thread(key="event:last", source="recap", title="Weekly sync", last_ts=NOW, client_id=meridian, summary="Meridian pricing"))
    s.commit()
    plain = prep.prepare(s, "next")
    assert not plain["brief"]["earlier"] and "event:last" not in str(plain["sources"])
    assert "Meridian pricing" not in prep.gather(s, s.get(Event, "next"), ME.email)[0]


def test_saved_brief_is_not_served_after_the_meeting_moves_to_another_client(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    meridian = s.query(Client).one().id
    s.add(Client(id=20, name="Kestrel"))
    s.flush()
    for key, days in (("next", 0), ("last", 7)):
        start = NOW - timedelta(days=days)
        s.add(Event(id=key, subject="Pricing review", start=start, end=start + timedelta(hours=1), client_id=meridian))
    s.add(Thread(key="event:last", source="recap", title="Pricing review", last_ts=NOW, client_id=meridian, summary="Meridian pricing"))
    s.commit()
    assert [m["summary"] for m in prep.prepare(s, "next")["brief"]["earlier"]] == ["Meridian pricing"]
    assert prep.get_prep(s, "next") is not None
    s.get(Event, "next").client_id = 20
    s.commit()
    assert prep.get_prep(s, "next") is None
    assert not prep.prepare(s, "next")["brief"]["earlier"]


def _series(s, *, current_client=None, current_topic=None, invite_client=None, recap_client=None, recap_topic=None):
    s.add(Event(id="next", subject="Weekly sync", start=NOW, end=NOW + timedelta(hours=1), series_master_id="sync",
                client_id=current_client, project_id=current_topic))
    s.add(Event(id="last", subject="Weekly sync", start=NOW - timedelta(days=7), end=NOW - timedelta(days=7, hours=-1),
                series_master_id="sync", client_id=invite_client))
    s.add(Thread(key="event:last", source="recap", title="Weekly sync", last_ts=NOW, client_id=recap_client,
                 project_id=recap_topic, summary="Meridian pricing"))
    s.commit()


@pytest.mark.parametrize("invite_owned", [False, True])
def test_unassigned_meeting_leaves_out_a_recap_filed_under_a_client(s, monkeypatch, invite_owned):
    monkeypatch.setattr(settings, "llm_base_url", "")
    meridian = s.query(Client).one().id
    _series(s, invite_client=meridian if invite_owned else None, recap_client=meridian)
    assert not prep.prepare(s, "next")["brief"]["earlier"]


def test_recap_filed_under_another_clients_topic_is_left_out(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    s.add(Client(id=20, name="Kestrel"))
    s.flush()
    _series(s, current_client=20, recap_topic=s.query(Project).one().id)
    assert not prep.prepare(s, "next")["brief"]["earlier"]


def test_meetings_in_different_topics_without_clients_are_not_linked(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    ours, theirs = Project(name="Depot agent", keywords=[], domains=[], active=True), Project(name="Pricing", keywords=[], domains=[], active=True)
    s.add_all([ours, theirs])
    s.flush()
    _series(s, current_topic=ours.id, recap_topic=theirs.id)
    assert not prep.prepare(s, "next")["brief"]["earlier"]


@pytest.mark.parametrize("refile", ["recap", "invite"])
def test_saved_brief_is_not_served_after_an_earlier_meeting_is_refiled(s, monkeypatch, refile):
    monkeypatch.setattr(settings, "llm_base_url", "")
    s.add(Client(id=20, name="Kestrel"))
    s.flush()
    _series(s, current_client=20)
    assert [m["summary"] for m in prep.prepare(s, "next")["brief"]["earlier"]] == ["Meridian pricing"]
    row = s.get(Thread, "event:last") if refile == "recap" else s.get(Event, "last")
    row.client_id = s.query(Client).filter(Client.id != 20).one().id
    s.commit()
    assert prep.get_prep(s, "next") is None
    assert not prep.prepare(s, "next")["brief"]["earlier"]
