"""Calendar collector: a rolling window of the calendar view, kept in sync, plus a one-off walk back through
calendar_history_days of past meetings (a few weeks per run) for work patterns."""

import logging
from datetime import timedelta

from ..config import settings
from ..models import Event
from ..state import get_state, set_state
from ..text import aware, iso_z, parse_dt
from .base import Ctx

log = logging.getLogger(__name__)

SELECT = (
    "id,iCalUId,subject,bodyPreview,start,end,isAllDay,isCancelled,isOnlineMeeting,onlineMeeting,"
    "location,organizer,attendees,showAs,sensitivity,webLink,responseStatus,type"
)


HISTORY_STEP = timedelta(days=21)
HISTORY_STEPS_PER_RUN = 3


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
    for _ in range(HISTORY_STEPS_PER_RUN):
        if until <= floor:
            break
        lo = max(floor, until - HISTORY_STEP)
        _window(ctx, lo, until, history=True)
        until = lo
        set_state(ctx.s, "calendar.history", {"until": iso_z(until)})
        ctx.bump("calendar_history_windows")


def _window(ctx: Ctx, start, end, history: bool = False) -> None:
    res = ctx.client.call(
        "calendar",
        "ListCalendarView",
        {"startDateTime": iso_z(start), "endDateTime": iso_z(end), "timeZone": "UTC", "select": SELECT, "top": 500},
    )
    seen = set()
    for e in res.get("value", []):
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
        row.subject = "Private appointment" if personal else subject
        row.start, row.end = st, en
        row.all_day = bool(e.get("isAllDay"))
        row.cancelled = bool(e.get("isCancelled"))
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
        row.seen_at = ctx.now
        ctx.s.merge(row)
        ctx.bump("events_personal" if row.personal else ("events_history" if history else "events_stored"))
    # Anything in the window we didn't see has been deleted or moved out.
    stale = (
        ctx.s.query(Event)
        .filter(Event.start >= start, Event.start <= end, Event.id.notin_(seen) if seen else True)
        .all()
    )
    for row in stale:
        ctx.s.delete(row)
    ctx.stats["events_removed"] = ctx.stats.get("events_removed", 0) + len(stale)
