"""Removing one topic relationship preserves sources, clients and other memberships."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from api import main
from api.main import app
from saw import ask
from saw.assign import assign_items, rebuild_threads, reassign_all
from saw.collect.base import Ctx, Me
from saw.collect.files import collect_files
from saw.db import Base, SessionLocal, engine
from saw.filetags import rejected, tag_files
from saw.models import Client, File, FileShare, Item, Project, Thread, TopicExclusion
from saw.rules import Exclusions
from saw.search import search

NOW = datetime.now(timezone.utc)
KEY = "chat:fictional/alpha"
FID = "drive:fictional/file"


@pytest.fixture()
def c():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add(Client(id=1, name="Contoso", domains=["contoso.example"], keywords=["contoso"]))
        s.add_all([
            Project(id=10, name="Alpha rollout", client_id=1, keywords=["alpha"]),
            Project(id=11, name="Beta rollout", client_id=1, keywords=["beta"]),
            Project(id=30, name="Insights", kind="theme", keywords=["insights"]),
            Project(id=31, name="Planning", kind="theme", keywords=["planning"]),
        ])
        s.flush()
        it = Item(id="mail:fictional", source="chat", thread_key=KEY, title="Alpha beta insights planning",
                  body="Fictional rollout discussion", ts=NOW, sender_email="sam@contoso.example",
                  participants=[{"name": "Sam Reed", "email": "sam@contoso.example"}])
        s.add(it)
        assign_items(s, [it], s.query(Project).order_by(Project.id).all())
        s.flush()
        rebuild_threads(s, {KEY})
        t = s.get(Thread, KEY)
        t.status, t.summary = "waiting_on_me", "Review the fictional plan"
        s.add(File(id=FID, source="sharepoint", name="Office quote.pdf", origin="shared", project_id=10,
                   client_id=1, modified_at=NOW, located_at=NOW))
        s.add(FileShare(file_id=FID, item_id=it.id, thread_key=KEY, shared_at=NOW, how="link"))
        s.commit()
    yield TestClient(app)


def change(c, pid=10, kind="thread", key=KEY, restore=False):
    response = c.post(f"/api/projects/{pid}/removed", json={"kind": kind, "key": key, "restore": restore})
    assert response.status_code == 200, response.text
    return response.json()


def test_thread_removal_survives_rebuild_and_all_scoped_views(c):
    change(c)
    change(c)  # retries are idempotent
    with SessionLocal() as s:
        assert s.query(TopicExclusion).count() == 1
        assert s.get(Thread, KEY).project_id == 11  # another eligible topic is still allowed
        assert s.get(Thread, KEY).client_id == 1
        assert s.get(Thread, KEY).status == "waiting_on_me"
        assert s.get(Thread, KEY).theme_ids == [30, 31]
        assert s.get(Item, "mail:fictional") is not None
        reassign_all(s)
        s.add(Item(id="mail:later", source="chat", thread_key=KEY, title="Alpha beta insights planning", ts=NOW,
                   project_id=10, client_id=1, theme_ids=[30, 31]))
        s.flush()
        rebuild_threads(s, {KEY})
        s.commit()
    assert c.get("/api/projects/10").json()["threads"] == []
    assert c.get("/api/projects/10").json()["summary"]["waiting_on_me"] == 0
    assert c.get("/api/threads", params={"project_id": 10}).json() == []
    assert len(c.get("/api/projects/11").json()["threads"]) == 1
    assert len(c.get("/api/clients/1").json()["threads"]) == 1
    with SessionLocal() as s:
        assert ask.get_project(s, "10")["recent_conversations"] == []
        assert ask.search_conversations(s, project="10")["results"] == []
        assert search(s, "alpha", project_id=10)["conversations"] == []
    rows = c.get("/api/projects/10/removed").json()
    assert [(r["kind"], r["key"]) for r in rows] == [("thread", KEY)]
    change(c, restore=True)
    change(c, restore=True)
    assert c.get("/api/projects/10/removed").json() == []
    assert len(c.get("/api/projects/10").json()["threads"]) == 1


def test_theme_removal_preserves_primary_and_other_theme(c):
    change(c, pid=30)
    with SessionLocal() as s:
        reassign_all(s)
        s.commit()
        t = s.get(Thread, KEY)
        assert (t.project_id, t.client_id, t.theme_ids) == (10, 1, [31])
        assert ask.get_project(s, "30")["recent_conversations"] == []
        assert search(s, "alpha", theme_id=30)["conversations"] == []
    assert c.get("/api/projects/30").json()["threads"] == []
    assert len(c.get("/api/projects/31").json()["threads"]) == 1
    change(c, pid=30, restore=True)
    assert len(c.get("/api/projects/30").json()["threads"]) == 1


def test_file_removal_blocks_shared_file_reappearance_and_ask(c):
    change(c, kind="file", key=FID)
    with SessionLocal() as s:
        tag_files(s)
        s.commit()
        f = s.get(File, FID)
        assert f and f.client_id == 1 and f.project_id != 10
        assert s.query(FileShare).filter_by(file_id=FID).count() == 1
        assert not ask.find_files(s, project="10")["files"]
        assert search(s, "Office", project_id=10)["files"] == []
    assert c.get("/api/projects/10").json()["files"] == []
    assert c.get("/api/projects/10").json()["summary"]["docs"] == 0
    assert len(c.get("/api/clients/1").json()["files"]) == 1
    # Other topic/theme relationships and the source conversation are not deleted.
    assert len(c.get("/api/projects/31").json()["files"]) == 1
    assert len(c.get(f"/api/threads/{KEY}/items").json()["files"]) == 1
    change(c, kind="file", key=FID, restore=True)
    assert len(c.get("/api/projects/10").json()["files"]) == 1


def test_file_can_match_another_topic_and_removal_is_topic_specific(c):
    with SessionLocal() as s:
        s.get(File, FID).name = "Alpha beta plan.docx"
        s.commit()
    change(c, kind="file", key=FID)
    with SessionLocal() as s:
        tag_files(s)
        s.commit()
        assert s.get(File, FID).project_id == 11
    assert len(c.get("/api/projects/11").json()["files"]) == 1
    change(c, pid=31, kind="file", key=FID)
    assert c.get("/api/projects/31").json()["files"] == []
    change(c, pid=31, kind="file", key=FID, restore=True)
    assert c.get("/api/projects/10").json()["files"] == []


def test_excluded_search_file_survives_pruning_and_collection(c):
    with SessionLocal() as s:
        s.query(FileShare).delete()
        f = s.get(File, FID)
        f.origin, f.client_id, f.modified_at = "search", None, NOW - timedelta(days=1000)
        s.commit()
    change(c, kind="file", key=FID)
    class NoResults:
        def call(self, *args, **kwargs):
            return {"value": []}
    with SessionLocal() as s:
        tag_files(s)
        collect_files(Ctx(s=s, client=NoResults(), me=Me(id="fictional", email="alex@contoso.example", name="Alex Reed", given="Alex"),
                          excl=Exclusions(), now=NOW))
        s.commit()
        assert s.get(File, FID) is not None
        assert FID not in rejected(s)
    change(c, kind="file", key=FID, restore=True)
    with SessionLocal() as s:
        assert s.get(File, FID) is not None


def test_invalid_requests_and_missing_source_restore(c):
    assert c.get("/api/projects/999/removed").status_code == 404
    assert c.post("/api/projects/10/removed", json={"kind": "event", "key": KEY}).status_code == 422
    assert c.post("/api/projects/10/removed", json={"kind": "thread", "key": "missing"}).status_code == 404
    assert c.post("/api/projects/0/removed", json={"kind": "thread", "key": KEY}).status_code == 404
    change(c, kind="file", key=FID)
    with SessionLocal() as s:
        s.query(FileShare).delete()
        s.delete(s.get(File, FID))
        s.commit()
    assert c.get("/api/projects/10/removed").json()[0]["title"] == "Unavailable document"
    change(c, kind="file", key=FID, restore=True)
    assert c.get("/api/projects/10/removed").json() == []


def test_explicit_assignment_supersedes_only_that_exclusion(c):
    change(c)
    change(c, pid=30)
    assert c.patch(f"/api/threads/{KEY}", json={"project_id": 10}).status_code == 200
    assert [r["key"] for r in c.get("/api/projects/10/removed").json()] == []
    assert len(c.get("/api/projects/30/removed").json()) == 1
    change(c, kind="file", key=FID)
    assert c.put(f"/api/files/{FID}/topic", json={"project_id": 10}).status_code == 200
    assert c.get("/api/projects/10/removed").json() == []
    assert len(c.get("/api/projects/10").json()["files"]) == 1


def test_browser_history_cannot_reintroduce_excluded_file(c):
    from saw.models import BrowsePage
    url = "https://contoso.example/documents/office-quote.pdf"
    with SessionLocal() as s:
        s.get(File, FID).web_url = url
        s.add(BrowsePage(id="fictional-browser", key=url, url=url, name="Office quote.pdf", domain="contoso.example",
                         kind="doc", first_seen=NOW, last_seen=NOW, project_id=10, client_id=1))
        s.commit()
    change(c, kind="file", key=FID)
    with SessionLocal() as s:
        assert search(s, "office", project_id=10)["opened"] == []
        tag_files(s)
        s.commit()
        assert s.get(File, FID).client_id == 1
    assert c.get("/api/files", params={"project_id": 10}).json()["files"] == []


@pytest.mark.parametrize("client_was_locked", [False, True])
def test_manual_topic_client_is_retained_across_later_rematching(c, client_was_locked):
    with SessionLocal() as s:
        s.add(Client(id=2, name="Fabrikam", domains=["fabrikam.example"], keywords=["fabrikam"]))
        s.add(Project(id=20, name="Delta rollout", client_id=2, keywords=["delta"]))
        it = s.get(Item, "mail:fictional")
        it.title, it.sender_email, it.participants = "Delta planning", "dana@fabrikam.example", []
        it.project_id, it.client_id = 20, 2
        th = s.get(Thread, KEY)
        th.project_id, th.project_locked, th.client_id, th.client_locked = 10, True, 1, client_was_locked
        s.commit()
    change(c)
    with SessionLocal() as s:
        reassign_all(s)
        s.commit()
        th = s.get(Thread, KEY)
        assert (th.project_id, th.client_id, th.client_locked) == (None, 1, True)
        assert th.status == "waiting_on_me"
    change(c, restore=True)
    with SessionLocal() as s:
        th = s.get(Thread, KEY)
        assert th.client_locked is client_was_locked
        assert th.client_id == (1 if client_was_locked else 2)
        assert th.project_id == (None if client_was_locked else 20)
        assert "topic_exclusion_client_lock" not in th.meta


def test_manually_added_theme_restores_only_automatic_membership(c):
    with SessionLocal() as s:
        it = s.get(Item, "mail:fictional")
        it.title, it.theme_ids = "Alpha beta planning", [31]
        th = s.get(Thread, KEY)
        th.meta, th.theme_ids = {"themes": {"add": [30, 31], "remove": []}}, [30, 31]
        s.commit()
    change(c, pid=30)
    change(c, pid=30, restore=True)
    with SessionLocal() as s:
        th = s.get(Thread, KEY)
        assert th.theme_ids == [31]
        assert th.meta["themes"]["add"] == [31]
        assert th.client_id == 1 and not th.client_locked


def test_restoration_does_not_force_an_item_into_a_topic_that_no_longer_matches(c):
    change(c)
    with SessionLocal() as s:
        s.get(Project, 10).keywords = ["unrelated-new-programme"]
        s.commit()
    change(c, restore=True)
    with SessionLocal() as s:
        th = s.get(Thread, KEY)
        assert th.project_id == 11
        assert s.get(Item, "mail:fictional") is not None


def test_file_restoration_keeps_automatic_topic_and_client_consistent(c):
    with SessionLocal() as s:
        s.add(Client(id=2, name="Fabrikam", domains=["fabrikam.example"], keywords=["fabrikam"]))
        s.add(Project(id=20, name="Delta rollout", client_id=2, keywords=["delta"]))
        f = s.get(File, FID)
        f.name, f.project_id, f.client_id, f.topic_locked = "Fabrikam delta proposal.docx", 10, 1, True
        s.commit()
    change(c, kind="file", key=FID)
    with SessionLocal() as s:
        tag_files(s)
        s.commit()
        assert s.get(File, FID).client_id == 1
        assert s.get(File, FID).project_id is None
    change(c, kind="file", key=FID, restore=True)
    with SessionLocal() as s:
        f = s.get(File, FID)
        assert (f.project_id, f.client_id, f.topic_locked) == (20, 2, False)


def test_no_client_or_topic_takes_the_themes_off_too_and_they_stay_off(c):
    """#6: choosing No client or topic clears themes as well, and matching doesn't put them back."""
    r = c.patch(f"/api/threads/{KEY}", json={"clear_project": True, "clear_client": True, "clear_themes": True})
    assert r.status_code == 200, r.text
    assert (r.json()["project_id"], r.json()["client_id"], r.json()["themes"]) == (None, None, [])
    with SessionLocal() as s:
        reassign_all(s)
        rebuild_threads(s, {KEY})
        s.commit()
        t = s.get(Thread, KEY)
        assert (t.project_id, t.client_id, t.theme_ids) == (None, None, [])
        assert t.meta["themes"]["remove"] == [30, 31]
    # Ticking a theme again afterwards still works.
    assert c.patch(f"/api/threads/{KEY}", json={"add_theme_id": 31}).json()["themes"] == [{"id": 31, "name": "Planning"}]


def test_no_client_or_topic_clears_a_copilot_sessions_themes(c):
    from saw import copilot_sessions
    from saw.models import CopilotSession

    with SessionLocal() as s:
        r = CopilotSession(id="chat:fictional", kind="chat", title="Alpha insights planning", started_at=NOW,
                           updated_at=NOW, meta={})
        s.add(r)
        copilot_sessions.tag(s, [r])
        s.commit()
        assert r.theme_ids == [30, 31]
    out = c.patch("/api/copilot-sessions/chat:fictional", json={"clear_project": True, "clear_client": True,
                                                               "clear_themes": True})
    assert out.status_code == 200, out.text
    with SessionLocal() as s:
        r = s.get(CopilotSession, "chat:fictional")
        copilot_sessions.tag(s, [r])
        assert (r.project_id, r.client_id, r.theme_ids) == (None, None, [])


# ---------------------------------------------------------------- reading only what a topic needs


@contextmanager
def loaded(model):
    """The rows of ``model`` read in full while this runs."""
    rows = []

    def note(row, _context):
        rows.append(row)

    event.listen(model, "load", note)
    try:
        yield rows
    finally:
        event.remove(model, "load", note)


def test_a_theme_reads_only_its_own_conversations(c):
    with SessionLocal() as s:
        for i in range(1200):  # the theme has 600, which is more than one batch
            s.add(Thread(key=f"mail:{i}", source="mail", title=f"Conversation {i}", theme_ids=[30] if i % 2 else [31] if i % 3 else [],
                         last_ts=NOW - timedelta(minutes=(i * 7) % 1201)))
        s.add(TopicExclusion(project_id=30, kind="thread", key="mail:1"))
        s.commit()
        newest = s.query(Thread).order_by(Thread.last_ts.desc())
        expected = [t.key for t in newest if 30 in t.theme_ids and t.key != "mail:1"]
    with SessionLocal() as s, loaded(Thread) as rows:
        newest, theme = s.query(Thread).order_by(Thread.last_ts.desc()), s.get(Project, 30)
        assert [t.key for t in main._scoped_threads(newest, theme)] == expected
        assert len(rows) == len(expected) == 600
        assert [t.key for t in main._scoped_threads(newest, theme, limit=5)] == expected[:5]


def test_the_number_of_files_matches_the_list(c):
    def file(fid, shared=False, **kw):
        s.add(File(id=fid, source="sharepoint", name=f"{fid}.docx", modified_at=NOW, located_at=NOW, **{"origin": "folder", **kw}))
        if shared:
            s.add(FileShare(file_id=fid, item_id="mail:fictional", thread_key=KEY, shared_at=NOW, how="link"))

    with SessionLocal() as s:
        file("filed", project_id=10, client_id=1)
        file("filed and shared", shared=True, project_id=10, client_id=1)
        file("only shared", shared=True, origin="shared")
        file("taken off", shared=True, project_id=10, client_id=1)
        file("folder", is_folder=True, project_id=10, client_id=1)
        file("shared folder", is_folder=True, origin="shared", project_id=10, client_id=1)
        file("someone else's", project_id=11)
        s.add(TopicExclusion(project_id=10, kind="file", key="taken off"))
        s.commit()
        # FID, from the fixture, is filed under the topic and shared in its conversation.
        for topic, client, count in ((10, None, 5), (30, None, 4), (None, 1, 7)):
            p = s.get(Project, topic) if topic else None
            assert len(main._related_files(s, p, client, limit=500)) == count
            s.expunge_all()
            p = s.get(Project, topic) if topic else None
            with loaded(File) as rows:
                assert main._related_count(s, p, client) == count
            assert rows == []
    assert c.get("/api/projects/10").json()["summary"]["docs"] == 5
