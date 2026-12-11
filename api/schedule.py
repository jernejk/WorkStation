"""Schedule endpoints (#11): Remind me, Block time, and the Scheduled and Due now lists. See saw/schedule.py."""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saw import schedule as sch
from saw.config import settings
from saw.db import SessionLocal
from saw.mcp import McpClient
from saw.models import Thread
from saw.text import aware, fix_teams_link

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/schedule")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fail(e: sch.ScheduleError):
    raise HTTPException(e.status, str(e)) from e


def _client(timeout: float = 60) -> McpClient | None:
    try:
        return McpClient(settings.proxy_url, timeout=timeout) if settings.proxy_url else None
    except Exception:  # noqa: BLE001 - not set up: nothing to ask
        return None


def _with_links(s: Session, items: list[dict]) -> list[dict]:
    """Each item's conversation link and channel, for Open in Teams or Outlook."""
    keys = {i["thread"] for i in items if i["thread"]}
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_(list(keys)))} if keys else {}
    for i in items:
        t = threads.get(i["thread"])
        i["web_url"], i["channel"] = (fix_teams_link(t.web_url), t.source) if t else (None, None)
    return items


@router.get("")
def lists(s: Session = Depends(db)):
    """Due now (reminders whose time has come, until I act on them) and Upcoming (reminders and blocks still to come)."""
    now = _now()
    # Blocks moved or deleted in Outlook since they were booked; not while a booking is under way (it'd race it).
    if sch.LOCK.acquire(blocking=False):
        try:
            if sch.reconcile(s, now):
                s.commit()
        finally:
            sch.LOCK.release()
    return {"due": _with_links(s, [sch.item_out(r, now) for r in sch.due_now(s, now)]),
            "upcoming": _with_links(s, [sch.item_out(r, now) for r in sch.upcoming(s, now)]),
            "later": sch.later_options(now), "notifications": settings.schedule_reminder_notifications}


@router.get("/options")
def options(thread: str, followup: int | None = None, s: Session = Depends(db)):
    """What the Schedule panel needs for a conversation (or one item in it): a suggested time, the fixed choices, any
    reminder already set, and Block time's length, people and whether it can book. Asks no one anything."""
    try:
        return sch.options(s, thread, followup, _now())
    except sch.ScheduleError as e:
        _fail(e)


class RemindIn(BaseModel):
    thread: str
    at: datetime
    tz: str | None = None
    source: str = "manual"
    note: str | None = None
    followup_id: int | None = None
    person: str | None = None


@router.put("/remind")
def remind(body: RemindIn, s: Session = Depends(db)):
    """Set or move the reminder for a conversation or an item: kept in WorkStation, nothing sent anywhere."""
    now = _now()
    with sch.LOCK:
        try:
            r = sch.remind(s, body.thread, body.at, body.tz, body.source, body.note, body.followup_id, body.person, now)
        except sch.ScheduleError as e:
            _fail(e)
        s.commit()
    return sch.item_out(r, now)


class LaterIn(BaseModel):
    at: datetime


@router.post("/{item_id}/later")
def later(item_id: int, body: LaterIn, s: Session = Depends(db)):
    """Remind me later."""
    now = _now()
    try:
        r = sch.later(s, sch.get(s, item_id), body.at, now)
    except sch.ScheduleError as e:
        _fail(e)
    s.commit()
    return sch.item_out(r, now)


@router.post("/{item_id}/done")
def done(item_id: int, s: Session = Depends(db)):
    now = _now()
    try:
        r = sch.finish(s, sch.get(s, item_id), now)
    except sch.ScheduleError as e:
        _fail(e)
    s.commit()
    return sch.item_out(r, now)


@router.post("/{item_id}/cancel")
def cancel(item_id: int, s: Session = Depends(db)):
    """Cancel a reminder. (A block comes off the calendar with delete.)"""
    now = _now()
    try:
        r = sch.cancel(s, sch.get(s, item_id), now)
    except sch.ScheduleError as e:
        _fail(e)
    s.commit()
    return sch.item_out(r, now)


@router.get("/slots")
def slots(thread: str, minutes: int, with_: list[str] = Query(default=[], alias="with"), followup: int | None = None,
          s: Session = Depends(db)):
    """Free slots for a block of ``minutes``, with the chosen colleagues' free/busy when that's on (read now, never
    stored). Works with booking off too: a slot can always be copied as a proposal."""
    client = _client(30) if with_ and settings.schedule_other_availability else None
    try:
        return sch.slots(s, client, thread, minutes, with_[:sch.MAX_PEOPLE], followup, _now())
    except sch.ScheduleError as e:
        _fail(e)
    finally:
        if client:
            client.close()


class BlockIn(BaseModel):
    thread: str
    start: datetime
    end: datetime
    followup_id: int | None = None
    note: str | None = None
    person: str | None = None
    source: str = "manual"


@router.post("/block")
def block(body: BlockIn, s: Session = Depends(db)):
    """Book a block on my own calendar, if Settings → Scheduling → Book blocks is on: no one invited. The request id is
    saved before anything is sent, so a retry can't book it twice; one booking at a time."""
    with sch.LOCK:
        return _block(body, s)


def _block(body: BlockIn, s: Session):
    now = _now()
    try:
        r = sch.prepare_block(s, body.thread, body.start, body.end, body.followup_id, body.note, body.person,
                              body.source, now)
    except sch.ScheduleError as e:
        _fail(e)
    s.commit()
    client = _client()
    if client is None:
        if not getattr(r, "retry", False):  # a fresh one: nothing was sent. An unconfirmed earlier try stays open.
            r.state, r.tried_at = "cancelled", None
        s.commit()
        raise HTTPException(400, "WorkStation isn't connected to Microsoft 365 yet: set up the connection in Settings.")
    try:
        r, entry, warnings = sch.book(s, client, r, clock=_now)
    except sch.ScheduleError as e:
        s.commit()  # the block is marked cancelled; the connector may have refused for good (saw/schedule.py)
        _fail(e)
    finally:
        client.close()
    s.commit()
    out = sch.item_out(r, _now(), booked_at=aware(entry.at))  # Undo runs from when Outlook answered
    return {"item": out, "action_id": entry.id, "undo_until": out["undo_until"], "warnings": warnings}


def _unbook(item_id: int, s: Session, undo: bool):
    with sch.LOCK:  # a second click waits, then finds it already gone
        return _unbook_now(item_id, s, undo)


def _unbook_now(item_id: int, s: Session, undo: bool):
    now = _now()
    client = _client()
    if client is None:
        raise HTTPException(400, "WorkStation isn't connected to Microsoft 365, so delete it in Outlook.")
    try:
        entry = sch.unbook(s, client, sch.get(s, item_id), now, undo=undo)
    except sch.ScheduleError as e:
        _fail(e)
    except Exception as e:  # noqa: BLE001 - the connector's own error
        log.warning("taking a block off the calendar failed (%s)", type(e).__name__)  # not its message: it may name people
        raise HTTPException(502, f"Outlook didn't delete it: {str(e)[:200]}. Delete it in Outlook.") from e
    finally:
        client.close()
    s.commit()
    return {"deleted": True, "action_id": entry.id}


@router.post("/{item_id}/undo")
def undo(item_id: int, s: Session = Depends(db)):
    """Undo a booking within a few minutes: the block comes off the calendar, if it's still as booked."""
    return _unbook(item_id, s, undo=True)


@router.post("/{item_id}/delete")
def delete(item_id: int, s: Session = Depends(db)):
    """Delete block: take a block WorkStation booked off the calendar, if no one's been added and it hasn't changed."""
    return _unbook(item_id, s, undo=False)
