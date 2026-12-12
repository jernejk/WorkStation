import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-tasks-files-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw.collect import files as files_mod  # noqa: E402
from saw.collect.base import Ctx, Me  # noqa: E402
from saw.collect.files import collect_client_folders, collect_shared_files, link_name, links_in  # noqa: E402
from saw.collect.tasks import collect_tasks  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.mcp import McpError  # noqa: E402
from saw.models import Client, File, FileShare, Item, Project, Task, Thread  # noqa: E402
from saw.rules import Exclusions  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)
ME = Me(id="u-me", email="me@strantheavy.example", name="Pat Me", given="Pat")


def z(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class Fake:
    def __init__(self):
        self.calls = 0
        self.log = []
        self.planner = [
            {"id": "p1", "planId": "plan-meridian", "title": "Draft Q7 rollout plan", "percentComplete": 50, "priority": 1,
             "dueDateTime": z(NOW + timedelta(days=2)), "createdDateTime": z(NOW - timedelta(days=5)), "hasDescription": True},
            {"id": "p2", "planId": "plan-misc", "title": "Old thing", "percentComplete": 100, "priority": 5,
             "completedDateTime": z(NOW - timedelta(days=1))},
        ]
        self.todo_open = {"L1": [{"id": "t1", "title": "Call Ravi about Kestrel", "status": "notStarted",
                                  "importance": "high", "dueDateTime": {"dateTime": (NOW + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00.0000000"), "timeZone": "UTC"},
                                  "body": {"content": "<p>re pilot</p>", "contentType": "html"}}],
                          "FL": [{"id": "t2", "title": "RE: SOW", "status": "notStarted", "importance": "normal"}]}
        self.tree = {
            "ROOT": [{"id": "meridian", "name": "Meridian - Q7 Transformation", "folder": {}},
                     {"id": "legacy", "name": "zLEGACY - ANZ", "folder": {}},
                     {"id": "f0", "name": "Presales scope - UNSW.docx", "file": {}}],
            "meridian": [{"id": "sub", "name": "tenant config", "folder": {}}, {"id": "f1", "name": "Project Plan.xlsx", "file": {}}],
            "sub": [{"id": "f2", "name": "settings.json", "file": {}}],
            "legacy": [{"id": "fx", "name": "old.docx", "file": {}}],
        }

    def close(self):
        pass

    def rest(self, server, path, queries=None):
        self.calls += 1
        self.log.append((server, path))
        if path == "/v1.0/me/planner/tasks":
            return {"value": self.planner}
        if path == "/v1.0/me/planner/plans":
            return {"value": [{"id": "plan-meridian", "title": "Meridian Q7 Transformation"}]}
        if path.endswith("/details"):
            return {"description": "Includes Agent 365"}
        if path == "/lists":
            return [{"id": "L1", "displayName": "Tasks", "wellknownListName": "defaultList"},
                    {"id": "FL", "displayName": "Flagged Emails", "wellknownListName": "flaggedEmails"}]
        if path.startswith("/lists/"):
            assert queries == {"$filter": "status ne 'completed'", "$top": "200"}
            return self.todo_open[path.split("/")[2]]
        raise AssertionError(path)

    def call(self, server, tool, args=None):
        self.calls += 1
        self.log.append((server, tool))
        if tool == "findFileOrFolderInMyDrive":
            return {"value": [{"id": "ROOT", "name": "aaCLIENTS", "folder": {}}]}
        if tool == "getFolderChildrenInMyOnedrive":
            kids = self.tree[args["parentFolderId"]]
            return {"value": [{**k, "lastModifiedDateTime": z(NOW - timedelta(days=400)), "webUrl": f"https://x/{k['name']}",
                               "parentReference": {"driveId": "D"}} for k in kids]}
        if tool == "GetAttachments":
            return {"data": [{"name": "SOW v2.docx", "size": 120000, "isInline": False, "contentType": "application/msword"},
                             {"name": "image001.png", "size": 9000, "isInline": True, "contentType": "image/png"},
                             {"name": "logo.png", "size": 3000, "isInline": False, "contentType": "image/png"}]}
        if tool == "getFileOrFolderMetadataByUrl":
            if "contentstorage" in args["fileOrFolderUrl"]:
                raise McpError("403")
            return {"id": "deck", "name": "Kickoff.pptx", "file": {}, "webUrl": args["fileOrFolderUrl"],
                    "lastModifiedDateTime": z(NOW - timedelta(days=3)), "parentReference": {"driveId": "S"},
                    "lastModifiedBy": {"user": {"displayName": "Ravi"}}}
        raise AssertionError(tool)


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        set_state(s, "me", {"email": ME.email, "name": ME.name, "given": ME.given})
        s.add_all([Client(id=1, name="Meridian", domains=["meridian.example"], keywords=["meridian"]),
                   Client(id=2, name="Kestrel", domains=["kestrel.example"], keywords=["kestrel"])])
        s.add_all([Project(id=10, name="Meridian Q7 Transformation", kind="engagement", client_id=1, keywords=["q7 transformation"]),
                   Project(id=11, name="Kestrel Copilot Cowork", kind="engagement", client_id=2, keywords=["cowork"]),
                   Project(id=13, name="Agent 365", kind="theme", keywords=["agent 365"])])
        s.commit()
        yield s


def ctx(s, fake):
    return Ctx(s=s, client=fake, me=ME, excl=Exclusions(), now=NOW)


def test_tasks(db):
    fake = Fake()
    collect_tasks(ctx(db, fake))
    db.commit()
    p1, p2 = db.get(Task, "planner:p1"), db.get(Task, "planner:p2")
    assert (p1.status, p1.priority, p1.container, p1.notes) == ("in_progress", "urgent", "Meridian Q7 Transformation", "Includes Agent 365")
    assert (p1.client_id, p1.project_id) == (1, 10)  # matched on the plan name
    assert p1.web_url == "https://tasks.office.com/strantheavy.example/Home/Task/p1"
    assert p2.status == "completed"
    t1, t2 = db.get(Task, "todo:t1"), db.get(Task, "todo:t2")
    assert (t1.priority, t1.notes, t1.due_at.date().isoformat(), t1.client_id) == ("important", "re pilot", (NOW + timedelta(days=4)).date().isoformat(), 2)
    assert t2.flagged_email and t2.container == "Flagged email"
    # Within the interval nothing is fetched again.
    calls = fake.calls
    collect_tasks(ctx(db, fake))
    assert fake.calls == calls
    # Later: p1 unassigned from me, t1 done in To Do.
    fake.planner = [fake.planner[1]]
    fake.todo_open["L1"] = []
    set_state(db, "tasks.last_run", None)
    collect_tasks(ctx(db, fake))
    db.commit()
    assert db.get(Task, "planner:p1") is None
    assert db.get(Task, "todo:t1").status == "completed" and db.get(Task, "todo:t2").status == "open"


class Paged(Fake):
    def __init__(self, failure=None):
        super().__init__()
        self.failure = failure
        self.second = []

    def rest(self, server, path, queries=None):
        pages = {
            "/v1.0/me/planner/tasks": ([{**self.planner[1], "title": "Changed"}], [self.planner[0]]),
            "/v1.0/me/planner/plans": ([], [{"id": "plan-meridian", "title": "Updated plan"}]),
            "/lists": ([{"id": "FL"}], [{"id": "L1"}]),
            "/lists/L1/tasks": ([], self.todo_open["L1"]),
        }
        if path == "/lists/FL/tasks":
            return [{**self.todo_open["FL"][0], "title": "Changed"}]
        if path not in pages:
            return super().rest(server, path, queries)
        first, second = pages[path]
        if (queries or {}).get("$skiptoken"):
            assert queries == {"$skiptoken": "p+2=/", "$top": "50"}
            self.second.append(path)
            if self.failure == path:
                raise McpError("Page unavailable")
            return {"value": second}
        return {"value": first, "@odata.nextLink": f"https://tasks.example{path}?%24skiptoken=p%2B2%3D%2F&$top=50"}


def test_later_pages_keep_assigned_and_open_tasks(db):
    collect_tasks(ctx(db, Fake()))
    set_state(db, "tasks.last_run", None)
    db.commit()
    fake = Paged()
    run = ctx(db, fake)
    collect_tasks(run)
    db.commit()
    assert db.get(Task, "planner:p1").container == "Updated plan"
    assert db.get(Task, "todo:t1").status == "open"
    assert len(fake.second) == 4 and not run.failures


@pytest.mark.parametrize("failure,label", [
    ("/v1.0/me/planner/tasks", "Planner"), ("/v1.0/me/planner/plans", "Planner"),
    ("/lists", "To Do"), ("/lists/L1/tasks", "To Do"),
])
def test_failed_second_page_preserves_that_source_and_retries(db, failure, label):
    collect_tasks(ctx(db, Fake()))
    last = z(NOW - timedelta(days=1))
    set_state(db, "tasks.last_run", last)
    db.commit()
    run = ctx(db, Paged(failure))
    collect_tasks(run)
    db.commit()
    assert db.get(Task, "planner:p1").status == "in_progress"
    assert db.get(Task, "todo:t1").status == "open"
    assert db.get(Task, "planner:p2").title == ("Old thing" if label == "Planner" else "Changed")
    assert db.get(Task, "todo:t2").title == ("RE: SOW" if label == "To Do" else "Changed")
    assert list(run.failures) == [label] and get_state(db, "tasks.last_run") == last


@pytest.mark.parametrize("problem", ["repeated", "unreadable", "missing query"])
def test_unusable_continuation_does_not_retire_tasks(db, problem):
    collect_tasks(ctx(db, Fake()))
    set_state(db, "tasks.last_run", None)
    db.commit()

    class Broken(Fake):
        def rest(self, server, path, queries=None):
            if server == "planner":
                if queries and problem == "unreadable":
                    raise ValueError("Invalid response")
                link = "more" if problem == "missing query" else "?$skiptoken=again"
                return {"value": [], "@odata.nextLink": link}
            return super().rest(server, path, queries)

    run = ctx(db, Broken())
    collect_tasks(run)
    db.commit()
    assert list(run.failures) == ["Planner"] and run.stats["tasks_todo"] == 2
    assert db.get(Task, "planner:p1").status == "in_progress"


def test_planner_finishes_a_healthy_101_page_list(db):
    class LongList(Fake):
        def rest(self, server, path, queries=None):
            if path != "/v1.0/me/planner/tasks":
                return super().rest(server, path, queries)
            number = int((queries or {}).get("$skiptoken", 1))
            page = {"value": [{"id": f"task{number}", "title": f"Review item {number}"}]}
            if number < 101:
                page["@odata.nextLink"] = f"?$skiptoken={number + 1}"
            return page

    run = ctx(db, LongList())
    collect_tasks(run)
    db.commit()
    assert not run.failures and run.stats["tasks_planner"] == 101
    assert db.get(Task, "planner:task101").title == "Review item 101"
    assert get_state(db, "tasks.last_run") == z(NOW)
    retry = ctx(db, LongList())
    collect_tasks(retry)
    assert retry.stats["tasks_skipped"] == 1


def test_changing_fragments_stop_and_keep_the_cache(db):
    collect_tasks(ctx(db, Fake()))
    set_state(db, "tasks.last_run", None)
    db.commit()
    calls = []

    class Endless(Fake):
        def rest(self, server, path, queries=None):
            if server != "planner":
                return super().rest(server, path, queries)
            calls.append(queries)
            assert len(calls) <= 2
            return {"value": [], "@odata.nextLink": f"?$skiptoken=again#{len(calls)}"}

    run = ctx(db, Endless())
    collect_tasks(run)
    db.commit()
    assert len(calls) == 2 and list(run.failures) == ["Planner"]
    assert run.stats["tasks_todo"] == 2 and get_state(db, "tasks.last_run") is None
    assert db.get(Task, "planner:p1").status == "in_progress"


def test_client_folders(db):
    fake = Fake()
    collect_client_folders(ctx(db, fake))
    db.commit()
    files = {f.name: f for f in db.query(File)}
    assert set(files) == {"Presales scope - UNSW.docx", "Project Plan.xlsx", "settings.json"}  # zLEGACY skipped
    plan, cfg = files["Project Plan.xlsx"], files["settings.json"]
    assert (plan.origin, plan.client_id, plan.project_id, plan.folder_path) == ("folder", 1, 10, "aaCLIENTS/Meridian - Q7 Transformation")
    assert (cfg.client_id, cfg.project_id, cfg.folder_path) == (1, 10, "aaCLIENTS/Meridian - Q7 Transformation/tenant config")
    assert files["Presales scope - UNSW.docx"].client_id is None
    # Moved out of the folder: forgotten next walk.
    fake.tree["meridian"] = [{"id": "sub", "name": "tenant config", "folder": {}}]
    set_state(db, "files.folders_last_run", None)
    collect_client_folders(ctx(db, fake))
    db.commit()
    assert {f.name for f in db.query(File)} == {"Presales scope - UNSW.docx", "settings.json"}


def test_links():
    body = ("See https://strantheavy.sharepoint.com/:p:/r/sites/Meridian/Shared%20Documents/Kickoff.pptx?d=abc. and "
            "https://nam11.safelinks.protection.outlook.com/?url=https%3A%2F%2Fstrantheavy-my.sharepoint.com%2Fpersonal%2Fx%2FDocuments%2FPlan.xlsx&data=1 "
            "also the site https://strantheavy.sharepoint.com/sites/Northbank?xsdata=zz and https://strantheavy.sharepoint.com/:fl:/g/contentstorage/CSP_1")
    found = links_in(body)
    assert found == ["https://strantheavy-my.sharepoint.com/personal/x/Documents/Plan.xlsx",
                     "https://strantheavy.sharepoint.com/:p:/r/sites/Meridian/Shared%20Documents/Kickoff.pptx?d=abc",
                     "https://strantheavy.sharepoint.com/:fl:/g/contentstorage/CSP_1"]
    assert link_name("https://strantheavy.sharepoint.com/:fl:/g/contentstorage/CSP_1") == "Loop component"
    assert link_name("https://a.sharepoint.com/sites/x/Shared%20Documents/My%20Plan.xlsx") == "My Plan.xlsx"


def _thread(s, key, project_id, client_id, items):
    s.add(Thread(key=key, source=key.split(":")[0], title=key, last_ts=NOW, project_id=project_id, client_id=client_id))
    for i, (iid, body, meta, from_me) in enumerate(items):
        s.add(Item(id=iid, source=key.split(":")[0], thread_key=key, title=key, sender_name="Me" if from_me else "Ravi",
                   sender_email="me@strantheavy.example" if from_me else "ravi@kestrel.example", from_me=from_me,
                   ts=NOW - timedelta(hours=10 - i), body=body, participants=[], meta=meta, web_url=f"https://outlook/{iid}"))


def test_shared_files_and_api(db, monkeypatch):
    _thread(db, "mail:g", 11, 2, [
        ("mail:m1", "Deck: https://strantheavy.sharepoint.com/:p:/r/sites/G/Kickoff.pptx", {"hasAttachments": True}, False),
        ("mail:m2", "Same deck again https://strantheavy.sharepoint.com/:p:/r/sites/G/Kickoff.pptx and a loop "
                    "https://strantheavy.sharepoint.com/:fl:/g/contentstorage/CSP_9", {}, True),
    ])
    _thread(db, "chat:c", None, 1, [("chat:c:1", "", {"files": [{"name": "Kickoff.pptx",
                                                                  "url": "https://strantheavy.sharepoint.com/:p:/r/sites/G/Kickoff.pptx"}]}, False)])
    db.commit()
    fake = Fake()
    collect_shared_files(ctx(db, fake))
    db.commit()
    deck = db.query(File).filter(File.name == "Kickoff.pptx").one()
    assert deck.id == "S:deck" and deck.origin == "shared"
    assert [c for c in fake.log if c[1] == "getFileOrFolderMetadataByUrl"].__len__() == 2  # deck once (cached), loop once
    shares = {(x.file_id, x.item_id, x.how) for x in db.query(FileShare)}
    assert ("S:deck", "mail:m1", "link") in shares and ("S:deck", "mail:m2", "link") in shares
    assert ("S:deck", "chat:c:1", "teams") in shares
    sow = db.query(File).filter(File.name == "SOW v2.docx").one()
    assert sow.source == "mail" and sow.web_url == "https://outlook/mail:m1"
    assert db.query(File).filter(File.name.in_(["image001.png", "logo.png"])).count() == 0
    loop = db.query(File).filter(File.source == "link").one()
    assert loop.name == "Loop component"
    # Nothing new: a second run makes no lookups.
    calls = fake.calls
    collect_shared_files(ctx(db, fake))
    assert fake.calls == calls

    # Folder files and tasks for the API.
    collect_client_folders(ctx(db, fake))
    collect_tasks(ctx(db, fake))
    db.commit()
    from api.main import app

    c = TestClient(app)
    topic = c.get("/api/projects/11").json()
    names = {f["name"]: f for f in topic["files"]}
    assert set(names) == {"Kickoff.pptx", "SOW v2.docx", "Loop component"}
    # Shares listed are the ones in this topic's conversations (the Meridian chat isn't).
    assert [x["shared_by"] for x in names["Kickoff.pptx"]["shares"]] == ["You", "Ravi"]
    assert [t["title"] for t in topic["tasks"]] == ["Call Ravi about Kestrel"]
    meridian = c.get("/api/clients/1").json()
    assert {"Project Plan.xlsx", "settings.json", "Kickoff.pptx"} <= {f["name"] for f in meridian["files"]}
    assert [t["title"] for t in meridian["tasks"]] == ["Draft Q7 rollout plan"]
    plan = next(f for f in meridian["files"] if f["name"] == "Project Plan.xlsx")
    assert plan["origin"] == "folder" and plan["folder_path"] == "aaCLIENTS/Meridian - Q7 Transformation"
    assert {f["name"] for f in c.get("/api/threads/mail:g/items").json()["files"]} == {"Kickoff.pptx", "SOW v2.docx", "Loop component"}
    all_open = c.get("/api/tasks").json()
    assert [t["title"] for t in all_open][:2] == ["Draft Q7 rollout plan", "Call Ravi about Kestrel"]
    assert all_open[0]["client"] == "Meridian" and all_open[0]["project"] == "Meridian Q7 Transformation"
    counts = c.get("/api/today").json()["counts"]
    assert counts["tasks"] == 3 and counts["tasks_due"] == 2  # due in 2 and 4 days
    overview = c.get("/api/projects").json()
    assert next(p for p in overview["projects"] if p["id"] == 10)["tasks"] == 1

    # A topic edit re-matches tasks and folder files.
    db.get(Project, 10).keywords = ["q7 transformation"]
    c.put("/api/config/projects/10", json={"name": "Meridian Q7", "kind": "engagement", "client_id": 1, "keywords": ["nothing"]})
    from saw import rematch

    assert rematch.wait(30)  # matching again happens in the background (#142)
    db.expire_all()
    assert db.get(Task, "planner:p1").project_id == 10  # Meridian's only topic: still matched via the client
    monkeypatch.setattr(files_mod.settings, "onedrive_client_folders", [])
    collect_client_folders(ctx(db, fake))  # nothing configured: no-op


@pytest.mark.parametrize("source", ["planner", "todo"])
def test_unreadable_list_keeps_tasks_and_retries_next_run(db, source):
    fake = Fake()
    collect_tasks(ctx(db, fake))
    set_state(db, "tasks.last_run", None)
    db.commit()
    rest = fake.rest

    def unreadable(server, path, queries=None):
        if server == source:
            return {"error": "Unavailable", "value": []}
        return rest(server, path, queries)

    fake.rest = unreadable
    run = ctx(db, fake)
    collect_tasks(run)
    db.commit()
    assert list(run.failures) == ["Planner" if source == "planner" else "To Do"]
    assert db.get(Task, "planner:p1").status == "in_progress"
    assert db.get(Task, "todo:t1").status == "open"
    fake.rest = rest
    retry = ctx(db, fake)
    collect_tasks(retry)
    assert not retry.failures and not retry.stats.get("tasks_skipped")
