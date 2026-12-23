"""The daily usage summary (#155; what it holds is in PRIVACY.md, the receiver's contract v1 is
Website-analytics docs/specs/app-telemetry.md).

While it's on, WorkStation counts, per UTC day and only on this PC: the pages opened (by page, never the address: a
topic's page counts as "topic", whichever topic), the features used (by the API route that does them, never what was
in them), and the minutes its window was in front of me (a beat a minute from the browser). Once a day the worker sends
the day before, with that day's collection runs (ok, partial, failed), the version, the Windows
version, how many of the last 7 days WorkStation was opened (worked out here), and the AI model's name (only one
WorkStation knows; anything else is "other") and whether WorkStation set it up. Each summary gets a separate random ID
for retry protection. A persistent random installation ID links daily reports from this saved installation, survives
updates, and is retained locally while reporting is off. A day WorkStation didn't run at all isn't sent, nor is
a day it was off for any part of, or the day of the first look and before (so nothing from before the update that
brought this).

Turning it off stops the counting, drops what's been counted and sends nothing more. About shows the last summary sent
and the one that would be sent next.

Stored in sync_state "telemetry.days" (the counts, the last 14 days) and "telemetry.sent". Features are counted in
memory first and saved at most a minute later, so a click never waits on a database write for this.
"""

import json
import logging
import re
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from . import APP_VERSION, appconfig, llmconfig
from .config import settings
from .models import Run, SyncState
from .state import get_state, set_state

log = logging.getLogger(__name__)

DAYS_KEY = "telemetry.days"
SENT_KEY = "telemetry.sent"
INSTALLATION_KEY = "telemetry.installation"
KEEP_DAYS = 14
RETRY = timedelta(hours=1)
CHECK_EVERY = 600.0  # seconds between the worker's looks at whether a summary is due
MAX_BYTES = 8192
MAX_ENTRIES = 40
NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.]+)?$")
MODEL = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,39}$")  # the contract's

# The page a path is, by the app's routes (frontend/src/App.tsx). Anything else isn't counted.
PAGES = [
    (re.compile(r"^/$"), "today"),
    (re.compile(r"^/asks/?$"), "asks"),
    (re.compile(r"^/topics/?$"), "topics"),
    (re.compile(r"^/topics/[^/]+/?$"), "topic"),
    (re.compile(r"^/clients/[^/]+/?$"), "client"),
    (re.compile(r"^/conversations/?$"), "conversations"),
    (re.compile(r"^/people/?$"), "people"),
    (re.compile(r"^/files/?$"), "files"),
    (re.compile(r"^/patterns/?$"), "patterns"),
    (re.compile(r"^/name-crimes/?$"), "name_crimes"),
    (re.compile(r"^/ask/?$"), "ask"),
    (re.compile(r"^/copilot/?$"), "copilot"),
    (re.compile(r"^/search/?$"), "search"),
    (re.compile(r"^/me/?$"), "profile"),
    (re.compile(r"^/done-for-you/?$"), "done_for_you"),
    (re.compile(r"^/settings/?$"), "settings"),
    (re.compile(r"^/token-burn/?$"), "token_burn"),
    (re.compile(r"^/help/?$"), "help"),
    (re.compile(r"^/about/?$"), "about"),
    (re.compile(r"^/setup/?$"), "setup"),
]

# The feature an API call is, counted when it succeeds (api/main.py's middleware). Searching isn't here: Search asks
# as you type, so it would count keystrokes; the Search page's opens are counted instead.
FEATURES = [
    ("POST", re.compile(r"^/api/day/start$"), "start_my_day"),
    ("POST", re.compile(r"^/api/day/wrap$"), "wrap_up_my_day"),
    ("POST", re.compile(r"^/api/events/.+/prep$"), "meeting_prep"),
    ("POST", re.compile(r"^/api/ask/sessions/[^/]+/messages$"), "ask_question"),
    ("POST", re.compile(r"^/api/drafts/write$"), "draft_written"),
    ("POST", re.compile(r"^/api/drafts/save$"), "draft_saved"),
    ("POST", re.compile(r"^/api/teams/post$"), "teams_posted"),
    ("POST", re.compile(r"^/api/teams/post/[^/]+/undo$"), "teams_post_undone"),
    ("POST", re.compile(r"^/api/copilot/prompt$"), "start_in_copilot"),
    ("PUT", re.compile(r"^/api/schedule/remind$"), "reminder_set"),
    ("POST", re.compile(r"^/api/schedule/[^/]+/later$"), "reminder_later"),
    ("POST", re.compile(r"^/api/schedule/[^/]+/done$"), "reminder_done"),
    ("POST", re.compile(r"^/api/schedule/block$"), "block_booked"),
    ("POST", re.compile(r"^/api/schedule/[^/]+/undo$"), "block_undone"),
    ("POST", re.compile(r"^/api/schedule/[^/]+/delete$"), "block_deleted"),
    ("POST", re.compile(r"^/api/topics/find$"), "find_topics"),
    ("POST", re.compile(r"^/api/config/projects/[^/]+/accept$"), "topic_accepted"),
    ("POST", re.compile(r"^/api/followups/check$"), "check_done"),
    ("POST", re.compile(r"^/api/followups/done-all$"), "done_all"),
    ("POST", re.compile(r"^/api/followups/[^/]+/review$"), "item_reviewed"),
    ("PATCH", re.compile(r"^/api/followups/[^/]+$"), "item_changed"),
    ("PATCH", re.compile(r"^/api/threads/.+$"), "conversation_changed"),
    ("POST", re.compile(r"^/api/threads/bulk$"), "conversations_bulk"),
    ("POST", re.compile(r"^/api/actions/[^/]+/undo$"), "action_undone"),
    ("POST", re.compile(r"^/api/knowledge/learn$"), "profile_learn"),
    ("PATCH", re.compile(r"^/api/knowledge/facts/[^/]+$"), "profile_fact_checked"),
    ("POST", re.compile(r"^/api/crimes/rescan$"), "crimes_rescan"),
    ("POST", re.compile(r"^/api/run$"), "collect_now"),
    ("POST", re.compile(r"^/api/history$"), "history_fetch"),
    ("POST", re.compile(r"^/api/updates/apply$"), "update_now"),
]

_lock = threading.Lock()
_save_lock = threading.Lock()
_last_look = 0.0
# Counts not yet in the database: a feature is counted here as it happens (no database write per click), and they're
# saved at the next page opened or minute beat, at most a minute later, or when the summary is looked at or sent.
_unsaved: dict[str, dict] = {}
_last_save = 0.0
SAVE_EVERY = 60.0


def enabled() -> bool:
    return bool(settings.telemetry)


def installation_id(s: Session) -> str:
    """Return the committed identity for this saved installation, never a losing concurrent candidate."""
    if not enabled():
        raise ValueError("usage reporting is off")
    query = select(SyncState.value).where(SyncState.key == INSTALLATION_KEY)
    row = s.execute(query).one_or_none()
    if row is None:
        dialect = s.get_bind().dialect.name
        insert = {"sqlite": sqlite_insert, "postgresql": pg_insert}[dialect]
        # The API and worker may initialise together. The database primary key settles the winner.
        s.execute(insert(SyncState).values(key=INSTALLATION_KEY, value={"id": str(uuid.uuid4())})
                  .on_conflict_do_nothing(index_elements=[SyncState.key]))
    s.commit()  # no identity is exposed, even in the local preview, before it is durable
    value = s.execute(query).scalar_one()
    identity = value.get("id") if isinstance(value, dict) else None
    try:
        valid = isinstance(identity, str) and str(uuid.UUID(identity)) == identity and uuid.UUID(identity).version == 4
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("saved usage installation ID is invalid")
    return identity


def page_of(path: str) -> str | None:
    path = (path or "").split("?", 1)[0].split("#", 1)[0]
    return next((name for rx, name in PAGES if rx.match(path)), None)


def feature_of(method: str, path: str) -> str | None:
    return next((name for m, rx, name in FEATURES if m == method and rx.match(path)), None)


def _today(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()


def _blank() -> dict:
    return {"pages": {}, "feat": {}, "mins": 0}


def _add(into: dict, d: dict) -> dict:
    out = {**_blank(), **(into or {})}
    for kind in ("pages", "feat"):
        merged = dict(out[kind])
        for name, n in (d.get(kind) or {}).items():
            merged[name] = min(int(merged.get(name, 0)) + int(n), 10000)
        out[kind] = merged
    out["mins"] = min(int(out["mins"]) + int(d.get("mins") or 0), 24 * 60)
    return out


def count(page: str | None = None, feature: str | None = None, minute: bool = False, now: datetime | None = None) -> bool:
    """Counts one page opened, feature used or minute in front of me, for today (UTC), in memory. Nothing while it's
    off."""
    if not enabled() or not (page or feature or minute):
        return False
    one = _blank()
    for kind, name in (("pages", page), ("feat", feature)):
        if name and NAME.match(name):
            one[kind] = {name: 1}
    one["mins"] = 1 if minute else 0
    day = _today(now).isoformat()
    with _lock:
        _unsaved[day] = _add(_unsaved.get(day), one)
    return True


def save_due() -> bool:
    return bool(_unsaved) and time.monotonic() - _last_save >= SAVE_EVERY


def save(s: Session, now: datetime | None = None) -> None:
    """Puts the counts in memory into the database (where the worker, maybe another process, reads them)."""
    global _last_save
    with _save_lock:
        with _lock:
            unsaved = dict(_unsaved)
            _unsaved.clear()
            _last_save = time.monotonic()
        if not unsaved or not enabled():  # turned off while these were waiting: they go too
            return
        days = dict(get_state(s, DAYS_KEY) or {})
        for day, d in unsaved.items():
            days[day] = _add(days.get(day), d)
        cutoff = (_today(now) - timedelta(days=KEEP_DAYS)).isoformat()
        set_state(s, DAYS_KEY, {k: v for k, v in days.items() if k > cutoff})
        s.commit()


def record(s: Session, page: str | None = None, feature: str | None = None, minute: bool = False,
           now: datetime | None = None) -> bool:
    """Counts one page opened, feature used or minute, and saves everything counted so far."""
    counted = count(page, feature, minute, now)
    if counted:
        save(s, now)
    return counted


def forget(s: Session) -> None:
    """Turned off: drop what's been counted, and any summary waiting to be retried. (Callers hold _save_lock, so a
    save already under way can't put the counts back.)"""
    with _lock:
        _unsaved.clear()
    set_state(s, DAYS_KEY, {})
    sent = dict(get_state(s, SENT_KEY) or {})
    sent.pop("pending", None)
    set_state(s, SENT_KEY, sent)


def _start_from_today(s: Session, now: datetime | None = None) -> None:
    """Nothing up to and including today is sent: called while it's off (however it was turned off), when it's
    switched, and on the first look, so a day it was off for any of, or a day before the update that brought this, never
    goes, even though WorkStation collected on it."""
    sent = dict(get_state(s, SENT_KEY) or {})
    today = _today(now).isoformat()
    if (sent.get("day") or "") < today:
        sent.update(day=today, pending=None)
        set_state(s, SENT_KEY, sent)


def mins_band(m: int) -> str:
    if m <= 0:
        return "0"
    if m < 15:
        return "1-15"
    if m < 60:
        return "15-60"
    if m < 240:
        return "1-4h"
    if m < 480:
        return "4-8h"
    return "8h+"


def os_name() -> str:
    if sys.platform == "win32":
        try:
            return "windows-11" if sys.getwindowsversion().build >= 22000 else "windows-10"
        except AttributeError:
            return "other"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    return "other"


def dist() -> str:
    return "desktop" if getattr(sys, "frozen", False) else "other"


def ai(s: Session) -> tuple[str, str]:
    """The AI model's name and whether WorkStation set it up (managed), it's someone's own (own), or there's none.
    Only a model name WorkStation knows (setup's models, the one named for everyone in latest.json): a deployment
    someone named themselves could say who they are, so it's "other"."""
    from . import updates
    from .model_keeper import azure_account
    from .setup_model import MANAGED, PREFERENCE

    if llmconfig.subscription(s):
        return "other", "own"
    values, _ = llmconfig.effective(s)
    if not (values.get("base_url") and values.get("model")):
        return "", "none"
    managed = get_state(s, MANAGED) or {}
    account = (managed.get("subdomain") or managed.get("account") or "").lower()
    kind = "managed" if account and azure_account(values["base_url"]) == account else "own"
    known = {m.lower() for m in (*PREFERENCE, updates.wanted_model(s) or "") if m}
    name = str((managed.get("model") if kind == "managed" else None) or values["model"]).strip().lower()
    return (name if name in known and MODEL.match(name) else "other"), kind


def runs(s: Session, day: date) -> dict:
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    rows = (s.query(Run.status, func.count()).filter(Run.finished_at >= start, Run.finished_at < start + timedelta(days=1))
            .group_by(Run.status).all())
    names = {"ok": "ok", "partial": "partial", "error": "failed"}
    out: dict[str, int] = {}
    for status, n in rows:
        if status in names:
            out[names[status]] = out.get(names[status], 0) + int(n)
    return out


def _opened(d: dict | None) -> bool:
    return bool(d and (d.get("mins") or d.get("pages") or d.get("feat")))


def _counts(m) -> dict:
    out = {}
    for k, v in (m or {}).items():
        if NAME.match(str(k)) and isinstance(v, int) and v > 0:
            out[k] = min(v, 10000)
        if len(out) == MAX_ENTRIES:
            break
    return out


def build(s: Session, day: date) -> dict:
    """The summary of one UTC day, without its report or installation IDs."""
    days = get_state(s, DAYS_KEY) or {}
    d = days.get(day.isoformat()) or {}
    model, kind = ai(s)
    ver = APP_VERSION if VERSION.match(APP_VERSION or "") else "0.0.0"
    return {
        "v": 1,
        "app": "workstation",
        "day": day.isoformat(),
        "ver": ver,
        "dist": dist(),
        "os": os_name(),
        "open": _opened(d),
        "weekday": day.weekday() < 5,
        "mins": mins_band(int(d.get("mins") or 0)),
        "days7": sum(_opened(days.get((day - timedelta(days=i)).isoformat())) for i in range(7)),
        "pages": _counts(d.get("pages")),
        "feat": _counts(d.get("feat")),
        "runs": runs(s, day),
        "model": model,
        "ai": kind,
    }


def _worth_sending(p: dict) -> bool:
    """WorkStation ran that day: it was opened, or it collected."""
    return bool(p["open"] or p["runs"])


def _post(http: httpx.Client, payload: dict) -> None:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_BYTES:
        raise ValueError(f"the summary is {len(body)} bytes, over {MAX_BYTES}")
    r = http.post(settings.telemetry_url, content=body,
                  headers={"Content-Type": "application/json", "User-Agent": f"WorkStation/{APP_VERSION}"})
    r.raise_for_status()


def send_due(s: Session, now: datetime | None = None, http: httpx.Client | None = None) -> str | None:
    """Sends the summaries of the last two UTC days that haven't gone yet (the receiver takes days up to two back),
    oldest first, retrying hourly while one fails. Returns what happened to the last, or None if nothing was due."""
    now = now or datetime.now(timezone.utc)
    if not enabled():
        if (get_state(s, SENT_KEY) or {}).get("day", "") < _today(now).isoformat():
            _start_from_today(s, now)  # off, by Settings, the installer or SAW_TELEMETRY: today and before never go
            s.commit()
        return None
    save(s, now)  # the desktop app counts in this process
    if not (get_state(s, SENT_KEY) or {}).get("day"):
        _start_from_today(s, now)  # the first look (a new install, or the update that brought this): nothing from before
        s.commit()
        return None
    out = None
    own = http is None
    http = http or httpx.Client(timeout=httpx.Timeout(20.0), follow_redirects=False)
    try:
        for back in (2, 1):
            out = _send_day(s, _today(now) - timedelta(days=back), now, http) or out
            if out == "failed":
                break
    finally:
        if own:
            http.close()
    return out


def _send_day(s: Session, day: date, now: datetime, http: httpx.Client) -> str | None:
    sent = dict(get_state(s, SENT_KEY) or {})
    if sent.get("day") and sent["day"] >= day.isoformat():
        return None
    pending = sent.get("pending") or {}
    if pending.get("day") == day.isoformat() and pending.get("retry_at") and now < datetime.fromisoformat(pending["retry_at"]):
        return "failed"
    payload = build(s, day)
    if not _worth_sending(payload):
        sent.update(day=day.isoformat(), pending=None)
        set_state(s, SENT_KEY, sent)
        s.commit()
        return "nothing"
    sid = pending.get("id") if pending.get("day") == day.isoformat() else None
    payload = {**payload, "installation_id": installation_id(s), "id": sid or str(uuid.uuid4())}
    try:
        _post(http, payload)
    except (httpx.HTTPError, ValueError) as e:
        log.info("usage summary not sent (%s); trying again in an hour", str(e)[:200])
        sent["pending"] = {"day": day.isoformat(), "id": payload["id"], "retry_at": (now + RETRY).isoformat()}
        set_state(s, SENT_KEY, sent)
        s.commit()
        return "failed"
    sent.update(day=day.isoformat(), pending=None, last={"at": now.isoformat(), "summary": payload})
    set_state(s, SENT_KEY, sent)
    s.commit()
    return "sent"


def tick(s: Session) -> None:
    """The worker's loop: a look every ten minutes. Never raises into the loop."""
    global _last_look
    if time.monotonic() - _last_look < CHECK_EVERY:
        return
    _last_look = time.monotonic()
    try:
        appconfig.refresh(s)
        send_due(s)
    except Exception:  # noqa: BLE001 - the summary must never get in the way of collecting
        s.rollback()
        log.exception("usage summary")


def set_enabled(s: Session, on: bool, now: datetime | None = None) -> dict:
    """Settings → Privacy. Off also drops what's been counted; either way, no day before now is sent."""
    with _save_lock:
        was = enabled()
        appconfig.save(s, telemetry=bool(on))
        if not on:
            forget(s)
        if bool(on) != was:
            _start_from_today(s, now)
        s.commit()
    return view(s)


def view(s: Session, now: datetime | None = None) -> dict:
    """For Settings → Privacy and About: whether it's on, the last summary sent and the one that would go next."""
    _, sources = appconfig.effective(s)
    if enabled():
        save(s, now)
    sent = get_state(s, SENT_KEY) or {}
    nxt = None
    identity_error = None
    if enabled():
        try:
            identity = installation_id(s)
        except (ValueError, SQLAlchemyError):
            s.rollback()
            identity_error = ("Usage reports cannot be sent because the saved installation ID could not be loaded. "
                              "You can still turn reporting off.")
        else:
            nxt = {**build(s, _today(now)), "installation_id": identity, "id": "a new random ID"}
    return {
        "enabled": enabled(),
        "identity_error": identity_error,
        "source": sources.get("telemetry"),
        "url": settings.telemetry_url,
        "last": sent.get("last"),
        "next": nxt,
        "next_goes": bool(nxt) and (sent.get("day") or "") < _today(now).isoformat(),
    }
