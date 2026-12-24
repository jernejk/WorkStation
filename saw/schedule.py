"""Schedule (#11): reminders to come back to a conversation, and blocks of time booked on my own calendar.

**Remind me** is WorkStation's own: a row here, nothing in Microsoft 365. The desktop app's tick (desktop/launcher.py)
claims due reminders once (``claim_due``) and shows a Windows notification; the app lists them in Due now until I act
on them. If WorkStation wasn't running when one fell due, the first tick after it starts catches up.

**Block time** books one Busy event on my own calendar through the Work IQ Calendar connector, only when Settings →
Scheduling → Book blocks is on (``settings.schedule_calendar_blocks``, off by default) and I've clicked Book. No one is
invited and there's no online meeting (``McpClient.block_event`` builds the arguments itself). The title is "Focus
time" and the body empty, unless I've asked for the item in the title or its context in the body: the connector can't
mark an event private, and people who can see my calendar may see both. Each booking is logged in Done for you, can be
undone for UNDO_WINDOW, and later deleted from the Scheduled list; both only while the event is as it was booked (no
one added, same time and title), so deleting it never sends anyone a cancellation.

**When**: a suggestion comes from the analysis's follow-up cue (``thread.follow_up``, saw/analyse.py) or an open item's
due date, worked out by saw/schedule_dates.py; slots come from the calendar WorkStation collects, inside my working
hours, with colleagues' free/busy read only while I'm choosing (saw/availability.py: status only, never stored).
"""

import html
import logging
import re
import threading
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, and_, func, or_
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import availability, org
from .actions import ActionLog, record
from .config import settings
from .db import Base
from .followup import Followup, hidden_items, is_hidden
from .mcp import McpError, McpToolError
from .models import Event, Item, Thread
from .patterns import BACK_TO_BACK, BLOCKING, _merge, _work_window
from .schedule_dates import resolve, working
from .state import get_state, set_state
from .text import aware, iso_z, parse_dt

log = logging.getLogger(__name__)

KINDS = ("remind", "block")
SOURCES = ("suggested", "preset", "manual")
LENGTHS = (15, 30, 45, 60, 90, 120)  # minutes a block can be
UNDO_WINDOW = timedelta(minutes=10)
LEAD = timedelta(minutes=30)  # a slot starts at least this far ahead
STEP = timedelta(minutes=15)  # slots start on the quarter hour
PER_DAY = 2  # slots offered from one day, so the three spread out
NEAR = timedelta(minutes=30)  # a meeting this close to a slot is its reason ("before your 11:00")
MAX_PEOPLE = 3  # colleagues whose availability is shown at once
BLOCK_TITLE = "Focus time"
TITLE_MAX = 60
UNSUPPORTED_KEY = "schedule.block_unsupported"  # the connector refused a block with no one invited
# One change to reminders and blocks at a time (the API takes it): two clicks can't book two blocks, or make two
# reminders for one conversation. This process is the only one that writes them.
LOCK = threading.Lock()


class ScheduleError(Exception):
    """Something asked for that can't be done; the message says why. ``status``: the HTTP status, ``data``: more for
    the page (e.g. other free slots when the chosen one was taken)."""

    def __init__(self, message: str, status: int = 400, data: dict | None = None):
        super().__init__(message)
        self.status = status
        self.data = data or {}


class ScheduledItem(Base):
    """A reminder (kind remind) or a block on my calendar (kind block), for a conversation or one item in it.

    thread_key isn't a foreign key: a reminder outlives its conversation (title and note are kept), and survives the
    conversation being rebuilt under the same key. state: booking (a block being booked: its request id is saved first,
    so a retry can't book it twice), pending, done, cancelled. A pending reminder is due once start_at has passed;
    notified_at says the desktop app has shown it. tried_at: when a block was last sent to Outlook, or saved to be sent
    (it's saved before anything is sent, so a crash can't lose it; cleared if it never was). From then on an event
    carrying its request id (as transactionId) may turn up on the calendar, confirmed or not."""

    __tablename__ = "scheduled_item"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), index=True)
    thread_key: Mapped[str | None] = mapped_column(String(512), index=True)
    followup_id: Mapped[int | None] = mapped_column(ForeignKey("followup.id", ondelete="SET NULL"), index=True)
    title: Mapped[str | None] = mapped_column(Text)  # the conversation's title when it was set
    note: Mapped[str | None] = mapped_column(Text)  # what to do then
    person: Mapped[str | None] = mapped_column(String(320))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tz: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    source: Mapped[str | None] = mapped_column(String(10))  # suggested | preset | manual
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_id: Mapped[str | None] = mapped_column(Text)
    event_link: Mapped[str | None] = mapped_column(Text)
    event_title: Mapped[str | None] = mapped_column(Text)  # what it was booked as, to spot a change in Outlook
    request_id: Mapped[str | None] = mapped_column(String(64), unique=True)  # also the booking's transactionId
    action_id: Mapped[int | None] = mapped_column(Integer)  # its Done for you entry
    tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- time


def zone() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def reminder_time() -> time:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", settings.schedule_reminder_time or "")
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        return time(int(m[1]), int(m[2]))
    return time(9, 0)


def at(day: date, tz: ZoneInfo | None = None) -> datetime:
    """A reminder on this day, at the reminder time, in my time zone. A time a clock change skips (in the small hours)
    becomes the real time it lands on; a repeated one is its first."""
    tz = tz or zone()
    return datetime.combine(day, reminder_time(), tz).astimezone(timezone.utc).astimezone(tz)


def _zone_name(name: str | None) -> str:
    if name:
        try:
            ZoneInfo(name)
            return name
        except Exception:  # noqa: BLE001 - not a zone this machine knows: mine instead
            pass
    return settings.timezone


def _when(value) -> datetime | None:
    """A time with its offset. One without ("2027-01-03T09:00") is refused rather than read as UTC, which would put a
    9:00 reminder at 7:00 PM in Brisbane."""
    if not isinstance(value, datetime):
        try:
            value = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    return value if value.tzinfo is not None and value.utcoffset() is not None else None


def _iso(dt: datetime | None) -> str | None:
    return aware(dt).astimezone(timezone.utc).isoformat() if dt else None


def presets(now: datetime) -> list[dict]:
    """Remind me's fixed choices: my next working day and the start of next week, at the reminder time."""
    tz = zone()
    today = now.astimezone(tz).date()
    nxt = working(today + timedelta(days=1), settings.work_days)
    week = working(today + timedelta(days=7 - today.weekday()), settings.work_days)
    return [
        {"key": "tomorrow", "label": "Tomorrow" if nxt == today + timedelta(days=1) else "Next working day",
         "at": at(nxt, tz).isoformat()},
        {"key": "next_week", "label": "Next Monday" if week.weekday() == 0 else "Next week", "at": at(week, tz).isoformat()},
    ]


def later_options(now: datetime) -> list[dict]:
    """Remind me later, on a reminder that's due."""
    hour = (now + timedelta(hours=1)).replace(second=0, microsecond=0)
    return [{"key": "hour", "label": "In an hour", "at": hour.isoformat()}, *presets(now)]


# ---------------------------------------------------------------- reading


def item_out(r: ScheduledItem, now: datetime, booked_at: datetime | None = None) -> dict:
    """A reminder or block for the page. ``booked_at``: when Outlook confirmed the block, just now (the Undo deadline
    runs from it, as ``unbook`` checks it)."""
    start, end, made = aware(r.start_at), aware(r.end_at), aware(booked_at or r.created_at)
    # Undo only for a block Outlook said it made (its event id): there's nothing else WorkStation could take back.
    undo_until = made + UNDO_WINDOW if r.kind == "block" and made and r.state == "pending" and r.event_id else None
    return {
        "id": r.id, "kind": r.kind, "thread": r.thread_key, "followup_id": r.followup_id, "title": r.title,
        "note": r.note, "person": r.person, "start": _iso(start), "end": _iso(end), "tz": r.tz, "state": r.state,
        "source": r.source, "due": r.kind == "remind" and r.state == "pending" and start <= now,
        "past": r.kind == "block" and end is not None and end <= now, "notified": r.notified_at is not None,
        "event_link": r.event_link, "event_title": r.event_title,
        "undo_until": _iso(undo_until) if undo_until and undo_until > now else None,
    }


def get(s: Session, item_id: int) -> ScheduledItem:
    r = s.get(ScheduledItem, item_id)
    if r is None:
        raise ScheduleError("That reminder or block isn't in WorkStation any more.", 404)
    return r


def due_now(s: Session, now: datetime) -> list[ScheduledItem]:
    """Reminders whose time has come, until I act on them."""
    return (s.query(ScheduledItem).filter(ScheduledItem.kind == "remind", ScheduledItem.state == "pending",
                                          ScheduledItem.start_at <= now).order_by(ScheduledItem.start_at).all())


def upcoming(s: Session, now: datetime, limit: int = 100) -> list[ScheduledItem]:
    """Reminders still to come and blocks not yet over, soonest first (past ones filtered out before the limit). A block
    Outlook hasn't confirmed ("booking") is listed too, so a booking that may be on the calendar is never out of sight."""
    still = or_(and_(ScheduledItem.kind == "remind", ScheduledItem.state == "pending", ScheduledItem.start_at > now),
                and_(ScheduledItem.kind == "block", ScheduledItem.state.in_(("pending", "booking")),
                     func.coalesce(ScheduledItem.end_at, ScheduledItem.start_at) > now))
    return s.query(ScheduledItem).filter(still).order_by(ScheduledItem.start_at).limit(limit).all()


def pending_for(s: Session, keys: list[str], now: datetime) -> dict[str, ScheduledItem]:
    """The next reminder or block for each of these conversations, for the pill on its card."""
    out: dict[str, ScheduledItem] = {}
    keys = list(dict.fromkeys(k for k in keys if k))
    for i in range(0, len(keys), 500):
        rows = (s.query(ScheduledItem).filter(ScheduledItem.thread_key.in_(keys[i:i + 500]), ScheduledItem.state == "pending")
                .order_by(ScheduledItem.start_at))
        for r in rows:
            if r.kind == "block" and (aware(r.end_at) or aware(r.start_at)) <= now:
                continue
            out.setdefault(r.thread_key, r)
    return out


def parked(s: Session, now: datetime) -> set[str]:
    """Conversations put aside until their reminder: a reminder for the whole conversation, still to come, with nothing
    new from anyone else since it was set. Today leaves them out of Needs you, the last 24 hours and the counts; a new
    message from someone else brings the card back, reminder kept (its pill says when)."""
    rows = (s.query(ScheduledItem.thread_key, ScheduledItem.updated_at, ScheduledItem.created_at)
            .filter(ScheduledItem.kind == "remind", ScheduledItem.state == "pending", ScheduledItem.start_at > now,
                    ScheduledItem.followup_id.is_(None), ScheduledItem.thread_key.isnot(None)).all())
    if not rows:
        return set()
    since = {}
    for key, updated, created in rows:
        set_at = aware(updated or created).astimezone(timezone.utc)
        since[key] = max(since.get(key, set_at), set_at)
    out = set()
    for key in {k for (k,) in s.query(Thread.key).filter(Thread.key.in_(list(since)))}:
        # Anything from someone else since it was set brings it back, even if I've replied since.
        if s.query(Item.id).filter(Item.thread_key == key, Item.from_me.is_(False), Item.ts > since[key]).first() is None:
            out.add(key)
    return out


# ---------------------------------------------------------------- suggestions


def suggestion(s: Session, t: Thread, now: datetime) -> dict | None:
    """When to follow up, from the conversation's own words, or else from an open item's due date; None if neither
    gives a day still to come (or Settings → Scheduling → Suggested dates is off)."""
    if not settings.schedule_suggested_dates:
        return None
    tz = zone()
    cue = t.follow_up if isinstance(t.follow_up, dict) else None
    said = _when(cue.get("said_at")) if cue else None
    if cue and said and cue.get("when"):
        c = resolve(cue["when"], said.astimezone(tz).date(), settings.work_days)
        if c and at(c.day, tz) > now:
            return {"basis": "cue", "at": at(c.day, tz).isoformat(), "day": c.day.isoformat(), "assumed": c.assumed,
                    "why": c.why, "words": cue["when"], "quote": cue.get("quote"), "who": cue.get("who"),
                    "from_me": bool(cue.get("from_me")), "said_at": said.isoformat(), "action": cue.get("action")}
    aside = hidden_items(s, [t.key])
    anchor = (aware(t.last_ts) or now).astimezone(tz).date()
    best = None
    for lst, field in (("asks", "asks"), ("mine", "my_commitments")):
        for a in getattr(t, field) or []:
            if not isinstance(a, dict) or not a.get("due") or is_hidden(aside, t.key, lst, a):
                continue
            c = resolve(str(a["due"]), anchor, settings.work_days, deadline=True)
            if c and at(c.day, tz) > now and (best is None or c.day < best[0].day):
                best = (c, a)
    if best:
        c, a = best
        return {"basis": "due", "at": at(c.day, tz).isoformat(), "day": c.day.isoformat(), "assumed": c.assumed,
                "why": c.why, "words": str(a["due"]), "item": a.get("text"), "who": a.get("from")}
    return None


def _open_items(s: Session, t: Thread) -> list[tuple[str, dict]]:
    aside = hidden_items(s, [t.key])
    return [(lst, a) for lst, field in (("asks", "asks"), ("mine", "my_commitments"))
            for a in getattr(t, field) or [] if isinstance(a, dict) and a.get("text") and not is_hidden(aside, t.key, lst, a)]


def estimate(s: Session, t: Thread, f: Followup | None = None) -> tuple[int, bool, bool]:
    """(minutes, focus, estimated): the item's estimate, or the first open item's, or the default length."""
    if f is not None and f.minutes in LENGTHS:
        return f.minutes, bool(f.focus), True
    if f is None:
        for _, a in _open_items(s, t):
            if a.get("minutes") in LENGTHS:
                return a["minutes"], bool(a.get("focus")), True
    default = settings.schedule_block_minutes
    return min(LENGTHS, key=lambda m: abs(m - default)), bool(f.focus) if f is not None else False, False


def _tokens(name: str | None) -> frozenset:
    return frozenset(re.findall(r"[a-z0-9']+", (name or "").lower()))


def people(s: Session, t: Thread, person: str | None = None) -> list[dict]:
    """Everyone in the conversation but me, each marked internal or not (only colleagues' availability is read). The
    one chosen by default: ``person`` (who asked, or who said they would), matched to exactly one participant by name
    in any order ("Okafor, Hannah" is Hannah Okafor), or else the only other person in it."""
    me = ((get_state(s, "me") or {}).get("email") or "").lower()
    out: list[dict] = []
    for p in t.participants or []:
        email = str((p or {}).get("email") or "").strip().lower()
        if not email or "@" not in email or email == me or any(x["email"] == email for x in out):
            continue
        kind, org_name = org.classify(email)
        out.append({"name": (p or {}).get("name") or email, "email": email, "org": kind, "org_name": org_name,
                    "checkable": kind == "internal", "default": False})
    want = _tokens(person)
    hits = [x for x in out if want and _tokens(x["name"]) == want] if want else []
    chosen = hits[0] if len(hits) == 1 else out[0] if len(out) == 1 and not want else None
    if chosen:
        chosen["default"] = True
    return out


def options(s: Session, thread_key: str, followup_id: int | None, now: datetime) -> dict:
    """Everything the Schedule panel needs for one conversation (or one item in it), without asking anyone anything."""
    t = s.get(Thread, thread_key)
    if t is None:
        raise ScheduleError("That conversation isn't in WorkStation any more.", 404)
    f = s.get(Followup, followup_id) if followup_id else None
    if followup_id and (f is None or f.thread_key != thread_key):
        raise ScheduleError("That item isn't in this conversation any more.", 404)
    pending = (s.query(ScheduledItem).filter(ScheduledItem.thread_key == thread_key, ScheduledItem.state == "pending",
                                             ScheduledItem.kind == "remind",
                                             ScheduledItem.followup_id == followup_id if followup_id else ScheduledItem.followup_id.is_(None))
               .order_by(ScheduledItem.start_at).first())
    minutes, focus, estimated = estimate(s, t, f)
    cue = t.follow_up if isinstance(t.follow_up, dict) else {}
    items = _open_items(s, t)
    person = f.person if f else (cue.get("who") or next((a.get("from") for lst, a in items if lst == "asks" and a.get("from")), None))
    note = (f.text if f else None) or cue.get("action") or (items[0][1]["text"] if items else None)
    blocked = get_state(s, UNSUPPORTED_KEY)
    return {
        "thread": thread_key, "followup_id": followup_id, "title": t.title, "note": note, "person": person,
        "tz": settings.timezone, "reminder_time": reminder_time().strftime("%H:%M"), "now": now.isoformat(),
        "suggestion": suggestion(s, t, now), "presets": presets(now),
        "pending": item_out(pending, now) if pending else None,
        "block": {
            "can_book": bool(settings.schedule_calendar_blocks and settings.m365_connected and not blocked),
            # Why Book is off: the setting, the connector refused a block with no one invited, or not connected yet.
            "off_reason": ("setting" if not settings.schedule_calendar_blocks else "unsupported" if blocked
                           else "not_connected" if not settings.m365_connected else None),
            "unsupported": (blocked or {}).get("error"),
            "minutes": minutes, "focus": focus, "estimated": estimated, "lengths": list(LENGTHS),
            "title": _block_title(note), "details": bool(settings.schedule_block_details),
            "availability": bool(settings.schedule_other_availability and settings.m365_connected),
            "people": people(s, t, person), "max_people": MAX_PEOPLE,
            "due": _due_day(s, t, f),
        },
        "show": {"suggestions": bool(settings.schedule_suggested_dates), "estimates": bool(settings.schedule_time_estimates)},
    }


def _due_day(s: Session, t: Thread, f: Followup | None) -> str | None:
    """The day the item is due, if one can be read from it: slots are only offered before the end of it."""
    tz = zone()
    anchor = (aware(t.last_ts) or datetime.now(timezone.utc)).astimezone(tz).date()
    dues = [f.due] if f is not None else [a.get("due") for _, a in _open_items(s, t)]
    days = [c.day for d in dues if d for c in [resolve(str(d), anchor, None)] if c]
    return min(days).isoformat() if days else None


# ---------------------------------------------------------------- reminders


def remind(s: Session, thread_key: str, when: datetime, tz: str | None = None, source: str = "manual",
           note: str | None = None, followup_id: int | None = None, person: str | None = None,
           now: datetime | None = None) -> ScheduledItem:
    """Set (or move) the reminder for a conversation, or one item in it. One pending reminder each."""
    now = now or datetime.now(timezone.utc)
    if source not in SOURCES:
        raise ScheduleError(f"Unknown source: {source}", 422)
    when = _when(when)
    if when is None:
        raise ScheduleError("A reminder needs a date and time, with its time zone.", 422)
    if when < now - timedelta(minutes=1):
        raise ScheduleError("That time has passed. Choose a time still to come.", 422)
    t = s.get(Thread, thread_key)
    if t is None:
        raise ScheduleError("That conversation isn't in WorkStation any more.", 404)
    f = s.get(Followup, followup_id) if followup_id else None
    if followup_id and (f is None or f.thread_key != thread_key):
        raise ScheduleError("That item isn't in this conversation any more.", 404)
    r = (s.query(ScheduledItem).filter(ScheduledItem.kind == "remind", ScheduledItem.state == "pending",
                                       ScheduledItem.thread_key == thread_key,
                                       ScheduledItem.followup_id == followup_id if followup_id else ScheduledItem.followup_id.is_(None))
         .first())
    if r is None:
        r = ScheduledItem(kind="remind", thread_key=thread_key, followup_id=followup_id, created_at=now)
        s.add(r)
    r.title = t.title
    r.note = (note or "").strip()[:500] or (f.text if f else None)
    r.person = (person or "").strip()[:320] or (f.person if f else None)
    r.start_at, r.end_at, r.tz = when.astimezone(timezone.utc), None, _zone_name(tz)
    r.state, r.source, r.notified_at, r.updated_at = "pending", source, None, now
    s.flush()
    return r


def finish(s: Session, r: ScheduledItem, now: datetime | None = None) -> ScheduledItem:
    """Done: I've followed up."""
    if r.state != "pending":
        raise ScheduleError("It's already been dealt with.", 409)
    r.state, r.updated_at = "done", now or datetime.now(timezone.utc)
    return r


def cancel(s: Session, r: ScheduledItem, now: datetime | None = None) -> ScheduledItem:
    """Cancel a reminder. A block is deleted from the calendar instead (``unbook``)."""
    if r.kind != "remind":
        raise ScheduleError("Delete a block with Delete block, so it comes off your calendar too.", 400)
    if r.state != "pending":
        raise ScheduleError("It's already been dealt with.", 409)
    r.state, r.updated_at = "cancelled", now or datetime.now(timezone.utc)
    return r


def later(s: Session, r: ScheduledItem, until: datetime, now: datetime | None = None) -> ScheduledItem:
    """Remind me later: the same reminder, at a new time, shown again then."""
    now = now or datetime.now(timezone.utc)
    until = _when(until)
    if r.kind != "remind":
        raise ScheduleError("Only a reminder can be put off.", 400)
    if r.state not in ("pending",):
        raise ScheduleError("It's already been dealt with.", 409)
    if until is None or until <= now:
        raise ScheduleError("Choose a time still to come, with its time zone.", 422)
    r.start_at, r.notified_at, r.source, r.updated_at = until.astimezone(timezone.utc), None, "manual", now
    return r


def claim_due(s: Session, now: datetime | None = None) -> list[ScheduledItem]:
    """The reminders that have just fallen due, each claimed once (notified_at set by a conditional update, so two ticks
    can't both show it). The caller commits, then shows them: a reminder may be missed, never shown twice."""
    now = now or datetime.now(timezone.utc)
    rows = (s.query(ScheduledItem).filter(ScheduledItem.kind == "remind", ScheduledItem.state == "pending",
                                          ScheduledItem.notified_at.is_(None), ScheduledItem.start_at <= now)
            .order_by(ScheduledItem.start_at).all())
    claimed = []
    for r in rows:
        # Still as it was read: not put off, done or cancelled meanwhile (a snooze must still be shown when it's due).
        n = (s.query(ScheduledItem).filter(ScheduledItem.id == r.id, ScheduledItem.notified_at.is_(None),
                                           ScheduledItem.state == "pending", ScheduledItem.start_at <= now)
             .update({ScheduledItem.notified_at: now}, synchronize_session=False))
        if n:
            claimed.append(r)
    return claimed


def notification(claimed: list[ScheduledItem], now: datetime) -> tuple[str, str] | None:
    """(title, message) for the Windows notification: one reminder, or one summary for several (after WorkStation was
    off). Only what I wrote and the conversation's title, which stay on this PC."""
    if not claimed:
        return None
    if len(claimed) == 1:
        r = claimed[0]
        who = f": {r.person}" if r.person else ""
        return f"Follow up{who}", (r.note or r.title or "A reminder you set in WorkStation")[:240]
    late = sum(1 for r in claimed if now - aware(r.start_at) > timedelta(minutes=5))
    first = "; ".join((r.note or r.title or "a reminder")[:60] for r in claimed[:3])
    head = f"{len(claimed)} reminders came due" + (" while WorkStation was off" if late == len(claimed) else "")
    return head, f"{first}{'…' if len(claimed) > 3 else ''}. They're in Due now."


# ---------------------------------------------------------------- slots


def _events(s: Session, start: datetime, end: datetime) -> list[Event]:
    return s.query(Event).filter(Event.start < end, Event.end > start, Event.cancelled.is_(False)).all()


def _blocking(e: Event) -> bool:
    return (e.show_as or "busy").lower() in BLOCKING and (e.response or "").lower() != "declined"


def _busy(events: list[Event]) -> list[tuple[datetime, datetime]]:
    return _merge([(aware(e.start), aware(e.end)) for e in events if _blocking(e)])


def _gaps(lo: datetime, hi: datetime, busy: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Free time between lo and hi, keeping BACK_TO_BACK clear around anything busy."""
    out, cur = [], lo
    for a, b in busy:
        a, b = a - BACK_TO_BACK, b + BACK_TO_BACK
        if b <= cur:
            continue
        if a >= hi:
            break
        if a > cur:
            out.append((cur, min(a, hi)))
        cur = max(cur, b)
        if cur >= hi:
            break
    if cur < hi:
        out.append((cur, hi))
    return out


def _ceil(dt: datetime, step: timedelta = STEP) -> datetime:
    secs = step.total_seconds()
    return datetime.fromtimestamp(-(-dt.timestamp() // secs) * secs, tz=timezone.utc)


def _statuses(avail: dict | None, emails: list[str], a: datetime, b: datetime) -> dict[str, str]:
    if not avail:
        return {}
    return {e: (avail[e].status(a, b) if e in avail else availability.UNKNOWN) for e in emails}


def _all_free(statuses: dict[str, str]) -> bool:
    """Everyone whose calendar could be read is free (someone whose couldn't doesn't count against a slot)."""
    known = [v for v in statuses.values() if v != availability.UNKNOWN]
    return bool(known) and all(v == availability.FREE for v in known)


def window(now: datetime, due_day: date | None = None) -> tuple[datetime, datetime]:
    """Where slots are looked for: from LEAD ahead to the look-ahead (no further than the calendar collected), or the
    end of the day it's due if that's sooner."""
    start = _ceil(now + LEAD)
    days = max(1, min(settings.schedule_block_horizon_days, settings.calendar_future_days))
    end = now + timedelta(days=days)
    if due_day:
        due_end = datetime.combine(due_day + timedelta(days=1), time(0), zone())
        if start < due_end < end:
            end = due_end
    return start, end


def find_slots(s: Session, minutes: int, now: datetime, due_day: date | None = None, avail: dict | None = None,
               chosen: list[str] = (), limit: int = 3) -> list[dict]:
    """Up to ``limit`` free slots of ``minutes`` in my working hours, from the calendar WorkStation has collected:
    where everyone chosen is free first, then the soonest, at most PER_DAY from one day. Each says why it's a good
    time and, with ``avail``, each chosen colleague's status then."""
    if minutes not in LENGTHS:
        raise ScheduleError(f"A block can be {', '.join(map(str, LENGTHS))} minutes.", 422)
    tz = zone()
    length = timedelta(minutes=minutes)
    start, end = window(now, due_day)
    events = _events(s, start - timedelta(hours=12), end + timedelta(hours=12))
    busy = _busy(events)
    chosen = [e.lower() for e in chosen]
    cands = []
    d = start.astimezone(tz).date()
    while d <= end.astimezone(tz).date():
        if d.weekday() in settings.work_days:
            first, last = _work_window(d, tz)
            lo, hi = max(first, start), min(last, end)
            gaps = _gaps(lo, hi, busy) if lo < hi else []
            longest = max((b - a for a, b in gaps), default=timedelta(0))
            for a, b in gaps:
                starts, t0 = [], _ceil(a)
                while t0 + length <= b:
                    starts.append(t0)
                    t0 += STEP
                if not starts:
                    continue
                pick = next((x for x in starts if chosen and avail and _all_free(_statuses(avail, chosen, x, x + length))),
                            starts[0])
                cands.append({"start": pick, "end": pick + length, "first": pick == first,
                              "longest": b - a == longest and b - a >= 2 * length,
                              "people": _statuses(avail, chosen, pick, pick + length)})
        d += timedelta(days=1)

    def everyone(c: dict) -> bool:
        return _all_free(c["people"])

    cands.sort(key=lambda c: (not everyone(c), c["start"]))
    out, per_day = [], {}
    for c in cands:
        day = c["start"].astimezone(tz).date()
        if per_day.get(day, 0) >= PER_DAY:
            continue
        per_day[day] = per_day.get(day, 0) + 1
        out.append({"start": c["start"].isoformat(), "end": c["end"].isoformat(), "reason": _reason(c, events),
                    "people": c["people"], "everyone_free": everyone(c)})
        if len(out) >= limit:
            break
    return out


def _reason(c: dict, events: list[Event]) -> dict:
    """Why this slot: before or after something on my calendar, first thing, or my longest free stretch that day."""
    a, b = c["start"], c["end"]
    blocking = [e for e in events if _blocking(e) and not e.all_day]
    nxt = min((aware(e.start) for e in blocking if timedelta(0) <= aware(e.start) - b <= NEAR), default=None)
    prev = max((aware(e.end) for e in blocking if timedelta(0) <= a - aware(e.end) <= NEAR), default=None)
    if nxt:
        return {"kind": "before", "at": nxt.isoformat()}
    if c["first"]:
        return {"kind": "first_thing", "at": None}
    if prev:
        return {"kind": "after", "at": prev.isoformat()}
    if c["longest"]:
        return {"kind": "longest", "at": None}
    return {"kind": "free", "at": None}


def slots(s: Session, client, thread_key: str, minutes: int, with_people: list[str], followup_id: int | None,
          now: datetime) -> dict:
    """Free slots for a block, with the chosen colleagues' availability when that's on and can be read. Everything is
    checked before anyone's calendar is asked about."""
    if minutes not in LENGTHS:
        raise ScheduleError(f"A block can be {', '.join(map(str, LENGTHS))} minutes.", 422)
    t = s.get(Thread, thread_key)
    if t is None:
        raise ScheduleError("That conversation isn't in WorkStation any more.", 404)
    f = s.get(Followup, followup_id) if followup_id else None
    if followup_id and (f is None or f.thread_key != thread_key):
        raise ScheduleError("That item isn't in this conversation any more.", 404)
    due = _due_day(s, t, f)
    known = {p["email"]: p for p in people(s, t, f.person if f else None)}
    chosen = [e.lower() for e in with_people if e.lower() in known and known[e.lower()]["checkable"]][:MAX_PEOPLE]
    state, avail = "none", None
    if chosen and not settings.schedule_other_availability:
        state, chosen = "off", []
    elif chosen and client is None:
        state, chosen = "unavailable", []
    elif chosen:
        start, end = window(now, date.fromisoformat(due) if due else None)
        try:
            avail = availability.read(client, chosen, start, end, now)
            state = "ok"
        except Exception as e:  # noqa: BLE001 - no getSchedule tool, or it failed: my calendar only
            log.info("free/busy unavailable (%s)", type(e).__name__)  # not its message: it may name people
            state, avail, chosen = "unavailable", None, []
    found = find_slots(s, minutes, now, date.fromisoformat(due) if due else None, avail, chosen)
    errors = {e: "not_shared" for e, a in (avail or {}).items() if a.error}
    return {"slots": found, "availability": state, "checked": chosen, "not_shared": sorted(errors), "due": due,
            "minutes": minutes}


# ---------------------------------------------------------------- blocks


def _block_title(item: str | None) -> str:
    if settings.schedule_block_title_detail and item:
        text = f"Focus: {item.strip()}"
        return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1].rstrip() + "…"
    return BLOCK_TITLE


def prepare_block(s: Session, thread_key: str, start: datetime, end: datetime, followup_id: int | None = None,
                  note: str | None = None, person: str | None = None, source: str = "manual",
                  now: datetime | None = None) -> ScheduledItem:
    """Check a block can be booked and save it, with its request id, before anything is sent: the caller commits,
    then calls ``book``."""
    now = now or datetime.now(timezone.utc)
    if not settings.schedule_calendar_blocks:
        raise ScheduleError("Booking blocks is off. Turn it on in Settings → Scheduling, or copy the time instead.", 403)
    blocked = get_state(s, UNSUPPORTED_KEY)
    if blocked:
        raise ScheduleError("Your calendar connector didn't take a block with no one invited, so booking is off: "
                            f"{(blocked.get('error') or '')[:160]}", 409)
    start, end = _when(start), _when(end)
    if not start or not end or end <= start:
        raise ScheduleError("A block needs a start and an end after it.", 422)
    minutes = round((end - start).total_seconds() / 60)
    if minutes not in LENGTHS:
        raise ScheduleError(f"A block can be {', '.join(map(str, LENGTHS))} minutes.", 422)
    if start < now - timedelta(minutes=2):
        raise ScheduleError("That time has passed. Choose another slot.", 422)
    t = s.get(Thread, thread_key)
    if t is None:
        raise ScheduleError("That conversation isn't in WorkStation any more.", 404)
    f = s.get(Followup, followup_id) if followup_id else None
    if followup_id and (f is None or f.thread_key != thread_key):
        raise ScheduleError("That item isn't in this conversation any more.", 404)
    lo, hi = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    for x in s.query(ScheduledItem).filter(ScheduledItem.kind == "block", ScheduledItem.state.in_(("booking", "pending")),
                                           ScheduledItem.start_at < hi, ScheduledItem.end_at > lo):
        if x.state == "booking" and x.thread_key == thread_key and aware(x.start_at) == lo and aware(x.end_at) == hi:
            x.retry = True  # the same booking again, after Outlook didn't confirm it: same request id, so not booked twice
            x.updated_at = now  # a calendar read begun before this try says nothing about it
            return x
        raise ScheduleError("You've already booked a block then (or one is being booked). Choose another time.", 409)
    # This very time for this conversation, booked already (perhaps confirmed only later, by the calendar) and moved in
    # Outlook since, to a time still to come: booking it again would make a second block. One moved to a time that's
    # over is done with, wherever it went.
    for x in s.query(ScheduledItem).filter(ScheduledItem.kind == "block", ScheduledItem.thread_key == thread_key,
                                           ScheduledItem.state == "pending", ScheduledItem.action_id.isnot(None),
                                           ScheduledItem.end_at > now):
        entry = s.get(ActionLog, x.action_id)
        asked = (entry.subject or {}) if entry else {}
        if _when(asked.get("start")) == lo and _when(asked.get("end")) == hi:
            raise ScheduleError("You've booked this time already, and it's been moved in Outlook since: it's in "
                                "Scheduled at its new time. To book this time again, delete it in Outlook first.", 409)
    # This very time for this conversation, sent before but never confirmed, and settled as not made since: tried again
    # with its own request id, so if Outlook made it after all (and it was moved away since, say) it isn't made twice.
    for x in (s.query(ScheduledItem).filter(ScheduledItem.kind == "block", ScheduledItem.thread_key == thread_key,
                                            ScheduledItem.state == "cancelled", ScheduledItem.event_id.is_(None),
                                            ScheduledItem.tried_at.isnot(None))
              .order_by(ScheduledItem.updated_at.desc())):
        if aware(x.start_at) == lo and aware(x.end_at) == hi:
            x.state, x.updated_at, x.retry = "booking", now, True
            return x
    item = (note or "").strip()[:500] or (f.text if f else None)
    r = ScheduledItem(kind="block", thread_key=thread_key, followup_id=followup_id, title=t.title, note=item,
                      person=(person or "").strip()[:320] or (f.person if f else None), start_at=start.astimezone(timezone.utc),
                      end_at=end.astimezone(timezone.utc), tz=settings.timezone, state="booking",
                      source=source if source in SOURCES else "manual", event_title=_block_title(item),
                      request_id=uuid.uuid4().hex, tried_at=now, created_at=now, updated_at=now)
    s.add(r)
    s.flush()
    return r


def _find_event(res) -> dict:
    """The event a connector's answer is: the answer itself, or the one event it wraps (value or event). Never an event
    found deeper, such as an error naming an existing appointment, and nothing from an answer that carries an error
    (an "error" key with any value but null)."""
    if not isinstance(res, dict) or res.get("error") is not None or res.get("isError"):
        return {}
    for ev in (res, res.get("value"), res.get("event")):
        if isinstance(ev, dict) and ev.get("error") is None and ev.get("id") and ("start" in ev or "subject" in ev):
            return ev
    return {}


def flag(value) -> bool:
    """A yes/no field as Graph sends it: true only for true (or the text "true"), so "false" isn't taken as yes."""
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def _event_time(v) -> datetime | None:
    """A Graph {dateTime, timeZone} as UTC; None if it can't be read. An offset in the time itself wins over the zone."""
    if not isinstance(v, dict) or not v.get("dateTime"):
        return None
    raw = str(v["dateTime"]).strip()
    try:
        dt = parse_dt(raw)
    except ValueError:
        return None
    if dt is None:
        return None
    if re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", raw):
        return dt.astimezone(timezone.utc)
    name = (v.get("timeZone") or "UTC").strip()
    zone_ = timezone.utc if name.upper() in ("UTC", "Z", "COORDINATED UNIVERSAL TIME") else availability._zone({"name": name})
    return dt.replace(tzinfo=zone_).astimezone(timezone.utc) if zone_ else None


def _event_of(res) -> dict:
    """The event in a connector's answer. attendees is None when the answer doesn't say who's in it, or says it in a
    shape WorkStation doesn't know (as opposed to [] for no one). single is True only when Outlook says it's one event,
    not a recurring series (Make recurring keeps the event's id), and None when the answer doesn't say."""
    ev = _find_event(res)
    attendees = ev.get("attendees")
    known = isinstance(attendees, list) and all(isinstance(a, dict) for a in attendees)
    kind, recurrence = ev.get("type"), ev.get("recurrence")
    single = None if not isinstance(kind, str) else (kind == "singleInstance" and not recurrence)
    return {"id": ev.get("id"), "link": ev.get("webLink"), "subject": ev.get("subject"),
            "attendees": list(attendees) if known else None, "transaction_id": ev.get("transactionId"),
            "online": bool(ev.get("isOnlineMeeting")), "cancelled": flag(ev.get("isCancelled")),
            "start": _event_time(ev.get("start")), "end": _event_time(ev.get("end")), "single": single}


def _in_the_way(client, start: datetime, end: datetime, own_request: str | None = None) -> tuple[bool, dict | None]:
    """(taken, mine): whether anything on my calendar, as it is now, is in the way, keeping BACK_TO_BACK clear either
    side as the slots do. Short of a complete answer it raises: nothing is booked without being checked. On a retry
    (``own_request``), an event at exactly this time carrying this booking's transaction id is the block itself, made by
    the first try: it's returned as ``mine``. Nothing else is taken for it, whatever its title: only the id proves it's
    WorkStation's, and only WorkStation's own blocks may ever be deleted by it."""
    lo, hi = start - BACK_TO_BACK, end + BACK_TO_BACK
    res = client.call("calendar", "ListCalendarView", {
        "startDateTime": iso_z(lo), "endDateTime": iso_z(hi), "timeZone": "UTC",
        "select": "id,subject,start,end,showAs,isCancelled,responseStatus,webLink,transactionId", "top": 100})
    rows = res.get("value") if isinstance(res, dict) and res.get("error") is None else None
    if not isinstance(rows, list) or res.get("@odata.nextLink"):
        raise McpError("calendar.ListCalendarView: no complete answer")
    mine = None
    for e in rows:
        if not isinstance(e, dict):
            raise McpError("calendar.ListCalendarView: an event couldn't be read")
        if flag(e.get("isCancelled")) or str(e.get("showAs") or "busy").lower() not in BLOCKING:
            continue
        if ((e.get("responseStatus") or {}).get("response") or "").lower() == "declined":
            continue
        a, b = _event_time(e.get("start")), _event_time(e.get("end"))
        if a is None or b is None:
            raise McpError("calendar.ListCalendarView: an event's time couldn't be read")
        if a < hi and b > lo:
            if own_request and mine is None and e.get("transactionId") == own_request and a == start and b == end:
                mine = e
                continue
            return True, None
    return False, mine


TRANSIENT = re.compile(r"time[ds]?[ -]?out|\b5\d\d\b|unavailable|throttl|too many requests|gateway|try again|temporar",
                       re.I)


GONE = re.compile(r"ErrorItemNotFound|object was not found|(?:item|event)s? (?:was |were )?not found", re.I)
NO_TOOL = re.compile(r"tool not found|no such tool|unknown tool|has no [A-Za-z_]+ tool", re.I)


def _gone(e: Exception) -> bool:
    """Outlook's own answer that the event doesn't exist: not "tool not found", a proxy's 404, a timeout or an outage."""
    msg = str(e)
    return isinstance(e, McpToolError) and bool(GONE.search(msg)) and not NO_TOOL.search(msg)


def _settled(e: Exception) -> bool:
    """Whether a failed booking certainly made nothing: the tool answered with an error of its own (McpToolError) that
    isn't a timeout or a server problem passed on from Outlook. A timeout, a dropped connection, a server or protocol
    error may have come after Outlook made the event."""
    return isinstance(e, McpToolError) and not TRANSIENT.search(str(e))


def _details(s: Session, r: ScheduledItem) -> str:
    """The block's body when Settings asks for the context (#11): the item, who asked, the conversation and its files,
    and a prompt for Copilot. Off by default: an event can't be marked private through the connector."""
    from .copilot_prompt import _context, _fallback, kind_of

    t = s.get(Thread, r.thread_key) if r.thread_key else None
    f = s.get(Followup, r.followup_id) if r.followup_id else None
    a = {"thread": r.thread_key, "text": r.note or (t.title if t else ""), "kind": "mine" if f and f.list == "mine" else "asks",
         "from": r.person, "due": f.due if f else None}
    _, links = _context(s, t, a)
    tool = kind_of({"text": a["text"]}) or "chat"
    esc = html.escape
    parts = [f"<p><b>{esc(a['text'] or '')}</b></p>"]
    if r.person or a["due"]:
        parts.append(f"<p>{'Asked by ' + esc(r.person) if r.person else ''}{' · due ' + esc(str(a['due'])) if a['due'] else ''}</p>")
    parts += [f'<p><a href="{esc(x["url"])}">{esc(x["name"])}</a></p>' for x in links]
    prompt = esc(_fallback(a, tool, links)).replace("\n", "<br>")
    parts.append(f"<p>A prompt for Copilot {'Cowork' if tool == 'cowork' else 'Chat'}:</p><p>{prompt}</p>")
    return "".join(parts)


def book(s: Session, client, r: ScheduledItem, now: datetime | None = None,
         clock=None) -> tuple[ScheduledItem, ActionLog, list[str]]:
    """Book a block saved by ``prepare_block``: check the time is still free, create the event, check what came back,
    and log it. Returns (the block, its Done for you entry, warnings to show).

    ``clock`` (or a fixed ``now``) tells the time, read again once Outlook has answered: what's recorded then (its
    Done for you entry, so Undo's 10 minutes, and when the block last changed) is when the answer came, as a calendar
    read begun before then may not have the block."""
    clock = clock or ((lambda: now) if now else (lambda: datetime.now(timezone.utc)))
    now = clock()
    start, end = aware(r.start_at), aware(r.end_at)
    retry = bool(getattr(r, "retry", False))  # an earlier try wasn't confirmed: it may be on the calendar already
    try:
        taken, mine = _in_the_way(client, start, end, r.request_id if retry else None)
    except Exception as e:  # noqa: BLE001 - can't tell: don't book blind
        r.updated_at = clock()
        if not retry:
            r.state, r.tried_at = "cancelled", None  # nothing was sent; an unconfirmed earlier try stays open
        raise ScheduleError(f"WorkStation couldn't check your calendar just now, so it didn't book: {str(e)[:160]}", 502) from e
    if taken:
        r.updated_at = clock()
        if retry:
            raise ScheduleError("Something's on your calendar at that time now, perhaps the block from your first try. "
                                "Check your calendar: WorkStation won't book it again.", 409, {"taken": True})
        r.state, r.tried_at = "cancelled", None  # nothing was sent
        raise ScheduleError("That time isn't free any more: something's been booked since WorkStation last looked.",
                            409, {"taken": True})
    if retry and not mine and not getattr(client, "block_dedupes", lambda: True)():
        r.updated_at = clock()
        raise ScheduleError("Outlook didn't confirm the first try, and your calendar connector can't stop a second "
                            "booking, so WorkStation won't try again. Check your calendar.", 409)
    body = _details(s, r) if settings.schedule_block_details else ""
    r.tried_at = clock()  # from here Outlook may make it, whatever the answer
    try:
        # The first try made it after all: link it rather than book it again.
        res = mine or client.block_event(r.event_title or BLOCK_TITLE, iso_z(start), iso_z(end), body, r.request_id)
    except Exception as e:  # noqa: BLE001 - the connector's own error, said in the panel
        r.updated_at = clock()  # when the answer (or the timeout) came
        if not _settled(e):
            # It may have been booked. It stays "booking": the next calendar collection settles it (``reconcile``), and
            # booking the same time again reuses its request id.
            raise ScheduleError("Outlook didn't confirm the booking, so WorkStation can't tell whether it was made. "
                                "Check your calendar before booking that time again.", 504) from e
        if retry:
            # This try was refused, but the first one may have worked (its answer was lost): it stays open for the
            # calendar to settle, rather than being forgotten.
            raise ScheduleError("Outlook refused this try, and the first one may have worked. Check your calendar.",
                                409) from e
        r.state = "cancelled"
        msg = str(e)
        if "attendee" in msg.lower():
            set_state(s, UNSUPPORTED_KEY, {"error": msg[:300], "at": now.isoformat()})
        raise ScheduleError(f"Your calendar didn't take the block: {msg[:200]}", 502) from e
    answered = clock()
    ev = _event_of(res)
    off = timedelta(minutes=1)
    if ev["id"] and not mine and (
            ev["start"] is None or ev["end"] is None or abs(ev["start"] - start) > off or abs(ev["end"] - end) > off
            or (ev["subject"] is not None and ev["subject"] != (r.event_title or BLOCK_TITLE))
            or (ev["transaction_id"] is not None and ev["transaction_id"] != r.request_id)):
        # Not shown to be the block that was asked for (both its times must come back, and match): never linked, as
        # Undo could otherwise delete it.
        ev["id"] = None
    if not ev["id"]:
        # Outlook didn't say which event it made, if any: unconfirmed, as after a timeout (``reconcile`` settles it, and
        # booking the same time again reuses its request id). A block counts as booked only with its event id.
        r.updated_at = answered
        raise ScheduleError("Outlook didn't say which event it made, so WorkStation can't tell whether it was booked. "
                            "Check your calendar before booking that time again.", 504)
    warnings = []
    if ev["attendees"]:
        warnings.append("Outlook shows people invited to it. Check it in Outlook.")
    if ev["online"]:
        warnings.append("Outlook added a Teams link to it.")
    r.event_id, r.event_link, r.state, r.updated_at = ev["id"], ev["link"], "pending", answered
    entry = record(s, "booked", "me", now=answered, subject={
        "kind": "calendar_block", "event_id": ev["id"], "item_id": r.id, "start": _iso(start), "end": _iso(end),
        "event_title": r.event_title, "text": r.note, "thread_key": r.thread_key, "title": r.title,
        "web_url": ev["link"]},
        reason="You chose the time and clicked Book. It's on your calendar only: no one was invited.")
    r.action_id = entry.id
    log.info("booked a %d-minute block", round((end - start).total_seconds() / 60))
    return r, entry, warnings


def unbook(s: Session, client, r: ScheduledItem, now: datetime | None = None, undo: bool = False) -> ActionLog:
    """Take a block off my calendar: Undo (within UNDO_WINDOW of booking) or Delete block. Only while it's as it was
    booked: if anyone has been added, deleting would send them a cancellation, so WorkStation won't."""
    now = now or datetime.now(timezone.utc)
    if r.kind != "block" or r.state != "pending":
        raise ScheduleError("That isn't a block WorkStation booked, or it's already gone.", 404)
    entry = s.get(ActionLog, r.action_id) if r.action_id else None
    if undo and now - (aware(entry.at) if entry else aware(r.created_at)) > UNDO_WINDOW:
        raise ScheduleError("It's too late to undo here. Use Delete block in the Scheduled list, or delete it in Outlook.", 409)
    if not r.event_id:
        raise ScheduleError("Outlook didn't say which event it was, so delete it in Outlook.", 409)
    sub = {**((entry.subject or {}) if entry else {}), "kind": "calendar_block", "event_id": r.event_id, "item_id": r.id}
    try:
        ev = _event_of(client.get_event(r.event_id))
    except McpError as e:
        if _gone(e):
            r.state, r.updated_at = "cancelled", now
            return record(s, "undone" if undo else "unbooked", "me", about=entry, now=now, subject=sub,
                          reason="It had already been deleted in Outlook.")
        raise
    if ev["id"] != r.event_id or ev["attendees"] is None or ev["start"] is None or ev["end"] is None \
            or ev["single"] is None:
        raise ScheduleError("WorkStation couldn't check the block as Outlook has it now, so it won't delete it. "
                            "Delete it in Outlook.", 409)
    if not ev["single"]:  # made recurring in Outlook: deleting it would take every occurrence with it
        raise ScheduleError("It's been made a recurring event in Outlook, so WorkStation won't delete it: that would "
                            "remove every occurrence. Change it in Outlook.", 409)
    if ev["attendees"]:
        raise ScheduleError("Someone has been added to it in Outlook, so WorkStation won't delete it: that would send "
                            "them a cancellation. Change it in Outlook.", 409)
    # As booked, not as it's been seen since (``reconcile`` follows a move, and a moved block is no longer as booked).
    start = _when((entry.subject or {}).get("start")) if entry else None
    end = _when((entry.subject or {}).get("end")) if entry else None
    start, end = start or aware(r.start_at), end or aware(r.end_at)
    moved = abs(ev["start"] - start) > timedelta(minutes=1) or abs(ev["end"] - end) > timedelta(minutes=1)
    if moved or (r.event_title and ev["subject"] != r.event_title):
        raise ScheduleError("It's been changed in Outlook since you booked it, so change or delete it there.", 409)
    # No conditional delete through this connector: an edit in the moment between reading and deleting isn't caught.
    client.unblock_event(r.event_id)
    try:  # gone only if Outlook says so: a delete that answered oddly, or not at all, isn't taken on trust
        left = _event_of(client.get_event(r.event_id))
    except McpError as e:
        if not _gone(e):
            raise ScheduleError("Outlook didn't confirm the block is gone. Check your calendar.", 502) from e
        left = None
    if left is not None:
        raise ScheduleError("Outlook didn't delete the block. Delete it in Outlook.", 502)
    r.state, r.updated_at = "cancelled", now
    return record(s, "undone" if undo else "unbooked", "me", about=entry, now=now, subject=sub,
                  reason="You took the block off your calendar." if not undo else "You undid the booking.")


def _link(s: Session, r: ScheduledItem, e: Event, now: datetime) -> None:
    """A booking Outlook didn't confirm, found on the calendar by its transaction id: booked, as ``book`` does it."""
    r.event_id, r.event_link, r.state, r.updated_at = e.id, e.web_link, "pending", now
    entry = record(s, "booked", "me", now=now, subject={
        "kind": "calendar_block", "event_id": e.id, "item_id": r.id, "start": _iso(aware(r.start_at)),
        "end": _iso(aware(r.end_at)), "event_title": r.event_title, "text": r.note, "thread_key": r.thread_key,
        "title": r.title, "web_url": e.web_link},
        reason="You chose the time and clicked Book. Outlook didn't confirm it then, but your calendar shows it was made.")
    r.action_id = entry.id
    log.info("linked a block Outlook made without confirming it")


def awaiting_link(s: Session) -> bool:
    """Whether a block sent to Outlook, but never confirmed, may still turn up on the calendar by its transaction id
    (still booking, or settled as not made). While one may, the calendar collector reads transaction ids even with
    Book blocks turned off (saw/collect/calendar.py)."""
    unconfirmed = or_(ScheduledItem.state == "booking",
                      and_(ScheduledItem.state == "cancelled", ScheduledItem.tried_at.isnot(None)))
    return s.query(ScheduledItem.id).filter(ScheduledItem.kind == "block", ScheduledItem.event_id.is_(None),
                                            unconfirmed).first() is not None


def reconcile(s: Session, now: datetime | None = None, client=None) -> int:
    """Blocks as the calendar collection found them. Returns how many changed.

    - A block Outlook didn't confirm is linked once an event carrying its transaction id is on the calendar, as
      collected: whenever that is, even after it was settled as not made (it may have been moved out of the window read
      meanwhile). Only that id proves an event is WorkStation's; nothing is guessed from a title and a time.
    - One still unconfirmed is settled as not made once it's over, or once a full read begun after its last try has
      nothing at exactly its time (whatever its title: the collector shows a private event as "Private appointment").
    - A booked block follows its event: moved, it takes the new time; cancelled, it's cancelled. Not being in the
      collected calendar doesn't make it gone: it may have been moved out of the window, or between two parts of one
      read. With a ``client`` (after a calendar collection, ``collect_blocks``), one a full read since it was booked
      didn't have is read from Outlook by its id: gone, it's cancelled; found, it takes the event's time. Without one
      (the page), it's left as it is."""
    from .collect.calendar import WINDOW_KEY  # noqa: PLC0415 - the calendar collector imports this module

    now = now or datetime.now(timezone.utc)
    # When the calendar was last read in full, and over which window (saw/collect/calendar.py): an empty read counts too.
    window = get_state(s, WINDOW_KEY) or {}
    read_at, read_lo, read_hi = (_when(window.get(k)) for k in ("at", "start", "end"))

    def read_since(at: datetime | None, a: datetime, b: datetime) -> bool:
        return bool(read_at and read_lo and read_hi and at and read_at > aware(at) + timedelta(minutes=1)
                    and read_lo <= a and b <= read_hi)

    def span(r: ScheduledItem) -> tuple[datetime, datetime]:
        return aware(r.start_at).astimezone(timezone.utc), aware(r.end_at).astimezone(timezone.utc)

    changed = 0
    # Unconfirmed bookings on the calendar after all, linked by the transaction id WorkStation sent (one event each).
    found: dict[int, list] = {}
    unconfirmed = or_(ScheduledItem.state == "booking",
                      and_(ScheduledItem.state == "cancelled", ScheduledItem.tried_at.isnot(None)))
    for r, e in (s.query(ScheduledItem, Event).join(Event, Event.transaction_id == ScheduledItem.request_id)
                 .filter(ScheduledItem.kind == "block", ScheduledItem.event_id.is_(None), unconfirmed,
                         Event.cancelled.is_(False), Event.end > now)):
        found.setdefault(r.id, [r]).append(e)
    for r, *events in found.values():
        if len(events) == 1:
            _link(s, r, events[0], now)
            changed += 1
    # Still unconfirmed: settled as not made once over, or once a full read since its last try had nothing then.
    for r in s.query(ScheduledItem).filter(ScheduledItem.kind == "block", ScheduledItem.state == "booking").all():
        a, b = span(r)
        there = s.query(Event.id).filter(Event.start == a, Event.end == b, Event.cancelled.is_(False),
                                         or_(Event.response.is_(None), Event.response != "declined")).first()
        if b <= now or (read_since(r.updated_at or r.created_at, a, b) and there is None):
            r.state, r.updated_at = "cancelled", now
            changed += 1
    # Booked: follow the event.
    for r in s.query(ScheduledItem).filter(ScheduledItem.kind == "block", ScheduledItem.state == "pending",
                                           ScheduledItem.event_id.isnot(None)).all():
        e = s.get(Event, r.event_id)
        if e is not None:
            if e.cancelled:
                r.state, r.updated_at = "cancelled", now
                changed += 1
            elif aware(e.start) != aware(r.start_at) or aware(e.end) != aware(r.end_at):
                r.start_at, r.end_at, r.updated_at = aware(e.start), aware(e.end), now
                changed += 1
            continue
        if client is None or not read_since(r.updated_at or r.created_at, *span(r)):
            continue  # not collected, but nothing says it's gone
        try:
            ev = _event_of(client.get_event(r.event_id))
        except McpError as err:
            if _gone(err):  # Outlook's own word: deleted
                r.state, r.updated_at = "cancelled", now
                changed += 1
            continue  # anything else: can't tell, so it stays
        except Exception:  # noqa: BLE001 - can't tell
            continue
        if ev["id"] != r.event_id or ev["single"] is False:
            continue  # a recurring series now: its first occurrence's time isn't this block's
        if ev["cancelled"]:
            r.state = "cancelled"
        elif ev["start"] and ev["end"] and ev["end"] > ev["start"]:
            r.start_at, r.end_at = ev["start"], ev["end"]  # moved, perhaps out of the window collected
        r.updated_at = now
        changed += 1
    return changed


def collect_blocks(ctx) -> None:
    """A collection step, straight after the calendar (saw/pipeline.py): settle blocks with what it found, asking
    Outlook about any booked block it didn't find. Skipped while a booking is under way in this process."""
    if not LOCK.acquire(blocking=False):
        return
    try:
        n = reconcile(ctx.s, datetime.now(timezone.utc), ctx.client)
        if n:
            ctx.bump("blocks_reconciled", n)
    finally:
        LOCK.release()


def block_ids(s: Session) -> set[str]:
    """Events WorkStation booked as blocks, so Work patterns can count them as focus rather than as busy."""
    return {i for (i,) in s.query(ScheduledItem.event_id).filter(ScheduledItem.kind == "block",
                                                                 ScheduledItem.event_id.isnot(None))}
