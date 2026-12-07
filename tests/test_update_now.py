"""Update now, end to end on disk: a build's manifest, packing it for a release, getting a version ready, swapping it in and out.

Two builds of a small "app" are packed into releases (desktop/release.py), an installed copy of the first gets the
second ready from a fake github.com (saw/updates.py), and the launcher's swap (desktop/swap.py) puts it in place and back.
"""

import json
import os
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-update-now-test.db")

from saw import updates  # noqa: E402
from saw.config import settings  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "desktop"))
import release  # noqa: E402
import swap  # noqa: E402

REPO = "example-owner/WorkStation"
DOWNLOAD = f"https://github.com/{REPO}/releases/download/"
BIG = bytes(range(256)) * 40


def build(root: Path, version: str, files: dict[str, bytes]) -> Path:
    app = root / version
    for rel, data in files.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(data)
    (app / "install.ps1").write_text("not installed")
    (app / "_internal" / "saw" / "__pycache__").mkdir(parents=True, exist_ok=True)
    (app / "_internal" / "saw" / "__pycache__" / "x.pyc").write_bytes(b"left by Python")
    (app / release.MANIFEST).write_text(json.dumps(release.manifest(app, version)))
    return app


A = {"WorkStation.exe": b"exe 1", "version.txt": b"0.6.0", "_internal/saw/updates.py": b"print('a')",
     "_internal/saw/gone.py": b"old", "_internal/frontend/dist/index.html": b"<html>a</html>", "pgsql/bin/postgres.exe": BIG,
     "_internal/copy-me.dat": b"same bytes"}
B = {"WorkStation.exe": b"exe 1", "version.txt": b"0.6.1", "_internal/saw/updates.py": b"print('b')",
     "_internal/saw/new.py": b"new", "_internal/frontend/dist/index.html": b"<html>b</html>", "pgsql/bin/postgres.exe": BIG[::-1],
     "_internal/copy-me.dat": b"same bytes", "_internal/moved.dat": b"same bytes"}
NEW = [b"0.6.1", b"print('b')", b"new", b"<html>b</html>", BIG[::-1]]  # what 0.6.1 has that 0.6.0 hasn't


class GitHub:
    """Just enough of github.com: each release's files, from a local folder per version."""

    def __init__(self, releases: Path):
        self.releases, self.gets = releases, []

    def client(self) -> httpx.Client:
        def handle(req: httpx.Request) -> httpx.Response:
            url = str(req.url)
            assert url.startswith(DOWNLOAD)
            tag, name = url.removeprefix(DOWNLOAD).split("/", 1)
            f = self.releases / tag.removeprefix("v") / name
            self.gets.append(name)
            return httpx.Response(200, content=f.read_bytes()) if f.is_file() else httpx.Response(404, text="Not Found")

        return httpx.Client(transport=httpx.MockTransport(handle))

    def __call__(self):  # stands in for updates._http, which the background download calls
        return self.client()


@pytest.fixture()
def world(tmp_path, monkeypatch):
    rel = tmp_path / "releases"
    a, b = build(tmp_path / "builds", "0.6.0", A), build(tmp_path / "builds", "0.6.1", B)
    first = release.pack(a, rel / "0.6.0")
    second = release.pack(b, rel / "0.6.1", json.loads((a / release.MANIFEST).read_text()))
    installed = tmp_path / "Programs" / "WorkStation"
    installed.mkdir(parents=True)
    for p in a.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            (installed / p.relative_to(a)).parent.mkdir(parents=True, exist_ok=True)
            (installed / p.relative_to(a)).write_bytes(p.read_bytes())
    monkeypatch.setattr(settings, "app_dir", str(installed))
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path / "data" / "updates"))
    monkeypatch.setattr(settings, "updates_repo", REPO)
    monkeypatch.setattr(updates, "APP_VERSION", "0.6.0")
    latest = {"version": "0.6.1", "installer": "WorkStation-Setup-0.6.1.exe", "full": False, **second}
    return {"releases": rel, "a": a, "b": b, "app": installed, "first": first, "second": second, "latest": latest,
            "updates": tmp_path / "data" / "updates", "gh": GitHub(rel)}


def get_ready(world, latest=None, progress=lambda n: None):
    return updates.prepare(world["gh"].client(), latest or world["latest"], progress, repo=REPO)


def files_of(app: Path) -> dict[str, bytes]:
    return {p.relative_to(app).as_posix(): p.read_bytes() for p in app.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.name not in ("install.ps1", release.MANIFEST)}


def test_the_manifest_lists_every_installed_file_once():
    m = release.manifest(Path(__file__).resolve().parent.parent / "desktop", "1.0")
    paths = [f["path"] for f in m["files"]]
    assert "swap.py" in paths and "release.py" in paths and len(paths) == len(set(paths))


def test_a_release_packs_every_file_once_and_the_changes_on_their_own(world):
    full = zipfile.ZipFile(world["releases"] / "0.6.1" / release.FULL)
    # copy-me and moved are the same bytes: stored once.
    assert len(full.namelist()) == len(B) - 1 and all(len(n) == 64 for n in full.namelist())
    delta = world["second"]["packs"]["delta"]
    assert delta["from"] == "0.6.0" and delta["name"] == "files-from-0.6.0.zip"
    with zipfile.ZipFile(world["releases"] / "0.6.1" / delta["name"]) as z:
        assert sorted(z.read(n) for n in z.namelist()) == sorted(NEW)
    assert "delta" not in world["first"]["packs"]  # the first release has nothing to be smaller than
    # The same build packs to the same bytes, so a release can be made again without every copy noticing.
    again = release.pack(world["b"], world["releases"] / "again", json.loads((world["a"] / release.MANIFEST).read_text()))
    assert again["packs"]["full"]["sha256"] == world["second"]["packs"]["full"]["sha256"]


def test_a_build_changed_after_its_manifest_is_refused(world, tmp_path):
    (world["b"] / "_internal" / "saw" / "new.py").write_bytes(b"edited")
    with pytest.raises(SystemExit, match="changed since the manifest"):
        release.pack(world["b"], tmp_path / "elsewhere")


def test_one_version_behind_downloads_only_the_changes(world):
    seen = []
    info = get_ready(world, progress=seen.append)
    # The exe and copy-me are unchanged; moved.dat is copy-me's bytes under a new name, copied here, not downloaded.
    assert info["changes"] == 6 and info["removed"] == 1 and info["downloaded"] == 5
    assert world["gh"].gets == [release.MANIFEST, "files-from-0.6.0.zip"]
    assert sum(seen) == world["second"]["packs"]["delta"]["size"]
    assert updates.ready("0.6.1")["changes"] == 6 and updates.ready("0.6.0") is None
    root = world["updates"] / "0.6.1"
    assert not (root / "files").exists() and not (root / "pack.zip").exists()  # staged; the downloads aren't kept


def test_further_behind_downloads_every_file(world, monkeypatch):
    monkeypatch.setattr(updates, "APP_VERSION", "0.5.9")  # same files as 0.6.0, but not the version the small pack is from
    info = get_ready(world)
    assert info["downloaded"] == 5 and world["gh"].gets == [release.MANIFEST, release.FULL]


def test_nothing_to_download_downloads_nothing(world):
    same = release.pack(world["a"], world["releases"] / "0.6.2", None)
    latest = {**world["latest"], "version": "0.6.2", **same}
    m = json.loads((world["releases"] / "0.6.2" / release.MANIFEST).read_text())
    m["version"] = "0.6.2"
    (world["releases"] / "0.6.2" / release.MANIFEST).write_text(json.dumps(m, separators=(",", ":")))
    latest["manifest_sha256"] = release.sha256(world["releases"] / "0.6.2" / release.MANIFEST)
    assert get_ready(world, latest)["downloaded"] == 0 and world["gh"].gets == [release.MANIFEST]
def test_swap_in_then_back(world):
    get_ready(world)
    root = world["updates"] / "0.6.1"
    before = files_of(world["app"])
    swap.swap(world["app"], root)
    assert files_of(world["app"]) == files_of(world["b"])  # exactly the new build: gone.py gone, new.py in
    assert json.loads((world["app"] / "manifest.json").read_text())["version"] == "0.6.1"
    swap.rollback(world["app"], root)
    assert files_of(world["app"]) == before
    assert json.loads((world["app"] / "manifest.json").read_text())["version"] == "0.6.0"
    swap.swap(world["app"], root)  # the stage is whole again after a rollback
    assert files_of(world["app"]) == files_of(world["b"])


def test_a_swap_cut_short_is_undone_at_the_next_start(world, monkeypatch):
    get_ready(world)
    root = world["updates"] / "0.6.1"
    before = files_of(world["app"])
    real, n = swap._move, {"moves": 0}

    def power_cut(src, dst):
        n["moves"] += 1
        if n["moves"] == 5:
            raise KeyboardInterrupt  # not an error swap() handles: as if the process died here
        real(src, dst)

    monkeypatch.setattr(swap, "_move", power_cut)
    with pytest.raises(KeyboardInterrupt):
        swap.swap(world["app"], root)
    monkeypatch.setattr(swap, "_move", real)
    assert files_of(world["app"]) != before
    assert swap.recover(world["app"], world["updates"]) is True
    assert files_of(world["app"]) == before and swap.recover(world["app"], world["updates"]) is False


def test_a_failed_swap_puts_everything_back(world, monkeypatch):
    get_ready(world)
    before = files_of(world["app"])
    real, n = swap._move, {"moves": 0}

    def locked(src, dst):
        n["moves"] += 1
        if n["moves"] == 7:
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(swap, "_move", locked)
    with pytest.raises(PermissionError):
        swap.swap(world["app"], world["updates"] / "0.6.1")
    assert files_of(world["app"]) == before


@pytest.mark.skipif(sys.platform != "win32", reason="Windows won't rename a file that's open; elsewhere it always can")
def test_a_zip_python_holds_open_is_let_go_of_and_swapped(tmp_path):
    """G#229: WorkStation.exe runs from _internal/base_library.zip, and importlib.metadata keeps every zip on sys.path
    open, so a version with a new Python couldn't move it ('[WinError 32] … being used by another process')."""
    import importlib.metadata as md

    app, root = tmp_path / "app", tmp_path / "updates" / "9.9.9"
    (app / "_internal").mkdir(parents=True)
    (root / "stage" / "_internal").mkdir(parents=True)
    held = app / "_internal" / "base_library.zip"
    with zipfile.ZipFile(held, "w") as z:
        z.writestr("held_probe_mod.py", "X = 1\n")
    with zipfile.ZipFile(root / "stage" / "_internal" / "base_library.zip", "w") as z:
        z.writestr("held_probe_mod.py", "X = 2\n")
    (app / release.MANIFEST).write_text("{}")
    (root / swap.READY).write_text(json.dumps({"version": "9.9.9", "changes": ["_internal/base_library.zip"],
                                               "removed": [], "manifest": {"version": "9.9.9", "files": []}}))
    sys.path.insert(0, str(held))
    try:
        with pytest.raises(md.PackageNotFoundError):
            md.version("not-a-package-workstation-has")  # importlib.metadata now holds the zip open
        with pytest.raises(PermissionError):
            os.replace(held, tmp_path / "moved.zip")  # as Update now found it
        swap.swap(app, root)
        with zipfile.ZipFile(held) as z:
            assert z.read("held_probe_mod.py") == b"X = 2\n"
    finally:
        sys.path.remove(str(held))
        swap.release_held()


def _repack(world, name: str, change) -> None:
    """Rewrite one of 0.6.1's packs, its members changed by ``change(sha, data)``, keeping latest.json in step."""
    path = world["releases"] / "0.6.1" / name
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(path, "w") as z:
        for n, data in members.items():
            if (data := change(n, data)) is not None:
                z.writestr(n, data)
    kind = "delta" if name.startswith("files-from") else "full"
    world["latest"]["packs"][kind].update(size=path.stat().st_size, sha256=release.sha256(path))


def test_a_file_that_doesnt_match_is_refused_and_nothing_changes(world):
    victim = next(f for f in json.loads((world["b"] / release.MANIFEST).read_text())["files"] if f["path"].endswith("new.py"))
    _repack(world, "files-from-0.6.0.zip", lambda n, d: b"tampered" if n == victim["sha256"] else d)
    before = files_of(world["app"])
    with pytest.raises(updates.UpdateError, match="didn't match the manifest"):
        get_ready(world)
    assert updates.ready("0.6.1") is None and files_of(world["app"]) == before


def test_a_pack_that_isnt_the_one_named_is_refused(world):
    latest = json.loads(json.dumps(world["latest"]))
    latest["packs"]["delta"]["sha256"] = "0" * 64
    with pytest.raises(updates.UpdateError, match="didn't match latest.json"):
        get_ready(world, latest)
    assert not (world["updates"] / "0.6.1" / "pack.zip").exists()  # not kept: downloaded again next time


def test_a_small_pack_missing_a_file_falls_back_to_the_full_one(world):
    # A copy built apart from the release it says it is (the bridge release) can need a file the small pack hasn't got.
    victim = next(f for f in json.loads((world["b"] / release.MANIFEST).read_text())["files"] if f["path"].endswith("new.py"))
    _repack(world, "files-from-0.6.0.zip", lambda n, d: None if n == victim["sha256"] else d)
    totals = []
    info = updates.prepare(world["gh"].client(), world["latest"], on_total=totals.append, repo=REPO)
    assert info["downloaded"] == 5
    assert world["gh"].gets == [release.MANIFEST, "files-from-0.6.0.zip", release.FULL]
    packs = world["latest"]["packs"]
    assert totals == [packs["delta"]["size"], packs["delta"]["size"] + packs["full"]["size"]]


def test_a_full_pack_missing_a_file_says_use_the_installer(world, monkeypatch):
    monkeypatch.setattr(updates, "APP_VERSION", "0.5.9")
    victim = next(f for f in json.loads((world["b"] / release.MANIFEST).read_text())["files"] if f["path"].endswith("new.py"))
    _repack(world, release.FULL, lambda n, d: None if n == victim["sha256"] else d)
    with pytest.raises(updates.UpdateError, match="files.zip hasn't got _internal/saw/new.py"):
        get_ready(world)


def test_a_manifest_that_isnt_the_one_named_is_refused(world):
    with pytest.raises(updates.UpdateError, match="isn't the one latest.json names"):
        get_ready(world, {**world["latest"], "manifest_sha256": "0" * 64})


def test_a_release_file_thats_not_there_says_so(world):
    (world["releases"] / "0.6.1" / "files-from-0.6.0.zip").unlink()
    with pytest.raises(updates.UpdateError, match=r"Couldn't download files-from-0.6.0.zip from the release \(404\)"):
        get_ready(world)


def test_a_release_without_packs_is_the_installers(world):
    with pytest.raises(updates.UpdateError, match="no files for Update now"):
        get_ready(world, {**world["latest"], "packs": None})

@pytest.mark.parametrize("path", ["../evil.dll", "C:/Windows/evil.dll", "/etc/x", "a\\..\\b", "x/../../y", ""])
def test_a_manifest_cant_write_outside_the_app(path):
    m = {"version": "0.6.1", "files": [{"path": path, "size": 1, "sha256": "a" * 64}]}
    with pytest.raises(updates.UpdateError, match="won't write"):
        updates._check(m)


def test_apply_request_is_read_once(world):
    get_ready(world)
    (world["updates"] / swap.APPLY).write_text(json.dumps({"version": "0.6.1"}))
    assert swap.requested(world["updates"]) == world["updates"] / "0.6.1"
    assert swap.requested(world["updates"]) is None
    (world["updates"] / swap.APPLY).write_text(json.dumps({"version": "9.9.9"}))  # nothing ready for it
    assert swap.requested(world["updates"]) is None


def test_cleanup_removes_versions_up_to_this_one(world):
    for v in ("0.5.9", "0.6.0", "0.6.1", "0.7.0"):
        (world["updates"] / v / "backup").mkdir(parents=True)
    swap.cleanup(world["updates"], "0.6.1", seconds=1).join(5)
    assert sorted(p.name for p in world["updates"].iterdir() if p.is_dir()) == ["0.7.0"]


# ---------------------------------------------------------------- with WorkStation's database: the check, status, apply

from datetime import datetime, timedelta, timezone  # noqa: E402
import time  # noqa: E402

from saw import appconfig  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Run  # noqa: E402
from saw.state import set_state  # noqa: E402


@pytest.fixture()
def s(world, monkeypatch):
    monkeypatch.setattr(updates, "_job", {"state": "idle", "version": None, "done": 0, "total": 0, "error": None})
    monkeypatch.setattr(updates, "_http", world["gh"])  # the background download makes its own client
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, updates.KEY, {"latest": world["latest"], "source": REPO, "checked_at": datetime.now(timezone.utc).isoformat()})
        session.commit()
        yield session


def wait_until(fn, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if fn():
            return True
        time.sleep(0.05)
    return False


def test_a_new_version_gets_ready_in_the_background(world, s):
    out = updates.summary(s)
    assert out["available"] and out["update_now"] is None and out["ready"] is None
    assert out["folder_url"] == f"https://github.com/{REPO}/releases"
    assert updates.get_ready(s=s) is True and updates.get_ready(s=s) is False  # one download at a time
    assert wait_until(lambda: updates.summary(s)["download"]["state"] == "ready")
    out = updates.summary(s)
    pack = world["second"]["packs"]["delta"]["size"]
    assert out["ready"]["version"] == "0.6.1" and out["download"]["done"] == out["download"]["total"] == pack
    assert updates.get_ready(s=s) is False  # already ready


def test_download_errors_are_kept_for_the_page(world, s):
    (world["releases"] / "0.6.1" / "files-from-0.6.0.zip").unlink()
    updates.get_ready(s=s)
    assert wait_until(lambda: updates.summary(s)["download"]["state"] == "error")
    assert "404" in updates.summary(s)["download"]["error"]

@pytest.mark.parametrize("change,why", [
    ({"full": True}, "full"), ({"manifest": None}, "no_manifest"), ({"version": "0.6.0"}, "none"),
])
def test_when_its_the_installer(world, s, change, why):
    set_state(s, updates.KEY, {"latest": {**world["latest"], **change}, "source": REPO})
    assert updates.summary(s)["update_now"] == why and updates.get_ready(s=s) is False


def test_not_the_desktop_app_means_the_installer(world, s, monkeypatch):
    monkeypatch.setattr(settings, "app_dir", "")
    assert updates.summary(s)["update_now"] == "not_desktop"


def test_a_version_that_didnt_start_is_left_to_the_installer(world, s):
    swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=False, error="Update now couldn't install 0.6.1: it stopped while starting.")
    out = updates.summary(s)
    assert out["update_now"] == "failed" and "stopped while starting" in out["result"]["error"]
    swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=None)  # still starting: not a failure
    assert updates.summary(s)["update_now"] is None


def test_update_now_asks_the_launcher_to_restart(world, s, monkeypatch):
    with pytest.raises(updates.UpdateError, match="Only the desktop app"):
        updates.apply(s)
    restarted = []
    monkeypatch.setattr(updates, "RESTART", lambda: restarted.append(True))
    with pytest.raises(updates.UpdateError, match="isn't ready"):
        updates.apply(s)
    get_ready(world)
    assert updates.apply(s) == {"version": "0.6.1"}
    assert swap.requested(world["updates"]) == world["updates"] / "0.6.1"
    assert wait_until(lambda: restarted == [True], 5)


AWAY = timedelta(minutes=16)


@pytest.fixture()
def downloaded(world, s, monkeypatch):
    """0.6.1 downloaded and ready, in the desktop app; the restarts Update now asks for are counted."""
    for f in appconfig.FIELDS:  # appconfig.save puts the saved values on settings: put them back afterwards
        monkeypatch.setattr(settings, f, getattr(settings, f))
    restarted = []
    monkeypatch.setattr(updates, "RESTART", lambda: restarted.append(True))
    get_ready(world)
    return restarted


def test_a_downloaded_version_installs_by_itself_when_workstation_starts(world, s, downloaded):
    assert updates.summary(s)["auto"] is True  # on unless it's turned off
    assert updates.auto_update(s, starting=True) == "0.6.1"
    assert swap.requested(world["updates"]) == world["updates"] / "0.6.1"
    assert wait_until(lambda: downloaded == [True], 5)
    assert updates.tries("0.6.1") == 1  # counted as a try, like a click


def test_or_once_the_pc_has_been_left_alone_and_nothing_is_being_collected(world, s, downloaded):
    assert updates.auto_update(s, idle=None) is None  # Windows didn't say
    assert updates.auto_update(s, idle=timedelta(minutes=14)) is None
    s.add(Run(trigger="schedule", status="running"))
    s.commit()
    assert updates.auto_update(s, idle=AWAY) is None
    s.query(Run).update({"status": "requested"})
    s.commit()
    assert updates.auto_update(s, idle=AWAY) is None  # about to collect
    s.query(Run).update({"status": "ok"})
    s.commit()
    assert updates.auto_update(s, idle=AWAY) == "0.6.1"


def test_not_when_its_turned_off(world, s, downloaded):
    view = appconfig.save(s, auto_update=False)
    assert view["auto_update"] is False and updates.summary(s)["auto"] is False
    assert updates.auto_update(s, starting=True) is None and updates.auto_update(s, idle=AWAY) is None
    appconfig.save(s, auto_update=True)
    assert updates.auto_update(s, idle=AWAY) == "0.6.1"


def test_a_version_tried_before_waits_for_a_click(world, s, downloaded):
    updates.apply(s)  # Update now was chosen for 0.6.1, and this is still 0.6.0
    assert updates.auto_update(s, starting=True) is None and updates.auto_update(s, idle=AWAY) is None


def test_only_what_update_now_could_install(world, s, monkeypatch):
    monkeypatch.setattr(updates, "RESTART", lambda: None)
    assert updates.auto_update(s, starting=True) is None  # not downloaded yet
    get_ready(world)
    set_state(s, updates.KEY, {"latest": {**world["latest"], "full": True}, "source": REPO})
    assert updates.auto_update(s, starting=True) is None  # the installer's
    set_state(s, updates.KEY, {"latest": world["latest"], "source": REPO})
    monkeypatch.setattr(updates, "RESTART", None)  # not the desktop app
    assert updates.auto_update(s, starting=True) is None


def test_a_journal_held_by_antivirus_doesnt_stop_the_swap(world, monkeypatch):
    # #149: "[WinError 5] Access is denied: ...journal.json.tmp -> ...journal.json". Antivirus scanning the journal
    # just written holds it for a moment; the swap waits instead of giving up.
    get_ready(world)
    real_replace, refused = os.replace, {"n": 0}

    def scanning(src, dst):
        if str(dst).endswith(swap.JOURNAL) and refused["n"] < 3:
            refused["n"] += 1
            raise PermissionError(5, "Access is denied", str(src))
        return real_replace(src, dst)

    monkeypatch.setattr(swap.os, "replace", scanning)
    monkeypatch.setattr(swap.time, "sleep", lambda s: None)
    swap.swap(world["app"], world["updates"] / "0.6.1")
    assert refused["n"] == 3
    assert files_of(world["app"]) == files_of(world["b"])
    assert json.loads((world["updates"] / "0.6.1" / swap.JOURNAL).read_text())["state"] == "swapped"


def test_a_journal_that_stays_locked_still_puts_everything_back(world, monkeypatch):
    get_ready(world)
    before = files_of(world["app"])
    real_replace, clock = os.replace, {"t": 0.0}
    calls = {"n": 0}

    def locked_after_a_while(src, dst):
        calls["n"] += 1
        if str(dst).endswith(swap.JOURNAL) and 4 <= calls["n"] <= 6:
            clock["t"] += 20  # past the wait: this one stays locked
            raise PermissionError(5, "Access is denied", str(src))
        return real_replace(src, dst)

    monkeypatch.setattr(swap.os, "replace", locked_after_a_while)
    monkeypatch.setattr(swap.time, "sleep", lambda s: None)
    monkeypatch.setattr(swap.time, "monotonic", lambda: clock["t"])
    with pytest.raises(PermissionError):
        swap.swap(world["app"], world["updates"] / "0.6.1")
    assert files_of(world["app"]) == before


BUSY = ("Update now couldn't install 0.6.1: its files couldn't be put in place ([WinError 5] Access is denied: "
        "'C:\\Users\\x\\AppData\\Local\\WorkStation\\app\\updates\\0.6.1\\journal.json.tmp' -> '...journal.json'). "
        "WorkStation went back to 0.6.0.")


def test_files_in_use_says_wait_and_try_again_then_the_installer(world, s, monkeypatch):
    # #149 follow-up: a plain message, Update now offered again, and the installer after three goes.
    monkeypatch.setattr(updates, "RESTART", lambda: None)
    get_ready(world)
    for n in (1, 2):
        updates.apply(s)
        swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=False, error=BUSY)
        out = updates.summary(s)
        f = out["failure"]
        assert f["kind"] == "busy" and f["retry"] is True and f["tries"] == n
        assert "antivirus" in f["message"] and "still on 0.6.0" in f["message"] and "choose Update now again" in f["message"]
        assert "WinError" not in f["message"] and "WinError 5" in f["detail"]
        assert out["update_now"] is None and out["ready"]["version"] == "0.6.1"  # still downloaded: no need to get it again
    updates.apply(s)
    swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=False, error=BUSY)
    out = updates.summary(s)
    assert out["update_now"] == "failed" and out["failure"]["retry"] is False
    assert "3 times" in out["failure"]["message"] and "installer" in out["failure"]["message"]


def test_a_version_that_didnt_start_goes_straight_to_the_installer(world, s):
    swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=False,
                      error="Update now couldn't install 0.6.1: it didn't start within 4 minutes. WorkStation went back to 0.6.0.")
    f = updates.summary(s)["failure"]
    assert f["kind"] == "didnt_start" and f["retry"] is False and "installer" in f["message"]


def test_anything_else_gets_one_more_try(world, s):
    swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=False, error="Update now couldn't install 0.6.1: something odd.")
    out = updates.summary(s)
    assert out["failure"]["kind"] == "other" and out["failure"]["retry"] is True and out["update_now"] is None
    (world["updates"] / updates.TRIES).write_text('{"0.6.1": 2}')
    out = updates.summary(s)
    assert out["failure"]["retry"] is False and out["update_now"] == "failed"


def test_an_older_versions_failure_isnt_shown(world, s):
    swap.write_result(world["updates"], "0.5.9", "0.5.8", ok=False, error=BUSY)
    out = updates.summary(s)
    assert out["failure"] is None and out["update_now"] is None
    swap.write_result(world["updates"], "0.6.1", "0.6.0", ok=None)  # still starting: not a failure
    assert updates.summary(s)["failure"] is None


def test_installation_identity_survives_app_file_swap_and_rollback(world, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from saw import telemetry
    from saw.models import SyncState

    monkeypatch.setattr(settings, "telemetry", True)
    data = world["updates"].parent
    data.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{data / 'installation.db'}"

    def saved_identity():
        db = create_engine(url)
        try:
            SyncState.__table__.create(db, checkfirst=True)
            with Session(db) as session:
                return telemetry.installation_id(session)
        finally:
            db.dispose()

    original = saved_identity()
    get_ready(world)
    root = world["updates"] / "0.6.1"
    swap.swap(world["app"], root)
    assert files_of(world["app"]) == files_of(world["b"])
    assert saved_identity() == original
    swap.rollback(world["app"], root)
    assert saved_identity() == original
