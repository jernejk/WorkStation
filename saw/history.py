"""History backfill: one-off, resumable fetch of older mail and chats, run in slices between collections.

The portal writes a request ("history.request"); the worker owns progress ("history") and works
through it a few minutes at a time so the regular 15-minute collection keeps running.

Phases:
  mail      - walk back a week at a time from the oldest collected mail to the target date.
  discover  - find chats that aren't in the 50 most recent, via Teams message search (chat search
              only reaches back as far as chat retention allows, so stop after several empty weeks).
  chats     - pull each chat's messages back to the target date.
"""

import copy
import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from .assign import active_projects, assign_items, rebuild_threads
from .collect.base import Ctx, load_identity
from .collect.mail import sweep_mail
from .collect.teams import _members, _messages
from .config import settings
from .crimes import scan_crimes
from .db import SessionLocal
from .mcp import McpError, m365_client
from .models import Item
from .rules import load_exclusions_for
from .state import get_state, set_state
from .text import iso_z, parse_dt

log = logging.getLogger(__name__)

REQUEST_KEY = "history.request"
STATE_KEY = "history"
MAIL_WINDOW = timedelta(days=7)
MAIL_WINDOW_PAGES = 1000
SEARCH_WINDOW = timedelta(days=2)
SEARCH_MAX_OFFSET = 975  # Graph search won't page past ~1,000 hits; split the window instead.
SEARCH_EMPTY_STOP = timedelta(days=28)
CHAT_MAX_PAGES = 200
CHAT_MAX_FAILURES = 2  # then skip that chat rather than stall the whole backfill
MAX_CONSECUTIVE_ERRORS = 5
SLICE_SECONDS = 240


def now() -> datetime:
    return datetime.now(timezone.utc)


def request(s: Session, days: int) -> dict:
    req = {"days": int(days), "requested_at": iso_z(now())}
    set_state(s, REQUEST_KEY, req)
    return req


def cancel(s: Session) -> None:
    req = get_state(s, REQUEST_KEY) or {}
    set_state(s, REQUEST_KEY, {**req, "cancelled": True})  # new dict, so the change is tracked


def _fresh(s: Session, req: dict, old: dict | None) -> dict:
    target = parse_dt(req["requested_at"]) - timedelta(days=req["days"])
    earliest = s.query(func.min(Item.ts)).filter(Item.source == "mail").scalar()
    floor = parse_dt((old or {}).get("mail_floor")) or earliest or now() - timedelta(days=settings.backfill_days)
    if floor.tzinfo is None:
        floor = floor.replace(tzinfo=timezone.utc)
    return {
        "days": req["days"],
        "requested_at": req["requested_at"],
        "target": iso_z(target),
        "status": "running",
        "phase": "mail",
        "mail_floor": iso_z(floor),
        "discover_floor": iso_z(now()),
        "discover_empty_since": None,
        "chats_todo": [],
        "chats_done": 0,
        "started_at": iso_z(now()),
        "updated_at": iso_z(now()),
        "finished_at": None,
        "errors": 0,
        "consecutive_errors": 0,
        "last_error": None,
        "slices": 0,
        "stats": {},
    }


def current(s: Session) -> dict | None:
    """Reconcile the portal's request with the worker's progress. Returns the state to work on, if any."""
    req = get_state(s, REQUEST_KEY)
    st = get_state(s, STATE_KEY)
    if not req:
        return st
    if st is None or st.get("requested_at") != req.get("requested_at"):
        st = _fresh(s, req, st)
        set_state(s, STATE_KEY, copy.deepcopy(st))
    if req.get("cancelled") and st["status"] == "running":
        st = {**st, "status": "cancelled", "finished_at": iso_z(now())}
        set_state(s, STATE_KEY, copy.deepcopy(st))
    return copy.deepcopy(st)


def pending() -> bool:
    with SessionLocal() as s:
        st = current(s)
        s.commit()
        return bool(st and st["status"] == "running")


def progress(st: dict | None) -> dict | None:
    if not st:
        return None
    target, started = parse_dt(st["target"]), parse_dt(st["requested_at"])
    span = max((started - target).total_seconds(), 1)

    def back_to(floor: str | None) -> float:
        f = parse_dt(floor) or started
        return round(min(1.0, max(0.0, (started - f).total_seconds() / span)), 3)

    chats_total = st.get("chats_done", 0) + len(st.get("chats_todo") or [])
    phase = st["phase"]
    order = ["mail", "discover", "chats", "done"]

    def stage(name: str, live: float) -> float:
        i, j = order.index(name), order.index(phase)
        return 1.0 if j > i else live if j == i else 0.0

    return {
        **{k: v for k, v in st.items() if k != "chats_todo"},
        "chats_total": chats_total,
        "progress": {
            "mail": stage("mail", back_to(st["mail_floor"])),
            "discover": stage("discover", back_to(st["discover_floor"])),
            "chats": stage("chats", round(st.get("chats_done", 0) / chats_total, 3) if chats_total else 0.0),
        },
    }


# ---------------------------------------------------------------- phases


def _mail_step(ctx: Ctx, st: dict) -> None:
    target, floor = parse_dt(st["target"]), parse_dt(st["mail_floor"])
    if floor <= target:
        _start_discovery(ctx, st)
        return
    lo = max(target, floor - MAIL_WINDOW)
    _, pages, complete = sweep_mail(ctx, lo, floor, max_pages=MAIL_WINDOW_PAGES)
    ctx.bump("mail_pages", pages)
    if not complete:
        log.warning("history: mail window %s..%s hit the page cap", iso_z(lo), iso_z(floor))
        ctx.bump("mail_windows_capped")
    st["mail_floor"] = iso_z(lo)


def _start_discovery(ctx: Ctx, st: dict) -> None:
    res = ctx.client.call("teams", "ListChats", {})
    recent = [c["id"] for c in res.get("chats", []) if c.get("id")]
    st["chats_todo"] = list(dict.fromkeys(recent + st["chats_todo"]))
    st["phase"] = "discover"
    st["discover_floor"] = iso_z(now())
    st["discover_empty_since"] = None


def _search(ctx: Ctx, lo: datetime, hi: datetime, can_split: bool) -> tuple[set[str], bool]:
    """Chat ids with messages in [lo, hi). (_, False) means too many hits: split the window and retry."""
    q = f"sent>={lo.strftime('%Y-%m-%dT%H:%M:%SZ')} AND sent<{hi.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    found: set[str] = set()
    offset = 0
    while True:
        r = ctx.client.call("teams", "SearchTeamMessagesQueryParameters", {"queryString": q, "from": offset, "size": 25})
        containers = (r.get("value") or [{}])[0].get("hitsContainers") or [{}]
        hc = containers[0]
        hits = hc.get("hits") or []
        if can_split and offset == 0 and (hc.get("total") or 0) > SEARCH_MAX_OFFSET + 25:
            return found, False
        for h in hits:
            res = h.get("resource") or {}
            if not res.get("channelIdentity") and res.get("chatId"):
                found.add(res["chatId"])
        ctx.bump("search_pages")
        offset += len(hits)
        if not hits or not hc.get("moreResultsAvailable") or offset > SEARCH_MAX_OFFSET:
            return found, True


def _discover_step(ctx: Ctx, st: dict) -> None:
    target, hi = parse_dt(st["target"]), parse_dt(st["discover_floor"])
    empty_since = parse_dt(st.get("discover_empty_since"))
    if hi <= target or (empty_since and empty_since - hi >= SEARCH_EMPTY_STOP):
        st["phase"] = "chats"
        return
    window = SEARCH_WINDOW
    while True:
        lo = max(target, hi - window)
        found, ok = _search(ctx, lo, hi, can_split=window > timedelta(hours=3))
        if ok:
            break
        window /= 2
    known = set(st["chats_todo"])
    new = [c for c in found if c not in known]
    st["chats_todo"].extend(new)
    ctx.bump("chats_discovered", len(new))
    if found:
        st["discover_empty_since"] = None
    elif not empty_since:
        st["discover_empty_since"] = iso_z(hi)
    st["discover_floor"] = iso_z(lo)


def _chat_step(ctx: Ctx, st: dict) -> None:
    if not st["chats_todo"]:
        _finish(st)
        return
    chat_id = st["chats_todo"][0]
    try:
        info = ctx.client.call("teams", "GetChat", {"chatId": chat_id})
        info = info.get("chat") or info
        last = parse_dt(info.get("lastUpdatedDateTime"))
        if last and last < parse_dt(st["target"]):
            ctx.bump("chats_out_of_range")
        else:
            members = _members(ctx, chat_id)
            _messages(ctx, chat_id, info.get("topic") or "", parse_dt(st["target"]), members, max_pages=CHAT_MAX_PAGES)
            ctx.bump("chats_fetched")
    except McpError as e:
        # Chats you've left or that were deleted can't be read; skip them rather than stall.
        log.info("history: chat %s skipped: %s", chat_id[:40], str(e)[:200])
        ctx.bump("chats_skipped")
    st["chats_todo"].pop(0)
    st["chats_done"] = st.get("chats_done", 0) + 1


def _skip_failing_chat(st: dict, ctx: Ctx) -> bool:
    """One bad chat (odd data, a bug) shouldn't stop the rest: after a couple of tries, move on."""
    if not st.get("chats_todo"):
        return False
    chat_id = st["chats_todo"][0]
    failures = st.setdefault("chat_failures", {})
    failures[chat_id] = failures.get(chat_id, 0) + 1
    if failures[chat_id] < CHAT_MAX_FAILURES:
        return False
    st["chats_todo"].pop(0)
    st["chats_done"] = st.get("chats_done", 0) + 1
    ctx.bump("chats_failed")
    return True


def _finish(st: dict) -> None:
    st["status"] = "done"
    st["phase"] = "done"
    st["finished_at"] = iso_z(now())


STEPS = {"mail": _mail_step, "discover": _discover_step, "chats": _chat_step}


# ---------------------------------------------------------------- slice


def run_slice(budget_seconds: float = SLICE_SECONDS) -> dict | None:
    """Do a few minutes of backfill, saving progress after every step."""
    s = SessionLocal()
    client = None
    try:
        st = current(s)
        s.commit()
        if not st or st["status"] != "running":
            return st
        client = m365_client()
        me = load_identity(s, client)
        ctx = Ctx(s=s, client=client, me=me, excl=load_exclusions_for(s))
        deadline = time.monotonic() + budget_seconds
        seen = client.calls
        st["slices"] = st.get("slices", 0) + 1
        while st["status"] == "running" and time.monotonic() < deadline:
            fresh = get_state(s, REQUEST_KEY) or {}
            if fresh.get("requested_at") != st["requested_at"] or fresh.get("cancelled"):
                break
            phase = st["phase"]
            # Steps advance the mail window or change the chat queue in place.
            checkpoint = copy.deepcopy(st)
            try:
                if getattr(client, "direct", False) and (phase != "mail" or parse_dt(st["mail_floor"]) <= parse_dt(st["target"])):
                    _finish(st)  # no chat history with direct sign-in
                else:
                    STEPS[phase](ctx, st)
                _apply(s, ctx)
                st["consecutive_errors"] = 0
                _save(s, st, ctx, client.calls - seen)
            except Exception as e:
                s.rollback()
                st = checkpoint
                ctx.touched.clear()
                ctx.stats.clear()
                log.exception("history: %s step failed", phase)
                st["errors"] = st.get("errors", 0) + 1
                st["consecutive_errors"] = st.get("consecutive_errors", 0) + 1
                st["last_error"] = f"{phase}: {str(e)[:300]}"
                if phase == "chats" and _skip_failing_chat(st, ctx):
                    st["consecutive_errors"] = 0
                elif st["consecutive_errors"] >= MAX_CONSECUTIVE_ERRORS:
                    st["status"] = "error"
                    st["finished_at"] = iso_z(now())
                _save(s, st, ctx, client.calls - seen)
            seen = client.calls
            if st["consecutive_errors"]:
                break  # back off until the next slice
        return st
    finally:
        if client:
            client.close()
        s.close()


def _apply(s: Session, ctx: Ctx) -> None:
    """Fold what was just fetched into projects, conversations and name crimes."""
    if ctx.touched:
        items = s.query(Item).filter(Item.thread_key.in_(ctx.touched)).all()
        assign_items(s, items, active_projects(s))
        s.flush()
        rebuild_threads(s, ctx.touched)
        ctx.touched.clear()
    s.flush()
    scan_crimes(s)


def _save(s: Session, st: dict, ctx: Ctx, new_calls: int) -> None:
    """Commit the step's work and its progress together."""
    stats = dict(st.get("stats") or {})
    for k, v in ctx.stats.items():
        if isinstance(v, (int, float)):
            stats[k] = stats.get(k, 0) + v
    ctx.stats.clear()
    key = "graph_calls" if getattr(ctx.client, "direct", False) else "proxy_calls"
    stats[key] = stats.get(key, 0) + new_calls
    st["stats"] = stats
    st["updated_at"] = iso_z(now())
    # A copy, so SQLAlchemy sees the JSON change rather than the same mutated object.
    set_state(s, STATE_KEY, copy.deepcopy(st))
    s.commit()
