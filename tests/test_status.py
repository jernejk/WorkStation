"""Uses the SQLite database named by SAW_DATABASE_URL (see README / tests run instructions)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw.assign import rebuild_threads
from saw.db import Base, SessionLocal, engine
from saw.models import Item, Project, Thread

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def add_item(s, id_, key, ts, from_me=False):
    s.add(Item(id=id_, source="mail", thread_key=key, title="Budget", sender_name="Sam", from_me=from_me, ts=ts))


def locked_thread(s, key, status="dismissed", locked_at=None):
    add_item(s, f"{key}-1", key, NOW - timedelta(hours=3))
    s.flush()
    rebuild_threads(s, {key})
    t = s.get(Thread, key)
    t.status, t.status_locked, t.status_locked_at = status, True, locked_at or NOW - timedelta(hours=2)
    s.commit()
    return t


def test_reply_from_someone_else_reopens_locked_status(s):
    t = locked_thread(s, "k1")
    add_item(s, "k1-2", "k1", NOW - timedelta(hours=1))
    s.flush()
    rebuild_threads(s, {"k1"})
    assert t.status_locked is False and t.status_locked_at is None


def test_my_own_reply_keeps_status_locked(s):
    t = locked_thread(s, "k2", status="done")
    add_item(s, "k2-2", "k2", NOW - timedelta(hours=1), from_me=True)
    s.flush()
    rebuild_threads(s, {"k2"})
    assert t.status_locked is True and t.status == "done"


def test_older_messages_do_not_reopen(s):
    t = locked_thread(s, "k3")
    rebuild_threads(s, {"k3"})
    assert t.status_locked is True


def test_bulk_endpoint_sets_status_and_project(s):
    p = Project(name="Apollo", domains=[], keywords=[], active=True)
    s.add(p)
    for k in ("b1", "b2"):
        add_item(s, f"{k}-1", k, NOW - timedelta(hours=1))
    s.flush()
    rebuild_threads(s, {"b1", "b2"})
    s.commit()
    client = TestClient(app)

    r = client.post("/api/threads/bulk", json={"keys": ["b1", "b2", "missing"], "status": "dismissed", "project_id": p.id})
    assert r.status_code == 200 and r.json() == {"updated": 2}
    s.expire_all()
    for k in ("b1", "b2"):
        t = s.get(Thread, k)
        assert (t.status, t.status_locked, t.project_id, t.project_locked) == ("dismissed", True, p.id, True)
        assert t.status_locked_at is not None

    listed = {t["key"] for t in client.get("/api/threads").json()}
    assert not listed & {"b1", "b2"}  # dismissed hidden by default
    assert {t["key"] for t in client.get("/api/threads?status=dismissed").json()} >= {"b1", "b2"}

    r = client.post("/api/threads/bulk", json={"keys": ["b1"], "clear_project": True})
    assert r.json() == {"updated": 1}
    s.expire_all()
    assert s.get(Thread, "b1").project_id is None


def test_bulk_endpoint_rejects_unknown_status(s):
    r = TestClient(app).post("/api/threads/bulk", json={"keys": ["x"], "status": "archived"})
    assert r.status_code == 422

def test_worker_start_clears_orphaned_runs(s):
    from saw.models import Run
    from worker.main import clear_orphaned_runs

    s.add_all([Run(trigger="schedule", status="running", started_at=NOW - timedelta(minutes=5), stats={}),
               Run(trigger="manual", status="requested", stats={}),
               Run(trigger="schedule", status="ok", stats={})])
    s.commit()
    assert clear_orphaned_runs() == 1
    s.expire_all()
    assert sorted(r.status for r in s.query(Run).all()) == ["error", "ok", "requested"]
    stuck = s.query(Run).filter(Run.status == "error").one()
    assert stuck.error == "abandoned (worker restarted)" and stuck.finished_at
