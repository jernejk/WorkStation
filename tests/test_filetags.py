import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-filetags-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw.collect.base import Ctx, Me  # noqa: E402
from saw.collect.files import collect_files  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.filetags import collect_file_tags, location_of, rejected, tag_files  # noqa: E402
from saw.models import Client, File, FileShare, Project, Thread  # noqa: E402
from saw.rules import Exclusions  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)
ME = Me(id="u-me", email="me@strantheavy.example", name="Pat Me", given="Pat")
SITE = "https://strantheavy.sharepoint.com/sites/ClientWork"


def meta(path: str) -> dict:
    return {"parentReference": {"driveId": "D", "path": f"/drives/D/root:/{path}", "sharepointIds": {"siteUrl": SITE}}}


class Fake:
    def __init__(self):
        self.calls = []
        self.where = {"d9": "Advisory/02_CLIENTS & ENGAGEMENTS/Meridian/Q7 Transformation/03. Deliverables",
                      "deck": "Shared Documents/Public Services/Decks", "ws": "Shared Documents/Readiness"}

    def call(self, server, tool, args=None):
        self.calls.append(tool)
        if tool == "getFileOrFolderMetadata":
            assert args["documentLibraryId"] == "D"
            return meta(self.where[args["fileOrFolderId"]])
        if tool in ("findFileOrFolder", "findFileOrFolderInMyDrive"):
            if server == "onedrive" or "Transport" not in args["searchQuery"]:
                return {"value": []}
            return {"value": [{"id": "d9", "name": "D.9 Copilot Agents Governance Framework.pptx", "file": {},
                               "lastModifiedDateTime": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "parentReference": {"driveId": "D"}},
                              {"id": "deck", "name": "AI and Copilot for Government.pptx", "file": {},
                               "lastModifiedDateTime": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "parentReference": {"driveId": "D"}}]}
        raise AssertionError(tool)


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add_all([Client(id=1, name="Meridian", domains=["meridian.example"], keywords=["meridian"]),
                   Client(id=2, name="Kestrel", domains=["kestrel.example"], keywords=["kestrel"]),
                   Client(id=4, name="Department of Transport", domains=["transport.gov.au"], keywords=[])])
        s.add_all([Project(id=10, name="Meridian Q7 Transformation", kind="engagement", client_id=1, keywords=["q7 transformation"]),
                   Project(id=12, name="Meridian Copilot uplift", kind="engagement", client_id=1, keywords=["uplift"]),
                   Project(id=11, name="Kestrel Copilot Cowork", kind="engagement", client_id=2, keywords=["cowork"]),
                   Project(id=9, name="Department of Transport - Copilot", kind="engagement", client_id=4, keywords=[]),
                   Project(id=13, name="Agent 365", kind="theme", keywords=["agent 365", "agent365"])])
        s.add(Thread(key="chat:q7", source="chat", title="MERIDIAN Q7 Transformation Team Chat", last_ts=NOW, project_id=10, client_id=1))
        s.commit()
        yield s


def ctx(s, fake):
    return Ctx(s=s, client=fake, me=ME, excl=Exclusions(), now=NOW)


def test_location_of():
    assert location_of(meta("Advisory/Meridian/Q7%20Transformation")) == "ClientWork/Advisory/Meridian/Q7 Transformation"
    assert location_of({"parentReference": {"path": "/drive/root:/Documents/x",
                                            "sharepointIds": {"siteUrl": "https://a-my.sharepoint.com/personal/pat_a_com"}}}) == "OneDrive/Documents/x"
    assert location_of({"parentReference": {"driveId": "D"}}) is None


def test_search_results_are_checked_against_where_they_live(db):
    fake = Fake()
    collect_files(ctx(db, fake))  # Transport's search finds a Meridian deck and an unrelated one
    db.commit()
    assert {f.id: f.project_id for f in db.query(File)} == {"D:d9": 9, "D:deck": 9}  # a lead only
    collect_file_tags(ctx(db, fake))
    db.commit()
    d9 = db.get(File, "D:d9")
    assert (d9.project_id, d9.client_id, d9.tag_reason, d9.found_for) == (10, 1, "location", 9)
    assert d9.location.endswith("Meridian/Q7 Transformation/03. Deliverables")
    assert db.get(File, "D:deck") is None and "D:deck" in rejected(db)  # nothing ties it to anything
    # Not stored (or looked up) again.
    from saw.state import set_state

    set_state(db, "files.last_run", None)
    fake.calls.clear()
    collect_files(ctx(db, fake))
    collect_file_tags(ctx(db, fake))
    assert db.get(File, "D:deck") is None and "getFileOrFolderMetadata" not in fake.calls


def _shared(s, fid, name, thread="chat:q7", location=None):
    s.add(File(id=fid, source="sharepoint", name=name, origin="shared", modified_at=NOW, location=location,
               located_at=NOW if location else None))
    s.add(FileShare(file_id=fid, item_id=f"i-{fid}", thread_key=thread, shared_at=NOW, how="teams"))


def test_name_location_and_conversation(db):
    _shared(db, "D:ws", "3. M365 Copilot Readiness Workshops.pptx", location="ClientWork/Shared Documents/Readiness")
    _shared(db, "D:gm", "Kestrel SOW v3.docx")
    _shared(db, "D:bn", "Meridian uplift notes.docx")
    _shared(db, "D:bc", "Meridian notes.docx")
    db.add(File(id="D:a365", source="sharepoint", name="Agent365_Mobilisation_Email_Template.docx", origin="search", found_for=13,
                modified_at=NOW, located_at=NOW, location="Proposals/Shared Documents"))
    db.add(File(id="D:fol", source="onedrive", name="plan.xlsx", origin="folder", folder_path="aaCLIENTS/Kestrel - Cowork", modified_at=NOW))
    db.flush()
    tag_files(db)
    got = {f.id: (f.project_id, f.client_id, f.tag_reason) for f in db.query(File)}
    assert got["D:ws"] == (10, 1, "conversation")  # shared in the Q7 chat
    assert got["D:gm"] == (11, 2, "name")  # its name says Kestrel, wherever it was shared
    assert got["D:bn"] == (12, 1, "name")  # a Meridian topic by name beats the chat's topic
    assert got["D:bc"] == (10, 1, "name")  # Meridian by name; the topic from the chat (also Meridian)
    assert got["D:fol"] == (11, 2, "folder")
    assert got["D:a365"] == (13, None, "name")  # a theme's search result about that theme is kept


def test_set_and_clear_from_the_api(db):
    _shared(db, "D:ws", "Readiness Workshops.pptx")
    db.commit()
    from api.main import app

    c = TestClient(app)
    tag_files(db)
    db.commit()
    assert c.put("/api/files/D:ws/topic", json={"project_id": 11}).json()["topic_locked"] is True
    db.expire_all()
    tag_files(db)  # a re-tag doesn't undo it
    f = db.get(File, "D:ws")
    assert (f.project_id, f.client_id, f.tag_reason) == (11, 2, "manual")
    row = next(r for r in c.get("/api/files?days=30").json()["files"] if r["id"] == "D:ws")
    assert (row["project"], row["tag_reason"], row["topic_locked"], row["editable"]) == ("Kestrel Copilot Cowork", "manual", True, True)
    assert c.put("/api/files/D:ws/topic", json={"client_id": 1}).json()["project_id"] is None
    r = c.put("/api/files/D:ws/topic", json={"auto": True}).json()
    assert (r["project_id"], r["tag_reason"], r["topic_locked"]) == (10, "conversation", False)
    assert c.put("/api/files/nope/topic", json={}).status_code == 404
    assert c.put("/api/files/D:ws/topic", json={"project_id": 999}).status_code == 404


def test_locate_budget_and_failures(db):
    for i in range(3):
        db.add(File(id=f"D:x{i}", source="sharepoint", name=f"x{i}.docx", origin="shared", modified_at=NOW - timedelta(hours=i)))
    db.commit()

    class Failing(Fake):
        def call(self, server, tool, args=None):
            from saw.mcp import McpError

            self.calls.append(tool)
            raise McpError("403")

    fake = Failing()
    from saw.filetags import locate

    assert locate(ctx(db, fake), budget=2) == 2
    assert locate(ctx(db, fake), budget=2) == 1  # failures are not retried every run
    assert locate(ctx(db, fake), budget=2) == 0 and len(fake.calls) == 3
