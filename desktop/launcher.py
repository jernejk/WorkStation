"""WorkStation as a desktop app: bundled Postgres, the API and the worker in one process, in the tray.

On start it:
  1. creates (first run) and starts its own Postgres from the bundled binaries, on 127.0.0.1 only,
     with its data in %LOCALAPPDATA%\\WorkStation\\app\\pgdata;
  2. points WorkStation at it, then serves the portal (API + built frontend) and runs the worker,
     both in this process;
  3. opens the portal in an Edge app window (not with --background, which is how it starts at sign-in)
     and sits in the tray: Open, Collect now, Start when I sign in, Open app folder, Quit. From the tray it shows a
     Windows notification when a reminder I set falls due (saw/schedule.py), window open or closed;
  4. on Quit, stops the API, then Postgres. Closing the window leaves it running.

A newer version that's been downloaded installs itself at a quiet moment (saw/updates.py auto_update): straight
away when it starts at sign-in, before the worker, or once the PC has been idle a while with nothing being collected.
It's Update now's restart either way (hand_over).

Only one copy runs per app folder; starting it again just opens the window. `WorkStation.exe --quit`
asks a running copy to stop. Settings come from .env in the app folder. Override
the app folder with SAW_HOME, the portal port with SAW_PORT and the database port with SAW_PG_PORT (otherwise
15440, or the next free one, remembered in pg.port); SAW_NO_TRAY=1 runs without the tray (stop it with Ctrl+C).
"""

import atexit
import ctypes
import json
import logging
import logging.handlers
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import timedelta
from pathlib import Path

import swap
import winapp

FROZEN = getattr(sys, "frozen", False)
BUNDLE = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent  # type: ignore[attr-defined]
APP = Path(sys.executable).parent  # the app folder, when FROZEN: what Update now swaps files in
LOCAL = Path(os.environ["LOCALAPPDATA"])
OLD_ROOT = LOCAL / "StationAtWork"  # the data folder before Station @ Work was renamed WorkStation (0.6.0)
NEW_ROOT = LOCAL / "WorkStation"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _merge(old: Path, new: Path) -> None:
    """Move everything in old into new, keeping what new already has."""
    new.mkdir(parents=True, exist_ok=True)
    for child in list(old.iterdir()):
        target = new / child.name
        if not target.exists():
            os.rename(child, target)
        elif child.is_dir() and target.is_dir() and not child.is_symlink():
            _merge(child, target)


def _remove_empty(folder: Path) -> None:
    for p in sorted(folder.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        if p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    if folder.exists() and not any(folder.iterdir()):
        folder.rmdir()


def _is_junction(p: Path) -> bool:
    try:
        return p.is_junction()
    except (AttributeError, OSError):
        return False


def close_window(profile: Path) -> bool:
    """Close the app window that uses this Edge profile. Station @ Work's stays open after its installer quits the
    app, and holds files in the data folder, which then can't be moved."""
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like $env:SAW_WINDOW "
          "-and $_.CommandLine -notlike '*--type=*' } | ForEach-Object ProcessId")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                             timeout=30, creationflags=NO_WINDOW, env={**os.environ, "SAW_WINDOW": f"*--user-data-dir={profile}*"})
    except (OSError, subprocess.SubprocessError):
        return False
    pids = [p for p in out.stdout.split() if p.isdigit()]
    for pid in pids:
        subprocess.run(["taskkill", "/T", "/F", "/PID", pid], capture_output=True, creationflags=NO_WINDOW)
    if pids:
        time.sleep(3)  # for Edge's helper processes to go too
    return bool(pids)


def move_data(old: Path = OLD_ROOT, new: Path = NEW_ROOT, tries: int = 10) -> tuple[Path, str | None]:
    """0.6.0 renamed the app: move its data folder to the new name once, and leave a link at the old one, where Edge
    loads the extension from. If it can't move yet (the old Edge window still open, say), it's used where it is and
    moved at a later start. Returns the folder to use, and what happened, for the log."""
    if not old.exists() or _is_junction(old):
        return new, None
    for attempt in range(tries):
        try:
            if new.exists():
                _merge(old, new)  # only if something (an installer's note) created the new folder first
                _remove_empty(old)
            else:
                os.rename(old, new)
            break
        except OSError as e:
            err = e
            if attempt == 0 and close_window(old / "app" / "window"):
                continue
            time.sleep(1)
    else:
        return old, f"couldn't move {old} to {new} yet ({err}); using it where it is"
    note = ""
    if old.exists():  # files that were in both: kept, out of the way, so the link can go where the old folder was
        leftover = old.with_name(f"{old.name}.leftover")
        try:
            os.rename(old, leftover)
            note = f"; files that were in both are in {leftover}"
        except OSError as e:
            return new, f"moved {old} to {new}; files that were in both were left in the old folder ({e})"
    link = subprocess.run(["cmd", "/c", "mklink", "/J", str(old), str(new)], capture_output=True, creationflags=NO_WINDOW)
    return new, f"moved {old} to {new}{note}" + ("" if link.returncode == 0 else ", but couldn't leave a link at the old path")


if os.environ.get("SAW_HOME"):
    HOME, MOVED = Path(os.environ["SAW_HOME"]), None
else:
    _root, MOVED = move_data()
    HOME = _root / "app"
UPDATES = HOME / "updates"  # saw/updates.py's settings.updates_dir, relative to HOME
PG_DIR = Path(os.environ.get("SAW_PG_DIR") or Path(sys.executable).parent / "pgsql")
PG_DATA = HOME / "pgdata"
PORT = int(os.environ.get("SAW_PORT", "8015"))
# Below Windows' dynamic range (49152-65535), where Hyper-V, WSL and Docker reserve random blocks at each boot (#185).
PG_PORT_DEFAULT = 15440
PG_PORT = int(os.environ.get("SAW_PG_PORT", PG_PORT_DEFAULT))
PG_PORT_TRIES = 20  # PG_PORT and the next 19, if it's reserved or in use
PG_PORT_FILE = HOME / "pg.port"  # the one that last worked, tried first

log = logging.getLogger("desktop")


def setup_logging() -> None:
    (HOME / "logs").mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(HOME / "logs" / "station.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    ]
    if sys.stderr:  # None in a windowed build
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def pg(tool: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    exe = PG_DIR / "bin" / f"{tool}.exe"
    return subprocess.run([str(exe), *args], capture_output=True, text=True, check=check, creationflags=NO_WINDOW)


def pg_password() -> str:
    """The database password, encrypted for this Windows user (DPAPI); made on first run."""
    f = HOME / "pg.key"
    legacy = HOME / "pg.secret"  # the proof kept it in plain text
    if not f.exists():
        pw = legacy.read_text(encoding="utf-8").strip() if legacy.exists() else secrets.token_urlsafe(24)
        f.write_bytes(winapp.protect(pw.encode()))
        legacy.unlink(missing_ok=True)
    return winapp.unprotect(f.read_bytes()).decode()


def init_cluster(password: str) -> None:
    if (PG_DATA / "PG_VERSION").exists():
        return
    log.info("first run: creating the database in %s", PG_DATA)
    pwfile = HOME / "pg.pw.tmp"
    pwfile.write_text(password, encoding="utf-8")
    try:
        pg("initdb", "-D", str(PG_DATA), "-U", "saw", f"--pwfile={pwfile}", "-A", "scram-sha-256", "-E", "UTF8", "--no-locale")
    finally:
        pwfile.unlink(missing_ok=True)


def running_port() -> int | None:
    """The port of a Postgres already running on our data folder (e.g. left behind by a crash), if any."""
    if pg("pg_ctl", "status", "-D", str(PG_DATA), check=False).returncode != 0:
        return None
    lines = (PG_DATA / "postmaster.pid").read_text().splitlines()
    return int(lines[3]) if len(lines) > 3 else None


def port_free(port: int) -> bool:
    """Whether 127.0.0.1:port can be listened on now: not reserved by Windows (an excluded range gives "permission
    denied") and not in use."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name == "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_pg_port() -> int:
    """The port to start Postgres on. SAW_PG_PORT is used as it's given; otherwise the one that last worked, else the
    first free one from PG_PORT on."""
    if os.environ.get("SAW_PG_PORT"):
        if port_free(PG_PORT):
            return PG_PORT
        raise SystemExit(f"Postgres can't use port {PG_PORT} (set by SAW_PG_PORT): Windows has reserved it or another "
                         "app is using it. Set SAW_PG_PORT to another port below 49152, or remove it, and start "
                         "WorkStation again.")
    try:
        last = [int(PG_PORT_FILE.read_text(encoding="utf-8").strip())]
    except (OSError, ValueError):
        last = []
    candidates = list(dict.fromkeys(last + list(range(PG_PORT, PG_PORT + PG_PORT_TRIES))))
    for port in candidates:
        if port_free(port):
            if port != candidates[0]:
                log.info("port %s is reserved or in use; using %s", candidates[0], port)
            return port
    raise SystemExit(f"Postgres couldn't find a free port: {PG_PORT}-{PG_PORT + PG_PORT_TRIES - 1} are all reserved by "
                     "Windows or in use. Set the SAW_PG_PORT environment variable to a free port below 49152 and start "
                     "WorkStation again.")


def start_postgres() -> int:
    password = pg_password()
    init_cluster(password)
    port = running_port()
    if port:
        log.info("Postgres already running on port %s; using it", port)
    else:
        port = choose_pg_port()
        log.info("starting Postgres on 127.0.0.1:%s", port)
        # Not captured: Postgres inherits pg_ctl's output handles and keeps them open, so a pipe would never close.
        r = subprocess.run([str(PG_DIR / "bin" / "pg_ctl.exe"), "start", "-D", str(PG_DATA), "-l", str(HOME / "logs" / "postgres.log"),
                            "-w", "-t", "60", "-o", f"-c listen_addresses=127.0.0.1 -p {port}"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise SystemExit(f"Postgres didn't start (see {HOME / 'logs' / 'postgres.log'})")
        if not os.environ.get("SAW_PG_PORT"):
            PG_PORT_FILE.write_text(str(port), encoding="utf-8")
    atexit.register(stop_postgres)

    import psycopg

    with psycopg.connect(host="127.0.0.1", port=port, user="saw", password=password, dbname="postgres", autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = 'saw'").fetchone():
            c.execute("CREATE DATABASE saw")
    os.environ["SAW_DATABASE_URL"] = f"postgresql+psycopg://saw:{password}@127.0.0.1:{port}/saw"
    return port


def stop_postgres() -> None:
    log.info("stopping Postgres")
    pg("pg_ctl", "stop", "-D", str(PG_DATA), "-m", "fast", "-w", check=False)


def prepare_home() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    # config/*.yaml are relative to the working folder; start from the examples.
    (HOME / "config").mkdir(exist_ok=True)
    for example in (BUNDLE / "config").glob("*.example.yaml"):
        target = HOME / "config" / example.name
        if not target.exists():
            shutil.copyfile(example, target)
    os.chdir(HOME)  # .env is read from here
    sync_extension()


def sync_extension() -> None:
    """Keep the Edge extension in the app folder up to date. Edge loads an unpacked extension from its folder,
    so once it's loaded from here, a new version arrives with the app and takes effect when Edge restarts."""
    src, dst = BUNDLE / "extension", HOME / "extension"
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
        os.environ["SAW_EXTENSION_FOLDER"] = str(dst)  # Settings shows it


def edge_exe() -> Path | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        exe = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and exe.exists():
            return exe
    return None


def open_window(url: str) -> None:
    edge = edge_exe()
    if edge:
        # Its own small Edge profile, so the window isn't tied to a personal or work browser profile.
        subprocess.Popen([str(edge), f"--user-data-dir={HOME / 'window'}", "--no-first-run", f"--app={url}"], creationflags=NO_WINDOW)
    else:
        webbrowser.open(url)


def set_up_extension(explain: bool = True) -> None:
    """Puts the extension folder on the clipboard and opens edge://extensions in the work profile; Edge only
    loads extensions from outside its store by hand (or by IT policy), so the last three clicks are mine. Setup shows
    the steps on its own page, so it doesn't need the message box (``explain``)."""
    from saw.config import settings

    folder = HOME / "extension"
    sync_extension()
    winapp.copy_text(str(folder))
    edge = edge_exe()
    if edge:
        profile = settings.browser_profiles[0] if settings.browser_profiles else None
        args = [str(edge), *([f"--profile-directory={profile}"] if profile else []), "edge://extensions"]
        subprocess.Popen(args, creationflags=NO_WINDOW)
    if not explain:
        return
    threading.Thread(target=ctypes.windll.user32.MessageBoxW, daemon=True, args=(
        None,
        "The extension's folder is copied to the clipboard:\n"
        f"{folder}\n\n"
        "On the Extensions page Edge has opened (use your work profile):\n"
        "1. Turn on Developer mode.\n"
        "2. Choose Load unpacked.\n"
        "3. Paste the folder into the Folder box and choose Select Folder.\n\n"
        "Then open Cowork. WorkStation keeps this folder up to date, so new versions arrive when Edge restarts.",
        "Set up the Edge extension", 0x40,
    )).start()


URL = f"http://127.0.0.1:{PORT}"


def tray(stop: threading.Event) -> None:
    """The tray icon and its menu; returns when stop is set (from the menu, --quit or the portal failing)."""
    import httpx
    import pystray

    from icon import logo

    def collect_now(icon, _item) -> None:
        try:
            httpx.post(f"{URL}/api/run", timeout=10).raise_for_status()
            icon.notify("Collecting now. New mail, chats and meetings will show in a few minutes.", "WorkStation")
        except Exception:
            log.exception("collect now failed")

    def toggle_start(_icon, _item) -> None:
        winapp.set_start_on_sign_in(not winapp.starts_on_sign_in())

    icon = pystray.Icon("WorkStation", logo(64), "WorkStation", menu=pystray.Menu(
        pystray.MenuItem("Open WorkStation", lambda: open_window(URL), default=True),
        pystray.MenuItem("Collect now", collect_now),
        pystray.MenuItem("Set up the Edge extension", lambda: set_up_extension()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Start when I sign in", toggle_start, checked=lambda _: winapp.starts_on_sign_in()),
        pystray.MenuItem("Open app folder", lambda: os.startfile(HOME)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit WorkStation", lambda: stop.set()),
    ))

    def watch(icon) -> None:
        icon.visible = True
        threading.Thread(target=reminders, args=(icon, stop), name="reminders", daemon=True).start()
        threading.Thread(target=collection_watch, args=(icon, stop), name="collection-watch", daemon=True).start()
        stop.wait()
        icon.stop()

    icon.run(setup=watch)


def message(text: str) -> None:
    """Errors need saying out loud: the packaged app has no console."""
    log.error(text)
    ctypes.windll.user32.MessageBoxW(None, text, "WorkStation", 0x10)


def running_version() -> str | None:
    """The version the portal on PORT says it is, or None if nothing answers."""
    try:
        with urllib.request.urlopen(f"{URL}/api/status", timeout=5) as r:
            return json.loads(r.read()).get("version")
    except (OSError, ValueError):
        return None


def start_app(*args: str) -> subprocess.Popen:
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen([str(APP / "WorkStation.exe"), *args], cwd=str(APP), creationflags=flags, close_fds=True)


def hand_over(current: str) -> None:
    """After Update now, with WorkStation stopped: swap the new version in and start it, and stay only long enough to put
    this version back (and start it again) if the new one doesn't start."""
    root = swap.requested(UPDATES)
    if not root:
        return
    stop_postgres()
    atexit.unregister(stop_postgres)
    winapp.release()  # the new copy has to be the one copy running
    note = HOME / "upgraded-from.txt"  # for What's new, as the installer leaves it
    wrote_note = False
    version = root.name
    try:
        swap.swap(APP, root)
        if not note.exists():
            note.write_text(current, encoding="utf-8")
            wrote_note = True
        swap.write_result(UPDATES, version, current, ok=None)  # starting; the new copy says ok=True once it's running
        log.info("Update now: %s swapped in; starting it", version)
        new = start_app("--background", "--updated")
        if swap.wait_for(lambda: running_version() == version, lambda: new.poll() is None, seconds=240):
            log.info("Update now: %s is running", version)
            return
        error = "it stopped while starting (see logs\\station.log)" if new.poll() is not None else "it didn't start within 4 minutes"
        log.error("Update now: %s didn't start (%s); going back to %s", version, error, current)
        if new.poll() is None:
            new.kill()
            new.wait(30)
        pg("pg_ctl", "stop", "-D", str(PG_DATA), "-m", "fast", "-w", check=False)
        swap.rollback(APP, root)
    except Exception as e:
        log.exception("Update now: couldn't swap %s in", version)
        error = f"its files couldn't be put in place ({e})"
        try:
            swap.rollback(APP, root)
        except Exception:
            log.exception("Update now: couldn't put %s back", current)
    if wrote_note:
        note.unlink(missing_ok=True)
    swap.write_result(UPDATES, version, current, ok=False,
                      error=f"Update now couldn't install {version}: {error}. WorkStation went back to {current}.")
    start_app("--background")


def auto_update(starting: bool = False) -> bool:
    """Install a downloaded version by itself if now's a quiet moment (saw/updates.py auto_update). True if it's
    begun: Update now's restart follows within a second."""
    from saw import updates
    from saw.db import SessionLocal

    try:
        idle = None if starting else winapp.idle_seconds()
        with SessionLocal() as s:
            return bool(updates.auto_update(s, None if idle is None else timedelta(seconds=idle), starting))
    except Exception:
        log.exception("couldn't check whether to install an update by itself")
        return False



def collection_watch(icon, stop: threading.Event) -> None:
    """Every 5 minutes: when collection has stopped working (saw/connection_health.py, GH#27), say so once from the
    tray, window open or closed. Once more only after it has worked again and then stopped again."""
    from saw.connection_health import health, notification
    from saw.db import SessionLocal

    told = None  # when the failures being told about began
    while not stop.wait(300):
        try:
            with SessionLocal() as s:
                h = health(s)
            if h is None:
                told = None
            elif h["since"] != told:
                icon.notify(*reversed(notification(h)))
                told = h["since"]
        except Exception:
            log.exception("couldn't check collection")


REMINDER_TICK = 60  # seconds


def reminders(icon, stop: threading.Event) -> None:
    """Every minute while WorkStation runs, window open or closed, apart from collecting (which can take minutes):
    reminders that have come due, each claimed once and then shown as a Windows notification (saw/schedule.py). The
    first check is straight away, so any that came due while WorkStation wasn't running show as one summary. A
    reminder stays in the app's Due now list until I act on it, whether or not it was shown; with notifications off in
    Settings → Scheduling it's claimed and only listed there."""
    from datetime import datetime, timezone

    from saw import schedule
    from saw.config import settings
    from saw.db import SessionLocal

    while True:
        try:
            now = datetime.now(timezone.utc)
            with SessionLocal() as s:
                claimed = schedule.claim_due(s, now)
                note = schedule.notification(claimed, now)
                s.commit()  # claimed before it's shown: a reminder may be missed, never shown twice
            if note and settings.schedule_reminder_notifications:
                icon.notify(note[1], note[0])
        except Exception:
            log.exception("couldn't check reminders")
        if stop.wait(REMINDER_TICK):
            return


def install_when_idle(stop: threading.Event) -> None:
    """Every minute while WorkStation runs: install a downloaded version once the PC has been left alone."""
    while not stop.wait(60):
        if auto_update():
            return


def run(background: bool, updated: bool = False) -> None:
    prepare_home()
    setup_logging()
    log.info("WorkStation desktop, app folder %s", HOME)
    if MOVED:
        log.info("renamed from Station @ Work: %s", MOVED)
    if FROZEN and not os.environ.get("SAW_HOME"):  # a test copy leaves the real one's start-up entry alone
        winapp.rename_start_on_sign_in()  # "Station @ Work" in Windows' start-up list becomes "WorkStation"
    if FROZEN and swap.recover(APP, UPDATES):
        log.warning("an update was cut short; the files it had swapped are back as they were")
    (UPDATES / swap.APPLY).unlink(missing_ok=True)  # an Update now from before a crash isn't one to act on at the next quit
    start_postgres()

    # Only now: settings and the database engine are created when these are first imported.
    import uvicorn

    from api.main import app
    from saw import APP_VERSION, cowork_usage, updates
    from saw.db import init_db
    from worker import main as worker

    init_db()  # once, before the API and the worker both start
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_config=None, access_log=False))
    api = threading.Thread(target=server.run, name="api", daemon=True)
    api.start()
    while not server.started:
        if not api.is_alive():
            raise SystemExit(f"The portal didn't start: port {PORT} may be in use. See {HOME / 'logs' / 'station.log'}.")
        time.sleep(0.2)
    stop = threading.Event()
    if FROZEN:
        updates.RESTART = stop.set  # Update now, and a downloaded version installing by itself
    # Started at sign-in (not by Update now, or after putting a version back) with a newer version downloaded and
    # waiting: install it now, before anything is collected or opened.
    updating = FROZEN and background and not updated and auto_update(starting=True)
    if not updating:
        threading.Thread(target=worker.main, name="worker", daemon=True).start()

    log.info("WorkStation %s is running at %s", APP_VERSION, URL)
    if FROZEN:
        if updated:
            previous = (swap.read_result(UPDATES) or {}).get("from")
            swap.write_result(UPDATES, APP_VERSION, previous or "", ok=True)
            winapp.set_installed_version(APP_VERSION, APP)  # Settings > Apps
        swap.cleanup(UPDATES, APP_VERSION)
        if not updating:
            threading.Thread(target=install_when_idle, args=(stop,), name="auto-update", daemon=True).start()
    if not background and os.environ.get("SAW_NO_WINDOW") != "1":
        open_window(URL)

    cowork_usage.SET_UP = lambda: set_up_extension(explain=False)  # setup's "Set up the Edge extension"
    quit_requested = winapp.quit_event(HOME)
    threading.Thread(target=lambda: (winapp.wait(quit_requested), stop.set()), name="quit", daemon=True).start()

    def watch_api() -> None:
        while not stop.wait(2):
            if not api.is_alive():
                log.error("the portal stopped")
                stop.set()

    threading.Thread(target=watch_api, name="watch", daemon=True).start()
    if os.environ.get("SAW_NO_TRAY") == "1":
        for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGINT)):
            signal.signal(sig, lambda *_: stop.set())
        while not stop.wait(1):
            pass
    else:
        tray(stop)
    log.info("shutting down")
    server.should_exit = True
    api.join(timeout=10)
    if FROZEN:
        hand_over(APP_VERSION)


def main() -> None:
    # A windowed build has no stdout or stderr; some libraries write to them anyway.
    sys.stdout = sys.stdout or open(os.devnull, "w")
    sys.stderr = sys.stderr or open(os.devnull, "w")
    HOME.mkdir(parents=True, exist_ok=True)
    args = sys.argv[1:]
    if "--quit" in args:
        winapp.signal_quit(HOME)
        return
    background = "--background" in args
    updated = "--updated" in args  # started by Update now, which is watching: errors go to the log, not a message box
    if not winapp.claim_single_instance(HOME):
        if not background:
            open_window(URL)  # already running: just show it
        return
    try:
        run(background, updated)
    except SystemExit as e:
        if e.code not in (None, 0) and not updated:
            message(str(e.code))
        if updated:
            os._exit(3)  # Update now is watching for this; nothing else is left to stop
        raise
    except Exception as e:
        log.exception("WorkStation stopped")
        if updated:
            os._exit(3)  # not left behind PyInstaller's "Unhandled exception" dialog, which would keep it running
        message(f"WorkStation stopped: {e}\n\nSee {HOME / 'logs' / 'station.log'}.")
        raise


if __name__ == "__main__":
    main()
