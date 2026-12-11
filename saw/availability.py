"""Colleagues' free/busy while I choose a time for Block time (#11): status only, read on request, never stored.

One ``getSchedule`` call through the Work IQ Calendar connector, for the people I've chosen, over the window the slots
are searched in, at 15-minute intervals. Graph answers with an availability view per person (one digit per interval:
0 free, 1 tentative, 2 busy, 3 out of office, 4 working elsewhere), their working hours, and their calendar items with
subjects. The items are dropped here, unread, so nothing about anyone's meetings reaches the database, the logs or the
page. A person whose calendar can't be read comes back with an error: "Availability not shared".

Only people in my organisation are asked about (saw/org.py): another organisation's free/busy is rarely shared, so
they're shown as not checked rather than asked for. What comes back is kept in memory for CACHE_FOR, so changing the
length or adding someone doesn't ask again straight away.
"""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .text import iso_z

log = logging.getLogger(__name__)

INTERVAL = 15  # minutes per digit of the availability view
CACHE_FOR = timedelta(minutes=2)
FREE, TENTATIVE, BUSY, AWAY, OUTSIDE, UNKNOWN = "free", "tentative", "busy", "away", "outside_hours", "unknown"
VIEW = {"0": FREE, "1": TENTATIVE, "2": BUSY, "3": AWAY, "4": FREE}  # 4: working elsewhere, still free
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

_cache: dict[tuple, tuple[datetime, dict]] = {}
_lock = threading.Lock()


@dataclass
class Availability:
    email: str
    start: datetime  # where the view starts
    view: str = ""  # one digit per INTERVAL
    days: frozenset = frozenset()  # their working days, Monday = 0
    hours: tuple[time, time] | None = None  # their working hours...
    zone: ZoneInfo | None = None  # ...in their time zone
    error: str | None = None  # "not_shared": their calendar couldn't be read

    def status(self, a: datetime, b: datetime) -> str:
        """free | tentative | busy | away | outside_hours | unknown, for the time from a to b."""
        if self.error:
            return UNKNOWN
        step = timedelta(minutes=INTERVAL)
        first = int((a - self.start) / step)
        last = -int(-(b - self.start) // step)  # ceiling
        digits = self.view[max(first, 0):last] if last > 0 else ""
        if not digits or first < 0 or last > len(self.view):
            return UNKNOWN
        found = {VIEW.get(d, UNKNOWN) for d in digits}
        for status in (BUSY, AWAY, UNKNOWN):
            if status in found:
                return status
        if not self._in_hours(a, b):
            return OUTSIDE
        return TENTATIVE if TENTATIVE in found else FREE

    def _in_hours(self, a: datetime, b: datetime) -> bool:
        if not (self.hours and self.zone and self.days):
            return True  # not known: don't hold it against the slot
        la, lb = a.astimezone(self.zone), (b - timedelta(seconds=1)).astimezone(self.zone)
        start, end = self.hours
        return (la.date() == lb.date() and la.weekday() in self.days
                and start <= la.time() and lb.time() < (end if end != time(0) else time(23, 59, 59)))


def _zone(tz: dict | None) -> ZoneInfo | None:
    name = (tz or {}).get("name") if isinstance(tz, dict) else None
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - a Windows zone name, like "E. Australia Standard Time"
        try:
            from tzlocal.windows_tz import win_tz

            return ZoneInfo(win_tz[name]) if name in win_tz else None
        except Exception:  # noqa: BLE001
            return None


def _clock(v) -> time | None:
    try:
        h, m = str(v).split(":")[:2]
        return time(int(h), int(m))
    except (ValueError, TypeError):
        return None


def parse(res, emails: list[str], start: datetime) -> dict[str, Availability]:
    """getSchedule's answer, as status per person. scheduleItems (subjects, locations) are never read."""
    rows = res.get("value") if isinstance(res, dict) else res if isinstance(res, list) else None
    out = {e.lower(): Availability(e.lower(), start, error="not_shared") for e in emails}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        email = str(row.get("scheduleId") or "").strip().lower()
        if email not in out:
            continue
        if row.get("error") is not None or not isinstance(row.get("availabilityView"), str):
            out[email] = Availability(email, start, error="not_shared")
            continue
        wh = row.get("workingHours") if isinstance(row.get("workingHours"), dict) else {}
        days = frozenset(WEEKDAYS.index(d.lower()) for d in wh.get("daysOfWeek") or [] if str(d).lower() in WEEKDAYS)
        a, b = _clock(wh.get("startTime")), _clock(wh.get("endTime"))
        out[email] = Availability(email, start, row["availabilityView"], days, (a, b) if a and b else None,
                                  _zone(wh.get("timeZone")))
    return out


def read(client, emails: list[str], start: datetime, end: datetime, now: datetime | None = None) -> dict[str, Availability]:
    """Free/busy for these people from start to end (both rounded to the interval). Raises McpError if the connector
    can't answer; the caller then shows slots from my own calendar only."""
    if not emails:
        return {}
    now = now or datetime.now(timezone.utc)
    step = timedelta(minutes=INTERVAL)
    start = start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    start -= timedelta(minutes=start.minute % INTERVAL)
    end = start + step * -(-(end - start) // step)
    key = (tuple(sorted(e.lower() for e in emails)), start, end)
    with _lock:
        for k in [k for k, (at, _) in _cache.items() if now - at > CACHE_FOR]:
            del _cache[k]
        if key in _cache:
            return _cache[key][1]
    res = client.free_busy([e.lower() for e in emails], iso_z(start), iso_z(end), INTERVAL)
    if not isinstance(res, dict) or res.get("error") is not None or not isinstance(res.get("value"), list):
        from .mcp import McpError

        raise McpError("calendar.getSchedule: no answer to read")  # shown as couldn't check, not as not shared
    out = parse(res, emails, start)
    with _lock:
        _cache[key] = (now, out)
    return out


def clear() -> None:
    with _lock:
        _cache.clear()
