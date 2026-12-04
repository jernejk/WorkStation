"""Update now, the swapping side: put a downloaded version's files in place of this one's, and back again.

WorkStation (saw/updates.py) downloads a new version's changed files, checks them against its manifest, and stages
complete copies in <data>/updates/<version>/stage, with ready.json listing what changes and what goes. Files can't be
overwritten while WorkStation runs, so Update now stops it (the API, the worker and Postgres), and the launcher:

  1. swap(): moves each file that changes or goes into updates/<version>/backup, then each staged file into place,
     and the new manifest.json. These are renames on the same drive: Windows lets a running exe or a loaded DLL be
     renamed, just not overwritten or deleted. A file Python itself holds open can't be renamed, so release_held()
     lets go of those first. journal.json records each step, so a swap cut short (the power going,
     say) is undone by recover() at the next start.
  2. starts the new version, and waits for its portal to answer with the new version number;
  3. if it doesn't, stops it and rollback() puts every file back, then starts this version again, and result.json
     says what went wrong. WorkStation then offers the installer for that version instead.
The new version, once it's running, writes result.json too, and cleanup() removes the backup and old downloads.

Standard library only: this runs in the launcher, from WorkStation.exe itself.
"""

import gc
import importlib
import json
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

READY = "ready.json"
APPLY = "apply.json"
RESULT = "result.json"
JOURNAL = "journal.json"
MANIFEST = "manifest.json"


class SwapError(Exception):
    pass


def _key(v) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v or "").split("."))
    except ValueError:
        return ()


def _retry(fn, *args, seconds: float = 15):
    """Antivirus and Windows itself hold a just-written or just-stopped file for a moment."""
    until = time.monotonic() + seconds
    while True:
        try:
            return fn(*args)
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.25)


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    _retry(os.replace, src, dst)


def release_held() -> None:
    """Let go of the app's files that Python itself keeps open, so they can be moved.

    importlib.metadata (which libraries use to look up a package's version) keeps every zip on sys.path open in a
    cache, and WorkStation.exe runs from one: _internal/base_library.zip. A loaded DLL or a running exe can be renamed,
    but a file open like this can't, so a version that brings a new Python failed with WinError 32 (G#229). Clearing
    the caches closes it; anything that looks a version up again just reopens it, after the swap.
    """
    importlib.invalidate_caches()  # includes importlib.metadata's FastPath cache on the Pythons that have it
    try:
        from importlib.metadata import FastPath

        FastPath.__new__.cache_clear()
    except (ImportError, AttributeError):
        pass
    gc.collect()


def _safe(rel: str) -> str:
    p = PurePosixPath(rel)
    if not rel or p.is_absolute() or ".." in p.parts or any(c in rel for c in ':\\'):
        raise SwapError(f"won't touch {rel!r}")
    return rel


def requested(updates: Path) -> Path | None:
    """Update now was chosen: the folder of the version to swap in, if it's ready. Asked once: the request is removed."""
    f = updates / APPLY
    try:
        version = json.loads(f.read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    finally:
        f.unlink(missing_ok=True)
    root = updates / str(version)
    return root if (root / READY).is_file() and _key(version) else None


def _journal(root: Path, j: dict) -> None:
    """Record the swap's progress. Written whole and renamed into place, so recover() never reads half a journal.

    The journal is rewritten after every file, and antivirus scans each new copy as it lands: the next rename can
    meet it still open (#149: "Access is denied" on journal.json). So both steps wait it out, as file moves do.
    """
    tmp = root / (JOURNAL + ".tmp")
    _retry(tmp.write_text, json.dumps(j), "utf-8")
    _retry(os.replace, tmp, root / JOURNAL)


def swap(app: Path, root: Path) -> dict:
    """Swap the staged version in. Returns ready.json. On any failure, puts everything back and raises."""
    ready = json.loads((root / READY).read_text(encoding="utf-8"))
    stage, backup = root / "stage", root / "backup"
    changes = [_safe(p) for p in ready["changes"]]
    removed = [_safe(p) for p in ready["removed"]]
    missing = [p for p in changes if not (stage / p).is_file()]
    if missing:
        raise SwapError(f"{len(missing)} of the new files aren't ready ({missing[0]}, …)")
    shutil.rmtree(backup, ignore_errors=True)
    release_held()
    j = {"version": ready["version"], "state": "swapping", "backed_up": [], "placed": []}
    _journal(root, j)
    try:
        for rel in [MANIFEST, *changes, *removed]:
            if (app / rel).is_file():
                _move(app / rel, backup / rel)
                j["backed_up"].append(rel)
                _journal(root, j)
        for rel in changes:
            _move(stage / rel, app / rel)
            j["placed"].append(rel)
            _journal(root, j)
        _retry((app / MANIFEST).write_text, json.dumps(ready["manifest"], separators=(",", ":")), "utf-8")
        j["placed"].append(MANIFEST)
        j["state"] = "swapped"
        _journal(root, j)
    except Exception:
        rollback(app, root, j)  # what's in memory: the journal on disk may be a step behind if writing it failed
        raise
    return ready


def rollback(app: Path, root: Path, j: dict | None = None) -> None:
    """Put this version's files back, from the journal: the new ones out (back to the stage), the old ones in."""
    if j is None:
        try:
            j = json.loads((root / JOURNAL).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
    j = dict(j)
    release_held()
    stage, backup = root / "stage", root / "backup"
    for rel in reversed(j.get("placed") or []):
        if (app / rel).is_file():
            if rel == MANIFEST:
                _retry((app / rel).unlink)
            else:
                _move(app / rel, stage / rel)
    for rel in reversed(j.get("backed_up") or []):
        if (backup / rel).is_file():
            _move(backup / rel, app / rel)
    j.update(state="rolled back", placed=[], backed_up=[])
    _journal(root, j)


def recover(app: Path, updates: Path) -> bool:
    """At start: a swap that was cut short is undone, so this copy is whole again."""
    done = False
    for jf in updates.glob(f"*/{JOURNAL}"):
        try:
            state = json.loads(jf.read_text(encoding="utf-8")).get("state")
        except (OSError, ValueError):
            continue
        if state == "swapping":
            rollback(app, jf.parent)
            done = True
    return done


def write_result(updates: Path, version: str, previous: str, ok: bool | None, error: str | None = None) -> None:
    """ok: True once the new version is running, False if it was put back, None while it's starting."""
    updates.mkdir(parents=True, exist_ok=True)
    _retry((updates / RESULT).write_text, json.dumps({
        "version": version, "from": previous, "ok": ok, "error": error, "at": datetime.now(timezone.utc).isoformat(),
    }), "utf-8")


def read_result(updates: Path) -> dict | None:
    try:
        r = json.loads((updates / RESULT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) else None


def wait_for(check, alive, seconds: float, every: float = 2) -> bool:
    """True once check() is true; False if alive() goes false or the time runs out."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if check():
            return True
        if not alive():
            return False
        time.sleep(every)
    return check()


def cleanup(updates: Path, current: str, seconds: float = 180) -> threading.Thread:
    """Remove the downloads and backups of versions up to this one, in the background: the old version's files stay in
    use until it has exited, so this keeps trying for a few minutes."""

    def run() -> None:
        until = time.monotonic() + seconds
        while True:
            left = [d for d in updates.glob("*") if d.is_dir() and _key(d.name) and _key(d.name) <= _key(current)]
            for d in left:
                shutil.rmtree(d, ignore_errors=True)
            if not any(d.exists() for d in left) or time.monotonic() > until:
                return
            time.sleep(5)

    t = threading.Thread(target=run, name="update-cleanup", daemon=True)
    t.start()
    return t
