"""Updates: whether a newer WorkStation has been released, and Update now.

Once a day (and when asked, from About) WorkStation reads latest.json from the latest release of the GitHub repository
in settings.updates_repo, over plain HTTPS: https://github.com/<repo>/releases/latest/download/latest.json. That's a
download, not GitHub's API, so it has no rate limit (many people behind one office network share an address). The
release workflow writes latest.json: the version, when it was released, the installer, that version's changelog
section, and what Update now needs. Nothing about this copy of WorkStation is sent; GitHub sees an ordinary download.

Update now (the desktop app only): latest.json names the release's manifest.json, every file with its size and SHA-256
(desktop/release.py), and its packs: files.zip, every file once under its SHA-256, and files-from-<previous>.zip, only
what changed since the previous release. WorkStation compares the manifest with its own (manifest.json in the app
folder), downloads the small pack when it's one version behind and the full one otherwise, checks every file it needs
against the manifest, and makes complete copies of the changed files in <data folder>/updates/<version>/stage, listed in
ready.json. Swapping them in needs WorkStation stopped, so that waits for a click, or for a quiet moment
(``auto_update``: at the start after signing in to Windows, or with the PC idle and nothing being collected): the
desktop launcher does it (desktop/swap.py), reopens on the new version, and goes back to this one if the new one
doesn't start, leaving result.json to say what happened. A version released as "full" (a new Postgres, say), a copy
of WorkStation that isn't the desktop app, or anything going wrong here, falls back to the installer.

The manifest is trusted because it comes from the release, over HTTPS; it is not separately signed.
The release workflow signs WorkStation.exe before recording its hash; the updater still checks file hashes, not Authenticode.
latest.json can also name the AI model everyone should use (``ai_model``); saw/model_keeper.py acts on it.
Stored in sync_state "updates".
"""

import hashlib
import json
import logging
import re
import shutil
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import httpx
from sqlalchemy.orm import Session

from . import APP_VERSION
from .config import settings
from .state import get_state, set_state

log = logging.getLogger(__name__)

KEY = "updates"
EVERY = timedelta(hours=24)
RETRY = timedelta(hours=3)  # after a failed check, or while a version's files can't be downloaded yet
MANIFEST = "latest.json"
GITHUB = "https://github.com"
# Station @ Work's installers (before 0.6.0) were StationAtWork-Setup-<version>.exe.
SETUP = re.compile(r"^(?:WorkStation|StationAtWork)-Setup-(\d+(?:\.\d+)*)\.exe$", re.I)
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # latest.json's ai_model: a model name, nothing else
LATEST_FIELDS = ("version", "title", "published", "installer", "notes", "manifest", "manifest_sha256", "full", "packs")
ASSET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")  # a release file's name: nothing that could leave the release

APP_MANIFEST = "manifest.json"  # in the app folder: what this copy has (desktop/build.ps1)
SHA = re.compile(r"^[0-9a-f]{64}$")
READY = "ready.json"
APPLY = "apply.json"  # Update now was chosen: the launcher swaps this version in once WorkStation has stopped
RESULT = "result.json"  # left by the launcher after an update, or after putting the old version back
AUTO_IDLE = timedelta(minutes=15)  # auto_update: the PC idle at least this long
TIMEOUT = httpx.Timeout(30.0, read=120.0)

# Set by the desktop launcher: stops WorkStation so the files can be swapped. None anywhere else (tests, the demo).
RESTART: Callable[[], None] | None = None


class UpdateError(Exception):
    """Update now can't go ahead; the message says why. The installer still works."""


def version_key(v) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v or "").strip().lstrip("vV").split("."))
    except ValueError:
        return ()


def is_newer(candidate, current) -> bool:
    a, b = version_key(candidate), version_key(current)
    return bool(a) and a > b


def releases_url(repo: str | None = None) -> str | None:
    repo = settings.updates_repo if repo is None else repo
    return f"{GITHUB}/{repo}/releases" if repo else None


def asset_url(version: str, name: str, repo: str | None = None) -> str:
    """A file in a version's release. Only release-file names: nothing in latest.json can point anywhere else."""
    if not ASSET.match(name or "") or not version_key(version):
        raise UpdateError(f"latest.json names a file WorkStation won't download: {name!r}.")
    return f"{releases_url(repo)}/download/v{version}/{name}"


def _http() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": f"WorkStation/{APP_VERSION}"})


def fetch(http: httpx.Client, repo: str) -> dict:
    """The latest release's latest.json, as the update check keeps it."""
    r = http.get(f"{GITHUB}/{repo}/releases/latest/download/{MANIFEST}")
    if r.status_code == 404:
        return {"folder_url": releases_url(repo), "latest": None, "ai_model": None}
    r.raise_for_status()
    info = r.json()
    if not isinstance(info, dict) or not version_key(info.get("version")):
        raise ValueError("latest.json isn't one WorkStation can read")
    latest = {k: info.get(k) for k in LATEST_FIELDS}
    latest["installer_url"] = asset_url(latest["version"], latest["installer"], repo) if latest.get("installer") else releases_url(repo)
    return {"folder_url": releases_url(repo), "latest": latest, "ai_model": _model_name(info.get("ai_model"))}


def _model_name(v) -> str | None:
    return v.strip() if isinstance(v, str) and MODEL_NAME.match(v.strip()) else None


def wanted_model(s: Session) -> str | None:
    """The AI model named for everyone (``ai_model`` in latest.json), or None when it isn't set."""
    return _model_name(_current(get_state(s, KEY) or {}).get("ai_model"))


def _current(have: dict) -> dict:
    """The last check, if it was of the repository in settings (one of the old SharePoint folder is checked again)."""
    return have if settings.updates_repo and have.get("source") == settings.updates_repo else {}


def refresh(s: Session, now: datetime | None = None, force: bool = False, http: httpx.Client | None = None) -> dict:
    repo = settings.updates_repo
    if not repo:
        return {}
    now = now or datetime.now(timezone.utc)
    have = _current(get_state(s, KEY) or {})
    wait = RETRY if have.get("error") or _waiting(have) else EVERY
    if not force and have.get("checked_at") and now - datetime.fromisoformat(have["checked_at"]) < wait:
        return {}
    own = http is None
    http = http or _http()
    try:
        out = {**fetch(http, repo), "source": repo, "error": None}
    except (httpx.HTTPError, UpdateError, KeyError, TypeError, ValueError) as e:
        log.warning("update check failed: %s", e)
        out = {**have, "source": repo, "error": str(e)[:300]}
    finally:
        if own:
            http.close()
    out["checked_at"] = now.isoformat()
    set_state(s, KEY, out)
    if not out["error"]:
        get_ready(out)
    return {"update_check": "error" if out["error"] else "ok"}


# ---------------------------------------------------------------- Update now


def app_dir() -> Path | None:
    """The folder this copy of WorkStation runs from, if it's the desktop app (the only one that updates itself)."""
    if settings.app_dir:
        return Path(settings.app_dir)
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else None


def updates_dir() -> Path:
    return Path(settings.updates_dir)


def installed() -> dict | None:
    """This copy's own manifest: every file it has, with its SHA-256."""
    d = app_dir()
    if not d:
        return None
    try:
        m = json.loads((d / APP_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return m if isinstance(m.get("files"), list) else None


def _check(m: dict) -> dict:
    """A release's manifest, checked before anything is downloaded or written because of it."""
    if not isinstance(m, dict) or not version_key(m.get("version")) or not isinstance(m.get("files"), list) or not m["files"]:
        raise UpdateError("The update's manifest isn't one WorkStation can read.")
    seen = set()
    for f in m["files"]:
        path, sha, size = f.get("path"), f.get("sha256"), f.get("size")
        p = PurePosixPath(path) if isinstance(path, str) else None
        if (p is None or not path or p.is_absolute() or ".." in p.parts or any(c in path for c in ':\\') or path.startswith("/")
                or path.lower() in seen):
            raise UpdateError(f"The update's manifest has a file WorkStation won't write: {path!r}.")
        if not isinstance(sha, str) or not SHA.match(sha) or not isinstance(size, int) or size < 0:
            raise UpdateError(f"The update's manifest has no proper SHA-256 or size for {path}.")
        seen.add(path.lower())
    return m


def plan(have: dict, want: dict) -> dict:
    """What changes between two manifests: the files to put in, the ones to take out, and the ones to download (a file
    this copy already has, anywhere, is copied rather than downloaded)."""
    mine = {f["path"]: f["sha256"] for f in have["files"]}
    local = {f["sha256"] for f in have["files"]}
    changes = [f for f in want["files"] if mine.get(f["path"]) != f["sha256"]]
    download = list({f["sha256"]: f for f in changes if f["sha256"] not in local}.values())
    removed = sorted(set(mine) - {f["path"] for f in want["files"]})
    return {"changes": changes, "removed": removed, "download": download, "bytes": sum(f["size"] for f in download)}


def choose_packs(latest: dict) -> list[dict]:
    """The packs to try, in order: the small one when this copy is the version it was made from, then every file."""
    packs = latest.get("packs") if isinstance(latest.get("packs"), dict) else {}
    delta, full = packs.get("delta"), packs.get("full")
    out = [p for p in ((delta if isinstance(delta, dict) and delta.get("from") == APP_VERSION else None), full)
           if isinstance(p, dict) and SHA.match(str(p.get("sha256") or "")) and isinstance(p.get("size"), int)]
    if not out:
        raise UpdateError("This release has no files for Update now. Use the installer.")
    return out


def _get(http: httpx.Client, url: str, dest: Path | None = None, progress: Callable[[int], None] = lambda n: None) -> bytes:
    """One release file: into memory, or streamed to ``dest``."""
    name = url.rsplit("/", 1)[-1]
    try:
        if dest is None:
            r = http.get(url)
            r.raise_for_status()
            return r.content
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".tmp")
        with http.stream("GET", url) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
                    progress(len(chunk))
        tmp.replace(dest)
        return b""
    except httpx.HTTPStatusError as e:
        raise UpdateError(f"Couldn't download {name} from the release ({e.response.status_code}).") from e
    except httpx.HTTPError as e:
        raise UpdateError(f"Couldn't download {name} from the release ({str(e)[:120]}).") from e

def _fits(path: Path, entry: dict) -> bool:
    try:
        return path.stat().st_size == entry["size"] and _sha(path) == entry["sha256"]
    except OSError:
        return False


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    # Antivirus can still have the file open from scanning it (#149): wait it out rather than fail the download.
    until = time.monotonic() + 15
    while True:
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.25)


_job: dict = {"state": "idle", "version": None, "done": 0, "total": 0, "error": None}
_lock = threading.Lock()


def prepare(http: httpx.Client, latest: dict, progress: Callable[[int], None] = lambda n: None,
            on_total: Callable[[int], None] = lambda n: None, repo: str | None = None) -> dict:
    """Download the release's files this copy hasn't got, check them, and make the new version's changed files ready to
    swap in. Returns ready.json's summary. Raises UpdateError."""
    have, app = installed(), app_dir()
    if not have or not app:
        raise UpdateError("This copy of WorkStation can't update itself. Use the installer.")
    version = latest["version"]
    raw = _get(http, asset_url(version, latest.get("manifest") or "", repo))
    if latest.get("manifest_sha256") and hashlib.sha256(raw).hexdigest() != latest["manifest_sha256"]:
        raise UpdateError("The update's manifest isn't the one latest.json names.")
    try:
        want = _check(json.loads(raw))
    except ValueError as e:
        raise UpdateError("The update's manifest isn't one WorkStation can read.") from e
    if want["version"] != version:
        raise UpdateError(f"The manifest is for {want['version']}, not {version}.")
    p = plan(have, want)
    root = updates_dir() / version
    store, stage, zipped = root / "files", root / "stage", root / "pack.zip"

    if p["download"]:
        total = 0
        for pack in choose_packs(latest):
            total += pack["size"]
            on_total(total)
            if not (zipped.is_file() and zipped.stat().st_size == pack["size"] and _sha(zipped) == pack["sha256"]):
                _get(http, asset_url(version, pack["name"], repo), zipped, progress)
            if zipped.stat().st_size != pack["size"] or _sha(zipped) != pack["sha256"]:
                zipped.unlink(missing_ok=True)
                raise UpdateError(f"{pack['name']} didn't match latest.json when it arrived. Nothing was changed.")
            try:
                with zipfile.ZipFile(zipped) as z:
                    names = set(z.namelist())
                    missing = next((e for e in p["download"] if e["sha256"] not in names), None)
                    for e in p["download"] if missing is None else []:
                        data = z.read(e["sha256"])
                        if len(data) != e["size"] or hashlib.sha256(data).hexdigest() != e["sha256"]:
                            raise UpdateError(f"{e['path']} didn't match the manifest when it arrived. Nothing was changed.")
                        _write(store / e["sha256"], data)
            except zipfile.BadZipFile as e:
                zipped.unlink(missing_ok=True)
                raise UpdateError(f"{pack['name']} isn't a zip WorkStation can open.") from e
            if missing is None:
                break
            # A copy whose files differ from the release it says it is (the bridge release was built on another
            # computer) can need one the small pack hasn't got: the full pack has every file.
            zipped.unlink(missing_ok=True)
        else:
            raise UpdateError(f"{pack['name']} hasn't got {missing['path']}. Use the installer.")
    else:
        on_total(0)

    # Complete copies of every changed file, beside the app (the same drive), so the swap is just renames.
    shutil.rmtree(stage, ignore_errors=True)
    mine = {f["sha256"]: f["path"] for f in have["files"]}
    for f in p["changes"]:
        src = store / f["sha256"] if (store / f["sha256"]).exists() else app / mine[f["sha256"]]
        dest = stage / f["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        if not _fits(dest, f):
            raise UpdateError(f"{f['path']} isn't what the manifest says. Nothing was changed.")
    ready = {"version": version, "from": APP_VERSION, "bytes": p["bytes"], "downloaded": len(p["download"]),
             "changes": [f["path"] for f in p["changes"]], "removed": p["removed"], "manifest": want}
    _write(root / READY, json.dumps(ready).encode("utf-8"))
    shutil.rmtree(store, ignore_errors=True)  # staged now; only the stage is needed
    zipped.unlink(missing_ok=True)
    return {k: ready[k] for k in ("version", "bytes", "downloaded")} | {"changes": len(ready["changes"]), "removed": len(ready["removed"])}


def ready(version: str | None) -> dict | None:
    """The version's files are downloaded, checked and ready to swap in."""
    if not version:
        return None
    try:
        r = json.loads((updates_dir() / version / READY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if r.get("version") != version or r.get("from") != APP_VERSION:
        return None  # made for another version of this copy
    return {"version": version, "bytes": r.get("bytes", 0), "downloaded": r.get("downloaded", 0),
            "changes": len(r.get("changes") or []), "removed": len(r.get("removed") or [])}


def result() -> dict | None:
    """What happened at the last Update now, as the launcher left it."""
    try:
        r = json.loads((updates_dir() / RESULT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) else None


TRIES = "tries.json"
MAX_TRIES = 3  # Update now tries for one version when its files were in use, before it's the installer
_BUSY = ("access is denied", "winerror 5]", "winerror 32]", "being used by another process", "permissionerror", "in use")
_DIDNT_START = ("didn't start", "stopped while starting")


def tries(version: str | None) -> int:
    """How many times Update now has been chosen for this version."""
    try:
        return int(json.loads((updates_dir() / TRIES).read_text(encoding="utf-8")).get(str(version), 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def _count_try(version: str) -> None:
    try:
        seen = json.loads((updates_dir() / TRIES).read_text(encoding="utf-8"))
        seen = seen if isinstance(seen, dict) else {}
    except (OSError, ValueError):
        seen = {}
    seen[version] = int(seen.get(version, 0)) + 1
    _write(updates_dir() / TRIES, json.dumps(seen).encode("utf-8"))


def explain(r: dict | None) -> dict | None:
    """A failed Update now in plain words, and whether trying again could help (#149).

    "busy": Windows or antivirus had one of WorkStation's files open. That passes, so wait and try again, up to
    MAX_TRIES, then the installer. "didnt_start": the new version was in place but didn't start; trying again won't
    change that, so the installer. Anything else: one more try, then the installer. The launcher's own message is
    kept as the detail, for reporting.
    """
    if not r or r.get("ok") is not False:
        return None
    detail = str(r.get("error") or "")
    low = detail.lower()
    v, was = r.get("version") or "the new version", r.get("from") or "the version you had"
    n = max(tries(r.get("version")), 1)
    installer = "Use the installer instead: download it from WorkStation's releases page and run it. It updates WorkStation in place and keeps your data and settings."
    if any(k in low for k in _DIDNT_START):
        kind, retry = "didnt_start", False
        message = f"{v} was put in place but didn't start, so WorkStation went back to {was}. {installer}"
    elif any(k in low for k in _BUSY):
        kind, retry = "busy", n < MAX_TRIES
        message = (f"{v} couldn't be installed because Windows or your antivirus was still using one of WorkStation's files. "
                   f"Nothing has changed: you're still on {was}. "
                   + ("Wait a few minutes, then choose Update now again." if retry else
                      f"It's happened {n} times now, so something keeps that file open. {installer}"))
    else:
        kind, retry = "other", n < 2
        message = (f"{v} couldn't be installed, so WorkStation went back to {was}. "
                   + ("Wait a few minutes and choose Update now again. If it happens again, use the installer." if retry else installer))
    return {"kind": kind, "message": message, "retry": retry, "tries": n, "detail": detail}


def self_update(latest: dict | None) -> str | None:
    """Why this version can't be installed with Update now (so it's the installer), or None if it can."""
    if not app_dir() or not installed():
        return "not_desktop"
    if not latest or not is_newer(latest.get("version"), APP_VERSION):
        return "none"
    if latest.get("full"):
        return "full"
    if not latest.get("manifest"):
        return "no_manifest"
    r = result()
    if r and r.get("ok") is False and r.get("version") == latest["version"] and not (explain(r) or {}).get("retry"):
        return "failed"
    return None


def _waiting(u: dict) -> bool:
    """An update is available but not ready yet (its download failed, say): check again sooner."""
    latest = u.get("latest")
    return bool(latest) and self_update(latest) is None and not ready(latest.get("version"))


def get_ready(u: dict | None = None, s: Session | None = None) -> bool:
    """Start downloading the latest version in the background, if Update now can install it and it isn't ready yet."""
    if u is None and s is not None:
        u = _current(get_state(s, KEY) or {})
    latest = (u or {}).get("latest")
    if self_update(latest) or ready(latest["version"]) or not settings.updates_repo:
        return False
    with _lock:
        if _job["state"] == "downloading":
            return False
        _job.update(state="downloading", version=latest["version"], done=0, total=0, error=None)
    threading.Thread(target=_download, args=(dict(latest), settings.updates_repo), name="update-download", daemon=True).start()
    return True


def _download(latest: dict, repo: str) -> None:
    def progress(n: int) -> None:
        with _lock:
            _job["done"] += n

    def total(n: int) -> None:
        with _lock:
            _job["total"] = n

    http = _http()
    try:
        info = prepare(http, latest, progress, total, repo=repo)
        with _lock:
            _job.update(state="ready", done=_job["total"])
        log.info("update %s ready: %s files downloaded, %s changes", info["version"], info["downloaded"], info["changes"])
    except (UpdateError, httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as e:
        log.warning("couldn't get update %s ready: %s", latest.get("version"), e)
        with _lock:
            _job.update(state="error", error=str(e)[:300])
    finally:
        http.close()


def apply(s: Session) -> dict:
    """Update now: ask the launcher to stop WorkStation, swap the ready version in and start it."""
    if RESTART is None:
        raise UpdateError("Only the desktop app updates itself. Use the installer.")
    latest = _current(get_state(s, KEY) or {}).get("latest")
    if self_update(latest) or not ready(latest["version"]):
        raise UpdateError("The update isn't ready yet.")
    version = latest["version"]
    _count_try(version)
    _write(updates_dir() / APPLY, json.dumps({"version": version, "from": APP_VERSION}).encode("utf-8"))
    log.info("Update now: restarting on %s", version)
    threading.Timer(1.0, RESTART).start()  # after this answer has gone back
    return {"version": version}


def auto_enabled(s: Session) -> bool:
    """Whether downloaded versions install by themselves (About → Version and updates; on unless turned off)."""
    from . import appconfig

    return bool(appconfig.effective(s)[0]["auto_update"])


def _collecting(s: Session) -> bool:
    from .models import Run

    return s.query(Run).filter(Run.status.in_(("requested", "running"))).first() is not None


def auto_update(s: Session, idle: timedelta | None = None, starting: bool = False) -> str | None:
    """Install a downloaded version by itself, at a quiet moment, as if Update now had been chosen.

    ``starting``: WorkStation has just started at sign-in and nothing is collecting yet, so now is fine. Otherwise
    only when the PC has been ``idle`` (no keyboard or mouse) for AUTO_IDLE and no collection is running or waiting.
    Never for a version Update now can't install (the installer's then), and never again for a version already tried
    here: if that didn't work, a click (or the installer) decides. Returns the version, or None to wait.
    """
    if RESTART is None or not auto_enabled(s):
        return None
    latest = _current(get_state(s, KEY) or {}).get("latest")
    if self_update(latest) or not ready(latest["version"]) or tries(latest["version"]):
        return None
    if not starting and (idle is None or idle < AUTO_IDLE or _collecting(s)):
        return None
    how = "at start" if starting else f"after {int(idle.total_seconds() // 60)} minutes idle"
    log.info("installing %s by itself (%s)", latest["version"], how)
    return apply(s)["version"]


def summary(s: Session) -> dict:
    u = _current(get_state(s, KEY) or {})
    latest = u.get("latest")
    why_not = self_update(latest)
    with _lock:
        job = dict(_job) if latest and _job["version"] == latest.get("version") else None
    return {
        "current": APP_VERSION,
        "enabled": bool(settings.updates_repo),
        # Where releases are: the installer, the changelog and every earlier version.
        "folder_url": u.get("folder_url") or releases_url(),
        "checked_at": u.get("checked_at"),
        "error": u.get("error"),
        "latest": latest,
        "available": bool(latest and is_newer(latest.get("version"), APP_VERSION)),
        # Update now: None if it can install the latest version, else why not (then it's the installer).
        "update_now": why_not,
        "download": job,
        "ready": ready(latest.get("version")) if latest and not why_not else None,
        "result": result(),
        # The last Update now failed: what to tell the person, and whether Update now is worth trying again.
        "failure": explain(r) if (r := result()) and latest and r.get("version") == latest.get("version") else None,
        # Downloaded versions install by themselves at a quiet moment (auto_update).
        "auto": auto_enabled(s),
    }
