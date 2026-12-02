"""Things on your plate (Work patterns): what was added to the lists and what was cleared, day by day.

Built from the follow-up rows (saw/followup.py) and the action log (saw/actions.py). Nothing new is stored, apart
from when tracking started (state key `followups_since`, set by followup.sync_all the first time it runs).

An item is on a list at a moment when all of these hold, which is what Asked of me shows:
  - it had been seen (first_seen), and its state then was open or proposed (replayed from the action log);
  - the latest analysis still lists it (gone_at), its conversation isn't closed (done, acknowledged or dismissed),
    and the conversation has had a message in the last 30 days (Asked of me shows 30 days).
Items in automated conversations are left out, as Asked of me leaves them out.

Each day (local time, all seven days, like the rest of the page):
  added     items first seen that day and on a list when they were
  back      items that came back onto a list that day (Change to… open, a conversation reopened)
  cleared   items on a list during the day and off it at the end, split by who took them off:
              by you: done, no longer needed, on hold, a suggestion you confirmed, a merge you confirmed,
                      a conversation you closed (its items go with it)
              by WorkStation: tidied or merged, a conversation it closed after reading it, an item a later
                      reading no longer lists, a conversation quiet for 30 days
  open      items on a list at the end of the day
so open at the end of a day is the day before's, plus added and back, less cleared. Whatever happens within a day
nets out: done and undone the same day counts for nothing. An Undo cancels the change it undid on any day, so an
undone Done never counts as cleared; changing an item back by hand later counts as back.

History: rows created at the first run of a version with follow-ups are backfilled with the time their conversation
was last read as first_seen. Those (first seen before tracking started) are the starting open count, not added, and
days before tracking started have no numbers. What isn't kept can't be replayed: a conversation's close time is
when you closed it (or its last reading, if WorkStation closed it), and an item that went and came back only shows
its latest going.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from .actions import BY, ActionLog
from .config import settings
from .followup import SHOWN, SINCE_KEY, Followup
from .models import Thread
from .patterns import _aware, _tz
from .state import get_state

CLOSED = ("done", "acknowledged", "dismissed")  # as api.main.CLOSED
QUIET = timedelta(days=30)  # Asked of me shows conversations with a message in the last 30 days
LISTS = {"me": ("asks", "mine"), "theirs": ("theirs",), "all": ("asks", "mine", "theirs")}
TICK = timedelta(microseconds=1)
REASONS = ("done", "not_needed", "on_hold", "merged", "tidied", "closed", "not_listed", "quiet")


def tracking_since(s: Session) -> datetime | None:
    """When follow-up tracking started: the state key, or (for installs from before it) the oldest row."""
    v = get_state(s, SINCE_KEY)
    if v:
        return _aware(datetime.fromisoformat(v))
    first = s.query(Followup.created_at).order_by(Followup.created_at).first()
    return _aware(first[0]) if first and first[0] else None


@dataclass
class _Item:
    first_seen: datetime
    backfilled: bool
    steps: list = field(default_factory=list)  # [(at, state, actor)], oldest first
    gone_at: datetime | None = None
    closed_at: datetime | None = None
    closed_by: str = "workstation"
    quiet_at: datetime | None = None

    def state(self, t: datetime) -> tuple[str, str | None]:
        out = ("open", None)
        for at, state, actor in self.steps:
            if at > t:
                break
            out = (state, actor)
        return out

    def on(self, t: datetime) -> bool:
        if t < self.first_seen or self.state(t)[0] not in SHOWN:
            return False
        return not any(x is not None and t >= x for x in (self.gone_at, self.closed_at, self.quiet_at))

    def why_off(self, t: datetime) -> tuple[str, str]:
        """(who, reason) for an item off the lists at `t`."""
        state, actor = self.state(t)
        if state not in SHOWN:
            return (actor or "me", state)
        if self.closed_at is not None and t >= self.closed_at:
            return (self.closed_by, "closed")
        if self.gone_at is not None and t >= self.gone_at:
            return ("workstation", "not_listed")
        return ("workstation", "quiet")


def _steps(f: Followup, log: list[ActionLog]) -> list:
    """State changes to replay, oldest first. An undo and the change it undid are both dropped."""
    log = [e for e in log if e.action != "explained" and e.to_state and e.from_state != e.to_state]
    ids = {e.id for e in log}
    dropped: set[int] = set()
    for e in log:
        if e.action == "undone" and e.about_id in ids and e.about_id not in dropped:
            dropped |= {e.id, e.about_id}
    steps = [(_aware(e.at), e.to_state, e.actor) for e in log if e.id not in dropped]
    if (steps[-1][1] if steps else "open") != f.state:  # changed without a log entry (shouldn't happen): use the row
        steps.append((_aware(f.decided_at) or _aware(f.first_seen), f.state, BY.get(f.decided_by or "me", "me")))
    return sorted(steps, key=lambda x: x[0])


def _load(s: Session, lists: tuple[str, ...], since: datetime | None) -> list[_Item]:
    rows = (s.query(Followup, Thread).join(Thread, Thread.key == Followup.thread_key)
            .filter(Thread.automated.is_(False), Followup.list.in_(lists)).all())
    ids = [f.id for f, _ in rows]
    log: dict[int, list[ActionLog]] = {}
    for i in range(0, len(ids), 500):
        for e in s.query(ActionLog).filter(ActionLog.followup_id.in_(ids[i:i + 500])).order_by(ActionLog.at, ActionLog.id):
            log.setdefault(e.followup_id, []).append(e)
    out = []
    for f, t in rows:
        first = _aware(f.first_seen)
        item = _Item(first_seen=first, backfilled=since is not None and first < since,
                     steps=_steps(f, log.get(f.id, [])), gone_at=_aware(f.gone_at))
        if t.status in CLOSED:
            mine = t.status_locked and t.status_locked_at is not None
            item.closed_at = _aware(t.status_locked_at if mine else (t.analysed_at or t.last_ts)) or first
            item.closed_by = "me" if mine else "workstation"
        if t.last_ts is not None:
            item.quiet_at = _aware(t.last_ts) + QUIET
        out.append(item)
    return out


def _period(items: list[_Item], start_day: date, end_day: date, since: datetime | None) -> dict:
    tz = _tz()
    days = []
    totals = {"added": 0, "back": 0, "cleared": 0, "cleared_me": 0, "cleared_workstation": 0,
              "by_reason": {r: 0 for r in REASONS}}
    first_tracked = None
    d = start_day
    while d < end_day:
        ds = datetime.combine(d, time(0), tz).astimezone(timezone.utc)
        de = datetime.combine(d + timedelta(days=1), time(0), tz).astimezone(timezone.utc)
        row = {"day": d.isoformat(), "working": d.weekday() in settings.work_days}
        d += timedelta(days=1)
        if since is None or de <= since:
            days.append({**row, "added": None, "back": None, "cleared_me": None, "cleared_workstation": None, "open": None})
            continue
        lo = max(ds, since)
        if first_tracked is None:
            first_tracked = lo
        added = back = open_ = 0
        cleared = {"me": 0, "workstation": 0}
        for it in items:
            if it.first_seen >= de:
                continue
            was = it.on(lo - TICK)
            new = not it.backfilled and it.first_seen >= lo and it.on(it.first_seen)
            end = it.on(de - TICK)
            open_ += end
            if new:
                added += 1
            elif end and not was:
                back += 1
            if (was or new) and not end:
                who, why = it.why_off(de - TICK)
                cleared[who] += 1
                totals["by_reason"][why] = totals["by_reason"].get(why, 0) + 1
        days.append({**row, "added": added, "back": back, "cleared_me": cleared["me"],
                     "cleared_workstation": cleared["workstation"], "open": open_})
        totals["added"] += added
        totals["back"] += back
        totals["cleared_me"] += cleared["me"]
        totals["cleared_workstation"] += cleared["workstation"]
    totals["cleared"] = totals["cleared_me"] + totals["cleared_workstation"]
    if first_tracked is None:
        totals.update(open_start=None, open_end=None, change=None)
    else:
        totals["open_start"] = sum(it.on(first_tracked - TICK) for it in items)
        totals["open_end"] = days[-1]["open"]
        totals["change"] = totals["open_end"] - totals["open_start"]
    return {"days": days, "totals": totals}


def plate(s: Session, weeks: int = 4, lists: str = "me", now: datetime | None = None) -> dict:
    """Added, cleared and still open, day by day, over the last `weeks` weeks of complete days, with the period
    before's totals to compare (when tracking covers all of it)."""
    tz = _tz()
    now = _aware(now or datetime.now(timezone.utc))
    lists = lists if lists in LISTS else "me"
    end_day = now.astimezone(tz).date()  # exclusive: today isn't complete
    start_day = end_day - timedelta(days=7 * weeks)
    since = tracking_since(s)
    items = _load(s, LISTS[lists], since)
    cur = _period(items, start_day, end_day, since)
    prev_start = start_day - timedelta(days=7 * weeks)
    prev = None
    if since is not None and datetime.combine(prev_start, time(0), tz) >= since:
        prev = _period(items, prev_start, start_day, since)["totals"]
    since_day = since.astimezone(tz).date() if since else None
    return {
        "period": {"from": start_day.isoformat(), "to": (end_day - timedelta(days=1)).isoformat(), "weeks": weeks},
        "lists": lists,
        "tracking_from": since_day.isoformat() if since_day else None,
        "partial": since is None or since > datetime.combine(start_day, time(0), tz),
        "days": cur["days"],
        "totals": {**cur["totals"], "open_now": sum(it.on(now) for it in items)},
        "previous": prev,
    }
