"""Backup boundaries, including what someone with the passphrase can actually recover."""

import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import JSON, null, select

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./backup-test.db")

from api import ask as ask_api  # noqa: E402
from api.main import app  # noqa: E402
from saw import appconfig, backup as b, llmconfig, org, secret, setup_azure  # noqa: E402
from saw.actions import ActionLog  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Client, Item, OrgIcon, Project  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402

NOW = datetime(2026, 12, 18, 6, tzinfo=timezone.utc)
PHRASE = "a fictional kestrel flies"


@pytest.fixture()
def folder(tmp_path, monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(b, "_machine", lambda: "Meridian")
    monkeypatch.setattr(b, "_now", lambda: NOW)
    monkeypatch.setattr(b, "_sync_warning", lambda p: None)
    with SessionLocal.begin() as s:
        s.add(Client(id=30, name="Kestrel"))
        s.flush()
        s.add_all([Project(id=20, name="Depot", client_id=30, suggestion=null()),
                   Project(id=21, name="Shutdown", suggestion=JSON.NULL)])
        s.add(ActionLog(id=2, actor="me", action="changed"))
        s.flush()
        s.add(ActionLog(id=1, actor="me", action="undone", about_id=2))
    yield str(tmp_path)
    Base.metadata.drop_all(engine)


def _first(folder):
    b.configure(folder, PHRASE)
    b.run()
    cfg = b._config()
    assert not cfg["error"]
    archive = b._archive(folder, cfg["id"])
    return archive, b._indices(archive)[0]


def _raw(archive, name):
    key = b._unlock(archive, PHRASE)
    m = b._index(archive, key, name)
    return b._json(m) + b"".join(b._open(key, table + "/" + blob, (archive / blob).read_bytes())
                                 for table, spec in m["tables"].items() for blob, _ in spec["blocks"])


def test_round_trip_excludes_secrets(folder):
    marker = "private canary"
    with SessionLocal.begin() as s:
        for key in ("azure.token_cache", "chatgpt.account", "setup.target", "ai.managed", "ai.keeper",
                    "telemetry.installation", "people.profiles", "future.signin"):
            set_state(s, key, {"value": marker})
        set_state(s, appconfig.KEY, {"proxy_url": marker, "github_token": marker, "english": "Australian English",
                                      "browser_profiles": [marker], "future_secret": marker})
        set_state(s, llmconfig.KEY, {"api_key": marker, "model": "example",
                                      "subscription": {"provider": "copilot", "model": "example", "credential": marker}})
        set_state(s, org.KEY, {"name": "Kestrel", "other": [{"anything": secret.protect(marker), "access_token": marker}]})
        set_state(s, "me", {"id": "A1", "name": "Alex Morgan", "fetched": NOW.isoformat()})
        s.add(OrgIcon(domain="kestrel.example", data=marker.encode()))
        s.add(Item(id="one", thread_key="two", source="mail", ts=NOW, body="Résumé 🐦", meta={"list": ["a", None], "nested": {}}))
    archive, name = _first(folder)
    data = _raw(archive, name)
    assert marker.encode() not in data and b"dpapi:" not in data and b"plain:" not in data
    assert b"backup.local" not in data and b"telemetry.installation" not in data
    assert b"Kestrel" in data and PHRASE.encode() not in data
    for f in archive.iterdir():
        assert b"Kestrel" not in f.read_bytes() and b"Meridian" not in f.read_bytes()
    with SessionLocal.begin() as s:
        set_state(s, "telemetry.installation", {"id": "destination"})
        s.get(Client, 30).name = "Changed"
    b.restore(folder, PHRASE, archive.name, name)
    with SessionLocal.begin() as s:
        assert get_state(s, "telemetry.installation") == {"id": "destination"}
        assert get_state(s, b.KEY) is None
        assert s.get(Client, 30).name == "Kestrel"
        assert s.get(ActionLog, 1).about_id == 2
        assert s.get(OrgIcon, "kestrel.example") is None
        assert s.get(Item, "one").body == "Résumé 🐦"
        assert s.get(Item, "one").meta == {"list": ["a", None], "nested": {}}
        assert get_state(s, "me") == {"id": "A1", "name": "Alex Morgan", "fetched": None}  # to compare with the next sign-in
        assert b._utc(s.get(Item, "one").ts) == NOW
        assert s.scalars(select(Project.suggestion.is_(None)).order_by(Project.id)).all() == [True, False]
        assert get_state(s, appconfig.KEY) == {"english": "Australian English"}
        assert llmconfig.subscription(s).credential == ""
        client = Client(name="Fabrikam")
        s.add(client)
        s.flush()
        assert client.id > 30


def test_no_change_no_new_blobs_and_rewrap_only_changes_key(folder):
    archive, name = _first(folder)
    before = {p: p.stat().st_mtime_ns for p in archive.glob("*.blob")}
    b.run()
    new = PHRASE + " further"
    b.change_phrase(PHRASE, new)
    assert before == {p: p.stat().st_mtime_ns for p in archive.glob("*.blob")}
    with pytest.raises(b.BackupError, match="passphrase"):
        b.discover(folder, PHRASE)
    assert b.discover(folder, new)["copies"][0]["machine"] == "Meridian"
    b.restore(folder, new, archive.name, b._indices(archive)[0])


@pytest.mark.parametrize("part", ["key", "index", "blob"])
def test_corruption_never_starts_replacement(folder, part, monkeypatch):
    archive, name = _first(folder)
    p = {"key": archive / "key", "index": archive / name, "blob": next(archive.glob("*.blob"))}[part]
    data = bytearray(p.read_bytes())
    data[-1] ^= 1
    p.write_bytes(data)
    monkeypatch.setattr(b, "_replace", lambda *_: pytest.fail("database touched"))
    with pytest.raises(b.BackupError, match="damaged"):
        b.restore(folder, PHRASE, archive.name, name)


def test_failure_after_deletes_rolls_back(folder, monkeypatch):
    archive, name = _first(folder)
    with SessionLocal.begin() as s:
        s.get(Client, 30).name = "Keep this"
    insert = b._insert

    def fail(conn, stage, key, table, spec):
        insert(conn, stage, key, table, spec)
        if table.name == "project":
            raise OSError("disk full")

    monkeypatch.setattr(b, "_insert", fail)
    with pytest.raises(OSError):
        b.restore(folder, PHRASE, archive.name, name)
    with SessionLocal() as s:
        assert s.get(Client, 30).name == "Keep this" and s.get(ActionLog, 1).about_id == 2


def test_interruption_keeps_previous_copy_and_no_cross_install_pruning(folder, monkeypatch):
    first, name = _first(folder)
    other, _ = _first(folder)
    assert len(b.discover(folder, PHRASE)["copies"]) == 2
    with SessionLocal.begin() as s:
        s.get(Client, 30).name = "Changed"
    atomic = b._atomic

    def fail(p, data):
        if p.suffix == ".index":
            raise OSError("disk full")
        atomic(p, data)

    monkeypatch.setattr(b, "_atomic", fail)
    b.run()
    assert b._config()["error"]
    assert len(b._indices(other)) == 1
    b._prune(other, b._data_key(b._config()), NOW)
    b.restore(folder, PHRASE, first.name, name)
    with SessionLocal() as s:
        assert s.get(Client, 30).name == "Kestrel"


def test_daily_catch_up_and_disconnected_drive(folder, monkeypatch):
    archive, name = _first(folder)
    b.run(daily=True)
    assert b._indices(archive) == [name]
    monkeypatch.setattr(b, "_now", lambda: NOW + timedelta(days=4))
    b.run(daily=True)
    assert len(b._indices(archive)) == 2
    Path(folder).rename(folder + "-moved")
    monkeypatch.setattr(b, "_now", lambda: NOW + timedelta(days=8))
    b.run(daily=True)
    with SessionLocal() as s:
        assert b.status(s)["overdue"] and b.status(s)["error"]
    assert not Path(folder).exists()
    Path(folder + "-moved").rename(folder)
    monkeypatch.setattr(b, "_sync_warning", lambda p: "Paused")
    b.run()
    assert b._config()["error"] == "Paused"
    monkeypatch.setattr(b, "_sync_warning", lambda p: None)
    b.run()
    with SessionLocal() as s:
        assert not b.status(s)["overdue"] and not b.status(s)["error"]


def test_retention_and_unreferenced_blocks_only(tmp_path):
    key = secrets.token_bytes(32)
    for i in range(430):
        at = NOW - timedelta(days=i)
        blob = secrets.token_hex(32) + ".blob"
        (tmp_path / blob).write_bytes(b"")
        name = secrets.token_hex(16) + ".index"
        m = {"day": at.date().isoformat(), "at": at.isoformat(), "tables": {"item": {"blocks": [[blob, 0]]}},
             "version": b.APP_VERSION, "format": 1}
        b._atomic(tmp_path / name, b._seal(key, name, b._json(m)))
    b._prune(tmp_path, key, NOW)
    kept = [b._index(tmp_path, key, n) for n in b._indices(tmp_path)]
    assert len(kept) == 40  # 30 days cover two months, plus the ten months before
    assert {m["day"] for m in kept} >= {(NOW - timedelta(days=i)).date().isoformat() for i in range(30)}
    assert {m["day"][:7] for m in kept} == {f"2026-{i:02}" for i in range(1, 13)}
    assert {p.name for p in tmp_path.glob("*.blob")} == {m["tables"]["item"]["blocks"][0][0] for m in kept}


def test_newer_refused_older_uses_defaults(folder):
    archive, name = _first(folder)
    key = b._unlock(archive, PHRASE)
    m = b._index(archive, key, name)
    m["version"] = "99.0.0"
    b._atomic(archive / name, b._seal(key, name, b._json(m)))
    with pytest.raises(b.BackupError, match="Update first"):
        b.restore(folder, PHRASE, archive.name, name)
    m["version"] = "0.8.0"
    t = m["tables"]["project"]
    t["columns"] = ["id", "name"]
    data = b'[20,"Depot"]\n'
    blob = secrets.token_hex(32) + ".blob"
    t["blocks"] = [[blob, len(data) + 28]]
    b._atomic(archive / blob, b._seal(key, "project/" + blob, data))
    b._atomic(archive / name, b._seal(key, name, b._json(m)))
    b.restore(folder, PHRASE, archive.name, name)
    with SessionLocal() as s:
        assert s.get(Project, 20).kind == "engagement" and s.get(Project, 20).active


def test_local_api_confirmation_and_worker_lock(folder, monkeypatch):
    monkeypatch.setitem(settings.__pydantic_private__, "_subscription", None)
    for attr in (*appconfig.FIELDS, *org.ENV, *["llm_" + k for k in llmconfig.FIELDS]):
        monkeypatch.setattr(settings, attr, getattr(settings, attr))
    monkeypatch.setattr(setup_azure, "clear_local_signin", lambda: None)
    c = TestClient(app, base_url="http://127.0.0.1", headers={"content-type": "application/json"})
    body = {"path": folder, "phrase": PHRASE}
    for headers in ({"origin": "https://kestrel.example"}, {"host": "kestrel.example"}, {"content-type": "text/plain"}):
        assert c.post("/api/backup/check", json=body, headers=headers).status_code == 403
    assert c.post("/api/backup/configure", json={**body, "repeat": "different"}).status_code == 400
    out = c.post("/api/backup/configure", json={**body, "repeat": PHRASE})
    assert out.json()["last"] and PHRASE not in out.text
    info = c.post("/api/backup/list", json=body).json()["copies"][0]
    restore = {**body, **info, "replace": True}
    monkeypatch.setattr(b, "WAIT", 0.05)
    with b.exclusive():
        assert "running" in c.post("/api/backup/restore", json=restore).text
    assert not b.wanted()
    assert c.post("/api/backup/restore", json={**restore, "replace": False}).status_code == 400
    assert c.post("/api/backup/restore", json={**restore, "index": "../key"}).status_code == 400
    out = c.post("/api/backup/restore", json=restore).json()
    assert out["restored"] and [r["step"] for r in out["reconnect"]][0] == "microsoft365"


def test_someone_waiting_goes_before_the_worker(folder):
    archive, _ = _first(folder)
    seen, done = [], threading.Event()

    def person():
        with b.exclusive(wait=True):
            seen.append("person")
        done.set()

    with b.exclusive():  # the worker, collecting
        t = threading.Thread(target=person)
        t.start()
        while not b.wanted():
            time.sleep(0.01)
        with SessionLocal() as s:
            assert b.status(s)["progress"] == "waiting" and not seen
    assert done.wait(5) and seen == ["person"] and not b.wanted()
    t.join()


def test_a_damaged_file_is_written_again_and_an_unreadable_old_index_stops_nothing(folder, monkeypatch):
    archive, name = _first(folder)
    for blob in archive.glob("*.blob"):
        blob.write_bytes(blob.read_bytes()[:-1])
    monkeypatch.setattr(b, "_now", lambda: NOW + timedelta(days=1))
    b.run()
    assert not b._config()["error"]
    new = next(n for n in b._indices(archive) if n != name)
    b.restore(folder, PHRASE, archive.name, new)
    (archive / name).write_bytes(b"cut short")
    blobs = set(archive.glob("*.blob"))
    b._save({**{"path": folder, "id": archive.name, "start": NOW.isoformat()},
             "key": secret.protect(b._unlock(archive, PHRASE).hex())})
    b.run()
    assert not b._config()["error"] and blobs <= set(archive.glob("*.blob"))


def test_a_message_that_looks_like_a_marker_is_kept(folder):
    with SessionLocal.begin() as s:
        for ident, marker in (("one", "plain:"), ("two", "dpapi:")):
            s.add(Item(id=ident, thread_key="two", source="mail", ts=NOW, body=marker + " a note from Kestrel",
                       meta={"token": marker + " a word"}))
    archive, name = _first(folder)
    b.restore(folder, PHRASE, archive.name, name)
    with SessionLocal() as s:
        for ident, marker in (("one", "plain:"), ("two", "dpapi:")):
            assert s.get(Item, ident).body == marker + " a note from Kestrel"
            assert s.get(Item, ident).meta == {"token": marker + " a word"}


def test_a_restored_model_waits_for_its_own_key(folder, monkeypatch):
    monkeypatch.setitem(settings.__pydantic_private__, "_subscription", None)
    for f in llmconfig.FIELDS:
        monkeypatch.setattr(settings, "llm_" + f, getattr(settings, "llm_" + f))
    with SessionLocal.begin() as s:
        llmconfig.save(s, "https://kestrel.example/openai/v1", "example", "", "kestrel-key")
    archive, name = _first(folder)
    b.restore(folder, PHRASE, archive.name, name)
    monkeypatch.setitem(llmconfig.ENV, "api_key", "key-for-another-endpoint")
    with SessionLocal.begin() as s:
        llmconfig.load(s)
        assert settings.llm_base_url == "https://kestrel.example/openai/v1" and not settings.llm_api_key
        assert not settings.llm_enabled and not llmconfig.view(s)["api_key_set"]
        assert llmconfig.save(s, "https://kestrel.example/openai/v1", "example", "", "kestrel-key")["enabled"]


def test_ask_and_restore_never_overlap():
    c = TestClient(app, base_url="http://127.0.0.1")
    ask_api._answering.add(1)
    try:
        with pytest.raises(b.BackupError, match="still answering"), ask_api.paused():
            pass
    finally:
        ask_api._answering.discard(1)
    with ask_api.paused():
        assert c.post("/api/ask/sessions/1/messages", json={"content": "Hello"}).status_code == 409
    assert not ask_api._restoring


def test_large_rows_and_incremental_edit(folder, monkeypatch):
    with SessionLocal.begin() as s:
        s.add(Item(id="one", thread_key="two", source="mail", ts=NOW, body="a" * (b.LIMIT + 500)))
    archive, _ = _first(folder)
    blocks = set(archive.glob("*.blob"))
    monkeypatch.setattr(b, "_now", lambda: NOW + timedelta(minutes=1))
    with SessionLocal.begin() as s:
        s.get(Client, 30).name = "New name"
    b.run()
    assert not b._config()["error"]
    assert len(set(archive.glob("*.blob")) - blocks) == 1
    key = b._unlock(archive, PHRASE)
    b.restore(folder, PHRASE, archive.name, max(b._indices(archive), key=lambda n: b._index(archive, key, n)["at"]))
    with SessionLocal() as s:
        assert len(s.get(Item, "one").body) == b.LIMIT + 500
        assert s.get(Client, 30).name == "New name"


def test_backing_up_again_today_keeps_the_earlier_copy_until_tomorrow(folder, monkeypatch):
    # "Back up now first" before restoring must not remove the backup about to be restored.
    archive, morning = _first(folder)
    monkeypatch.setattr(b, "_now", lambda: NOW + timedelta(hours=2))
    with SessionLocal.begin() as s:
        s.get(Client, 30).name = "Changed by mistake"
    b.run()
    assert morning in b._indices(archive) and len(b._indices(archive)) == 2
    b.restore(folder, PHRASE, archive.name, morning)
    with SessionLocal() as s:
        assert s.get(Client, 30).name == "Kestrel"
    b._save({"path": folder, "id": archive.name, "start": NOW.isoformat(), "key": secret.protect(b._unlock(archive, PHRASE).hex())})
    monkeypatch.setattr(b, "_now", lambda: NOW + timedelta(days=1))
    b.run()
    days = [b._index(archive, b._unlock(archive, PHRASE), n)["day"] for n in b._indices(archive)]
    assert sorted(days) == sorted(set(days)) and len(days) == 2  # yesterday's thinned to its latest
