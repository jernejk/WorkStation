"""Calendar collector: a rolling window of the calendar view, kept in sync, plus a one-off walk back through
calendar_history_days of past meetings (a few weeks per run) for work patterns."""

import logging
from datetime import datetime, timedelta

from ..config import settings
from ..models import Event
from ..schedule import awaiting_link
from ..state import get_state, set_state
from ..text import aware, iso_z, parse_dt
from .base import Ctx

log = logging.getLogger(__name__)

SELECT = (
    "id,iCalUId,seriesMasterId,subject,bodyPreview,start,end,isAllDay,isCancelled,isOnlineMeeting,onlineMeeting,"
    "location,organizer,attendees,showAs,sensitivity,webLink,responseStatus,type"
)
# Each event's transactionId too, with Book blocks on or while a block Outlook didn't confirm may yet turn up: it's
# linked by it (Schedule's reconcile, saw/schedule.py).
SELECT_TX = SELECT + ",transactionId"


HISTORY_STEP = timedelta(days=21)
WINDOW_KEY = "calendar.window"  # the rolling window last read: {"at", "start", "end"}
MISSING_KEY = "calendar.missing"  # events a read in parts didn't find: {id: when first missed}
HISTORY_STEPS_PER_RUN = 3
SPLIT_MIN = timedelta(hours=6)  # a paged answer is read again in halves no shorter than this
MAX_READS = 32  # finish any history interval already paging before pausing


def collect_calendar(ctx: Ctx) -> None:
    start = ctx.now - timedelta(days=settings.calendar_past_days)
    end = ctx.now + timedelta(days=settings.calendar_future_days)
    _window(ctx, start, end)
    _history(ctx, start)


def _history(ctx: Ctx, recent_start) -> None:
    """Past meetings before the rolling window, back to calendar_history_days, a few weeks a run."""
    floor = ctx.now - timedelta(days=settings.calendar_history_days)
    st = get_state(ctx.s, "calendar.history") or {}
    until = aware(parse_dt(st.get("until"))) or recent_start
    # Older walks didn't request seriesMasterId. Revisit cached history once, using the same
    # read budget and checkpoints. A one-off meeting legitimately has no series even afterwards.
    if st and not st.get("series") and until < recent_start:
        cached = ctx.s.query(Event.id).filter(Event.start >= floor, Event.start < recent_start,
                                              Event.personal.is_(False), Event.series_master_id.is_(None))
        if cached.first():
            until = recent_start
            set_state(ctx.s, "calendar.history", {"until": iso_z(until), "series": True})
    for _ in range(HISTORY_STEPS_PER_RUN):
        if until <= floor:
            break
        lo = max(floor, until - HISTORY_STEP)
        until = _window(ctx, lo, until, history=True)
        if until is None:
            break
        set_state(ctx.s, "calendar.history", {"until": iso_z(until), "series": True})
        if until != lo:
            break  # the next run resumes at the edge of the part read in full
        ctx.bump("calendar_history_windows")


def _readable(e) -> bool:
    """An event row with what the cache needs: an id and both times."""
    try:
        return (isinstance(e, dict) and bool(e.get("id")) and parse_dt((e.get("start") or {}).get("dateTime")) is not None
                and parse_dt((e.get("end") or {}).get("dateTime")) is not None)
    except (AttributeError, TypeError, ValueError):
        return False


def _read(ctx: Ctx, start, end, select: str, link: str | None) -> tuple[list | None, str | None]:
    """Read one page in the same calendar interval, keeping the connector's continuation opaque."""
    args = {"startDateTime": iso_z(start), "endDateTime": iso_z(end), "timeZone": "UTC", "select": select, "top": 500}
    if link:
        args["nextLink"] = link
    res = ctx.client.call("calendar", "ListCalendarView", args)
    if not isinstance(res, dict) or res.get("error") is not None or not isinstance(res.get("value"), list):
        return None, None
    return res["value"], res.get("@odata.nextLink")


def _window(ctx: Ctx, start, end, history: bool = False) -> datetime | None:
    """Return the start of continuous coverage back from the end, or None for no progress.

    Read paged intervals again in halves down to SPLIT_MIN, then follow any remaining pages.
    Only a part read in full can say an event has gone: cached events overlapping it that no read
    returned (overlapping, so leave that began before the window goes too). One read is one snapshot of the calendar,
    so what it doesn't have is deleted. Parts are read moments apart, though, and an event moved between two of them
    is in neither: what a read in parts misses is deleted only when the next read of the window misses it too
    (MISSING_KEY); a stretch of history, read once, deletes nothing that way. What the window covered (WINDOW_KEY) is
    recorded only when every part of it was read in full."""
    select = SELECT_TX if settings.schedule_calendar_blocks or awaiting_link(ctx.s) else SELECT
    seen: set[str] = set()
    whole: list[tuple] = []  # parts read in full
    todo = [(start, end)]
    link, pages = None, set()
    reads, complete = 0, True
    while todo:
        if reads >= MAX_READS and not (history and link):
            log.warning("calendar: %d reads didn't cover the window in full; the rest is read next time", reads)
            complete = False
            break
        lo, hi = todo[-1]
        rows, more = _read(ctx, lo, hi, select, link)
        reads += 1
        if rows is None:
            log.warning("calendar: the connector's answer had no list of events; nothing was deleted")
            complete = False
            break
        ok = all(_readable(e) for e in rows)
        _store(ctx, rows, seen, history)
        # Splitting cannot separate meetings at the same instant. Finish the interval before moving on.
        if ok and isinstance(more, str) and hi - lo < 2 * SPLIT_MIN:
            link = more.partition("#")[0]
            if link and link not in pages:
                pages.add(link)
                continue
        todo.pop()
        link = None
        pages.clear()
        if more and ok and rows and hi - lo >= 2 * SPLIT_MIN:
            mid = lo + (hi - lo) / 2
            # Walk history backwards so the last complete part is a safe cursor even at the read limit.
            todo += [(lo, mid), (mid, hi)] if history else [(mid, hi), (lo, mid)]
        elif more or not ok:
            complete = False  # what's missing may be on a later page, or in a row that couldn't be read
        elif complete or not history:
            # Keep collecting older meetings after a gap, but never checkpoint past it.
            whole.append((lo, hi))
    stale = {}
    for lo, hi in whole:
        for row in ctx.s.query(Event).filter(Event.start < hi, Event.end > lo):
            if row.id not in seen:
                stale[row.id] = row
    if reads == 1:  # one snapshot
        gone = list(stale.values())
        if not history:
            set_state(ctx.s, MISSING_KEY, {})
    elif history:
        gone = []
    else:
        before = get_state(ctx.s, MISSING_KEY) or {}
        gone = [row for i, row in stale.items() if i in before]
        set_state(ctx.s, MISSING_KEY, {i: iso_z(ctx.now) for i in stale if i not in before})
    for row in gone:
        ctx.s.delete(row)
    ctx.stats["events_removed"] = ctx.stats.get("events_removed", 0) + len(gone)
    if not complete:
        ctx.failures["calendar"] = "The calendar could not be read in full."
    if not history and complete:
        # When the calendar was last read in full, and over which window: even an empty read says "nothing there"
        # (Schedule's reconcile, saw/schedule.py, settles unconfirmed bookings with it).
        set_state(ctx.s, WINDOW_KEY, {"at": iso_z(ctx.now), "start": iso_z(start), "end": iso_z(end)})
    if complete:
        return start
    return whole[-1][0] if history and whole else None


def _store(ctx: Ctx, rows: list, seen: set[str], history: bool) -> None:
    """Merge the readable events of one read into the cache, each once a window (halves overlap at their edges)."""
    for e in rows:
        if not _readable(e) or e.get("id") in seen:
            continue
        ev_id = e.get("id")
        st = parse_dt((e.get("start") or {}).get("dateTime"))
        en = parse_dt((e.get("end") or {}).get("dateTime"))
        if not ev_id or not st or not en:
            continue
        seen.add(ev_id)
        subject = e.get("subject") or ""
        attendees = [
            {
                "name": (a.get("emailAddress") or {}).get("name"),
                "email": ((a.get("emailAddress") or {}).get("address") or "").lower(),
                "response": (a.get("status") or {}).get("response"),
                "type": a.get("type"),
            }
            for a in e.get("attendees") or []
        ]
        org = (e.get("organizer") or {}).get("emailAddress") or {}
        others = [a for a in attendees if a["email"] and a["email"] != ctx.me.email]
        personal = (
            (e.get("sensitivity") or "").lower() in ("private", "personal")
            or (not others and ctx.excl.is_personal_event(subject))
        )
        drop = ctx.excl.drop_reason(subject, e.get("bodyPreview") or "", attendees, (org.get("address") or "").lower(), ctx.me.email)
        row = ctx.s.get(Event, ev_id) or Event(id=ev_id)
        row.ical_uid = e.get("iCalUId")
        series = e.get("seriesMasterId")
        row.series_master_id = series if not (personal or drop) and isinstance(series, str) and len(series) <= 512 else None
        row.subject = "Private appointment" if personal else subject
        row.start, row.end = st, en
        row.all_day = bool(e.get("isAllDay"))
        row.cancelled = e.get("isCancelled") is True or str(e.get("isCancelled")).strip().lower() == "true"
        row.join_url = (e.get("onlineMeeting") or {}).get("joinUrl")
        row.organizer_name = org.get("name")
        row.organizer_email = (org.get("address") or "").lower()
        row.attendees = [] if personal else attendees[:60]
        row.location = None if personal else (e.get("location") or {}).get("displayName")
        row.show_as = e.get("showAs")
        row.response = (e.get("responseStatus") or {}).get("response")
        row.web_link = e.get("webLink")
        row.body_preview = None if (personal or drop) else (e.get("bodyPreview") or "")[:1000]
        row.personal = personal or bool(drop)
        tx = e.get("transactionId")
        row.transaction_id = tx if isinstance(tx, str) and 0 < len(tx) <= 128 else None
        row.seen_at = ctx.now
        ctx.s.merge(row)
        ctx.bump("events_personal" if row.personal else ("events_history" if history else "events_stored"))
