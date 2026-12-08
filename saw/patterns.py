"""My work patterns: where my time and attention go, from data WorkStation already has.

Stands in for Viva Insights (which has no connector). Over a period of complete days (ending yesterday):

  meetings     hours in meetings I accepted, organised or tentatively accepted (plus unanswered invites,
               reported separately), by client and topic, organised by me, with people outside, back to
               back, outside working hours
  focus        free blocks of an hour or more in my working hours on working days, around everything that
               shows me as busy. Days off (a private out-of-office block over most of the day, e.g. leave)
               are left out of everything; days onsite or at an event (any other out-of-office block over
               most of the day) still count as working days, but not for focus, which can't be seen
  messages     what I sent, by weekday and hour, and how much was outside working hours
  replies      how long people wait for my reply, by channel and person (mail, and Teams chats of up to
               three people; the clock starts at the first message I hadn't answered)
  day shape    when my working day typically starts and ends (first and last meeting or message)
  browser      time and visits by site and kind of site (work Edge profiles only)

Everything is computed on request; nothing new is stored.
"""

import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from .calendar_kind import is_background
from .config import settings
from .models import BrowseDay, Client, Event, Item, Project
from .state import get_state

MIN_FOCUS = timedelta(minutes=60)
DEEP_FOCUS = timedelta(minutes=120)
BACK_TO_BACK = timedelta(minutes=5)
MAX_REPLY = timedelta(days=14)
ATTENDED = ("accepted", "organizer", "tentativelyAccepted")
UNANSWERED = ("none", "notResponded", None)
BLOCKING = ("busy", "tentative", "oof")

SITE_KINDS = [
    ("Email and Teams", ("outlook.", "teams.microsoft.com", "teams.cloud.microsoft")),
    ("Copilot", ("m365.cloud.microsoft", "copilot.cloud.microsoft", "copilotstudio.microsoft.com")),
    ("SharePoint and OneDrive", (".sharepoint.com", "loop.cloud.microsoft")),
    ("Admin portals", ("admin.", "entra.microsoft.com", "intune.microsoft.com", "purview.microsoft.com",
                       "security.microsoft.com", "portal.azure.com", "powerplatform.microsoft.com")),
    ("Building", ("ai.azure.com", "github.com", "gitea.", "make.powerautomate.com", "make.powerapps.com",
                  "dev.azure.com", "localhost")),
    # My organisation's own sites (its intranet, timesheets, HR) count here too: see site_kind.
    ("Time and admin", ("workday", "concur")),
    ("Learning and docs", ("learn.microsoft.com", "docs.microsoft.com", "techcommunity.microsoft.com", "stackoverflow.com")),
    ("Search", ("bing.com", "google.", "duckduckgo.com")),
]


def site_kind(domain: str) -> str:
    d = (domain or "").lower()
    for kind, needles in SITE_KINDS:
        if any((n.startswith(".") and d.endswith(n)) or (not n.startswith(".") and n in d) for n in needles):
            return kind
        if kind == "Time and admin" and any(d == x or d.endswith("." + x) for x in settings.internal_domains):
            return kind
    return "Other"


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _clock(h: float, d: date, tz: ZoneInfo) -> datetime:
    """``h`` hours (8.5 is 8:30) after midnight on ``d``; 24 is the next midnight."""
    return datetime.combine(d, time(0), tz) + timedelta(minutes=round(h * 60))


def _work_window(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    return _clock(settings.work_start_hour, d, tz), _clock(settings.work_end_hour, d, tz)


def _in_hours(dt: datetime, tz: ZoneInfo) -> bool:
    local = dt.astimezone(tz)
    return local.weekday() in settings.work_days and settings.work_start_hour <= local.hour + local.minute / 60 < settings.work_end_hour


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[list[datetime]] = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _hours(td: timedelta) -> float:
    return round(td.total_seconds() / 3600, 1)


def _minutes_label(m: float | None) -> str | None:
    if m is None:
        return None
    if m < 60:
        return f"{round(m)} min"
    if m < 60 * 24:
        return f"{m / 60:.1f} h"
    return f"{m / 1440:.1f} days"


FOCUS_BLOCK = re.compile(r"^focus(?: time\b|:)", re.I)


def is_focus_block(e: Event, me: str) -> bool:
    """A block of focus time with no one else in it: one WorkStation booked (Schedule, #11: "Focus time" or "Focus:
    <the item>"), or Viva Insights' own. It's focus, so it doesn't count against focus time."""
    return bool(FOCUS_BLOCK.match((e.subject or "").strip())) and not _others(e, me)


def _others(e: Event, me: str) -> list[dict]:
    return [a for a in (e.attendees or []) if isinstance(a, dict) and (a.get("email") or "").lower() not in ("", me)]


def is_meeting(e: Event, me: str) -> bool:
    """A real meeting: timed, not cancelled or private, with someone else in it, and not declined. Out-of-office
    blocks (an event day, onsite at a client, travel) aren't meetings, even with others invited."""
    if e.all_day or e.cancelled or e.personal or (e.show_as or "").lower() in ("free", "oof"):
        return False
    if is_background(e):
        return False
    if (e.response or "") == "declined":
        return False
    organiser_other = bool(e.organizer_email) and e.organizer_email.lower() != me
    return bool(_others(e, me)) or organiser_other


def analyse(s: Session, weeks: int = 4, now: datetime | None = None, light: bool = False, before: int = 0) -> dict:
    """Patterns over the last `weeks` weeks of complete days (`before` periods earlier, for comparison).
    light=True gives just the headline numbers."""
    tz = _tz()
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    end_day = now.date() - timedelta(days=7 * weeks * before)  # exclusive: today isn't complete
    start_day = end_day - timedelta(days=7 * weeks)
    return _analyse(s, start_day, end_day, weeks, tz, light)


def _analyse(s: Session, start_day: date, end_day: date, weeks: int, tz: ZoneInfo, light: bool) -> dict:
    # In UTC: the database compares stored UTC times, whatever the zone of the value passed in.
    lo = datetime.combine(start_day, time(0), tz).astimezone(timezone.utc)
    hi = datetime.combine(end_day, time(0), tz).astimezone(timezone.utc)
    me = ((get_state(s, "me") or {}).get("email") or "").lower()
    internal = {d.lower() for d in settings.internal_domains} | ({me.split("@")[-1]} if me else set())
    days = [start_day + timedelta(days=i) for i in range((end_day - start_day).days)]
    workdays = [d for d in days if d.weekday() in settings.work_days]

    events = (s.query(Event).filter(Event.start < hi, Event.end > lo, Event.cancelled.is_(False)).order_by(Event.start).all())
    history_from = s.query(Event.start).order_by(Event.start).first()

    # ---------------------------------------------------------------- days off and days onsite
    away: set[date] = set()
    onsite: set[date] = set()
    for e in events:
        if (e.show_as or "").lower() != "oof":
            continue
        st, en = _aware(e.start).astimezone(tz), _aware(e.end).astimezone(tz)
        for d in workdays:
            ws, we = _work_window(d, tz)
            overlap = min(en, we) - max(st, ws)
            if e.all_day and st.date() <= d < en.date() or overlap >= (we - ws) * 0.75:
                (away if e.personal else onsite).add(d)
    onsite -= away
    working = [d for d in workdays if d not in away]
    # Meetings and focus need the calendar; until its history has been fetched it may not reach back
    # over the whole period, so those are worked out over the days it does cover (per working week).
    cal_from = _aware(history_from[0]).astimezone(tz).date() if history_from else end_day
    covered = [d for d in working if d >= cal_from]
    focus_days = [d for d in covered if d not in onsite]
    per_week = len(settings.work_days) / max(1, len(covered))
    focus_per_week = len(settings.work_days) / max(1, len(focus_days))

    # ---------------------------------------------------------------- meetings
    meetings = [e for e in events if is_meeting(e, me)]
    attended = [e for e in meetings if (e.response or "organizer") in ATTENDED or (e.organizer_email or "").lower() == me]
    unanswered = [e for e in meetings if e not in attended and (e.response or None) in UNANSWERED]

    def dur(e: Event) -> timedelta:
        return min(_aware(e.end), hi) - max(_aware(e.start), lo)

    meet_time = sum((dur(e) for e in attended), timedelta())
    unanswered_time = sum((dur(e) for e in unanswered), timedelta())
    organised = [e for e in attended if (e.organizer_email or "").lower() == me]
    external = [e for e in attended if any((a.get("email") or "").split("@")[-1].lower() not in internal for a in _others(e, me))]
    outside = [e for e in attended if not _in_hours(_aware(e.start), tz) or not _in_hours(_aware(e.end) - timedelta(minutes=1), tz)]
    b2b = 0
    for a, b in zip(attended, attended[1:]):
        if _aware(a.start).astimezone(tz).date() == _aware(b.start).astimezone(tz).date() and \
                timedelta(0) <= _aware(b.start) - _aware(a.end) <= BACK_TO_BACK:
            b2b += 1

    # ---------------------------------------------------------------- focus
    focus_total, deep_blocks, fragmented = timedelta(), 0, timedelta()
    busy_by_day: dict[date, list] = defaultdict(list)
    for e in events:
        if e.all_day or is_background(e) or (e.show_as or "").lower() not in BLOCKING or (e.response or "") == "declined":
            continue
        if is_focus_block(e, me):
            continue
        st, en = _aware(e.start).astimezone(tz), _aware(e.end).astimezone(tz)
        busy_by_day[st.date()].append((st, en))
    per_day_focus: dict[date, float] = {}
    for d in focus_days:
        ws, we = _work_window(d, tz)
        busy = _merge([(max(a, ws), min(b, we)) for a, b in busy_by_day.get(d, []) if b > ws and a < we])
        cursor, day_focus = ws, timedelta()
        for a, b in busy + [(we, we)]:
            gap = a - cursor
            if gap >= MIN_FOCUS:
                day_focus += gap
                deep_blocks += gap >= DEEP_FOCUS
            elif gap > timedelta(0):
                fragmented += gap
            cursor = max(cursor, b)
        focus_total += day_focus
        per_day_focus[d] = _hours(day_focus)

    # ---------------------------------------------------------------- messages I sent
    sent = (s.query(Item.ts, Item.source).filter(Item.from_me.is_(True), Item.ts >= lo, Item.ts < hi).all())
    heat_sent = [[0] * 24 for _ in range(7)]
    after_hours = Counter()
    first_last: dict[date, list[datetime]] = defaultdict(list)
    by_channel = Counter()
    for ts, source in sent:
        local = _aware(ts).astimezone(tz)
        heat_sent[local.weekday()][local.hour] += 1
        by_channel[source] += 1
        if not _in_hours(local, tz):
            after_hours[source] += 1
        first_last[local.date()].append(local)
    heat_meet = [[0] * 24 for _ in range(7)]
    for e in attended:
        st, en = _aware(e.start).astimezone(tz), _aware(e.end).astimezone(tz)
        first_last[st.date()] += [st, en]
        t = st
        while t < en:
            nxt = min(en, (t + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0))
            heat_meet[t.weekday()][t.hour] += round((nxt - t).total_seconds() / 60)
            t = nxt
    evenings = sum(1 for d, ts in first_last.items() if d.weekday() in settings.work_days and
                   any(x.hour + x.minute / 60 >= settings.work_end_hour + 1 for x in ts))
    weekend_days = sum(1 for d, ts in first_last.items() if d.weekday() not in settings.work_days and ts)

    starts = [min(ts) for d, ts in first_last.items() if d in working and ts]
    ends = [max(ts) for d, ts in first_last.items() if d in working and ts]

    def clock(points: list[datetime]) -> str | None:
        if not points:
            return None
        m = median(p.hour * 60 + p.minute for p in points)
        return time(int(m // 60), int(m % 60)).strftime("%H:%M")

    kpis = {
        "meeting_hours_per_week": round(_hours(meet_time) * per_week, 1) if covered else None,
        "unanswered_hours_per_week": round(_hours(unanswered_time) * per_week, 1) if covered else None,
        "focus_hours_per_week": round(_hours(focus_total) * focus_per_week, 1) if focus_days else None,
        "deep_focus_blocks": deep_blocks,
        "after_hours_share": round(100 * sum(after_hours.values()) / len(sent)) if sent else None,
        "messages_per_day": round(len(sent) / max(1, len(working)), 1),
        "working_days": len(working),
        "calendar_days": len(covered),
        "days_away": len(away),
        "days_onsite": len([d for d in onsite if d in covered]),
    }
    if light:
        return {"kpis": kpis}

    # ---------------------------------------------------------------- replies
    replies = _replies(s, lo, hi, me)

    # ---------------------------------------------------------------- meetings by client and topic
    clients = dict(s.query(Client.id, Client.name))
    topics = {p.id: (p.name, p.client_id) for p in s.query(Project)}
    by_client: Counter = Counter()
    by_topic: Counter = Counter()
    for e in attended:
        cid = e.client_id or (topics.get(e.project_id, (None, None))[1] if e.project_id else None)
        by_client[clients.get(cid, "No client (internal, other)")] += dur(e).total_seconds() / 3600
        if e.project_id and e.project_id in topics:
            by_topic[topics[e.project_id][0]] += dur(e).total_seconds() / 3600

    # ---------------------------------------------------------------- weeks
    weekly = []
    for w in range(weeks):
        ws_day = start_day + timedelta(days=7 * w)
        we_day = ws_day + timedelta(days=7)
        wlo, whi = datetime.combine(ws_day, time(0), tz), datetime.combine(we_day, time(0), tz)
        has_cal = we_day > cal_from
        weekly.append({
            "week": ws_day.isoformat(),
            "calendar": has_cal,
            "meeting_hours": None if not has_cal else _hours(sum((min(_aware(e.end), whi) - max(_aware(e.start), wlo) for e in attended
                                         if _aware(e.start) < whi and _aware(e.end) > wlo), timedelta())),
            "focus_hours": None if not has_cal else round(sum(v for d, v in per_day_focus.items() if ws_day <= d < we_day), 1),
            "messages": sum(1 for ts, _ in sent if wlo <= _aware(ts) < whi),
            "after_hours": sum(1 for ts, _ in sent if wlo <= _aware(ts) < whi and not _in_hours(_aware(ts), tz)),
        })

    # ---------------------------------------------------------------- browser
    sites = (s.query(BrowseDay).filter(BrowseDay.day >= start_day, BrowseDay.day < end_day).all())
    browser_from = min((r.day for r in sites), default=None)
    per_site: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in sites:
        per_site[r.domain][0] += r.visits or 0
        per_site[r.domain][1] += r.seconds or 0
    kinds: Counter = Counter()
    for dom, (v, sec) in per_site.items():
        kinds[site_kind(dom)] += v
    total_visits = sum(kinds.values())
    top_sites = sorted(per_site.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))[:12]

    return {
        "period": {"from": start_day.isoformat(), "to": (end_day - timedelta(days=1)).isoformat(), "weeks": weeks},
        "work_hours": {"start": settings.work_start_hour, "end": settings.work_end_hour, "days": settings.work_days},
        "coverage": {
            "calendar_from": cal_from.isoformat() if history_from else None,
            "calendar_partial": bool(history_from) and cal_from > start_day,
            "browser_from": browser_from.isoformat() if browser_from else None,
        },
        "kpis": kpis,
        "meetings": {
            "count": len(attended),
            "hours": _hours(meet_time),
            "unanswered_count": len(unanswered),
            "unanswered_hours": _hours(unanswered_time),
            "organised_by_me": len(organised),
            "with_external": len(external),
            "outside_hours": len(outside),
            "back_to_back": b2b,
            "average_minutes": round(meet_time.total_seconds() / 60 / len(attended)) if attended else None,
            "by_client": [{"name": k, "hours": round(v, 1)} for k, v in by_client.most_common()],
            "by_topic": [{"name": k, "hours": round(v, 1)} for k, v in by_topic.most_common(10)],
        },
        "focus": {
            "hours": _hours(focus_total),
            "deep_blocks": deep_blocks,
            "fragmented_hours": _hours(fragmented),
            "share_of_work_hours": round(100 * focus_total.total_seconds() /
                                         max(1, len(focus_days) * (settings.work_end_hour - settings.work_start_hour) * 3600)),
        },
        "messages": {
            "sent": len(sent),
            "by_channel": dict(by_channel),
            "after_hours": dict(after_hours),
            "evenings": evenings,
            "weekend_days": weekend_days,
        },
        "day": {"typical_start": clock(starts), "typical_end": clock(ends)},
        "heatmap": {"sent": heat_sent, "meeting_minutes": heat_meet},
        "replies": replies,
        "weekly": weekly,
        "browser": {
            "sites": [{"domain": d, "kind": site_kind(d), "visits": v, "minutes": round(sec / 60)} for d, (v, sec) in top_sites],
            "kinds": [{"kind": k, "visits": v, "share": round(100 * v / total_visits)} for k, v in kinds.most_common() if v > 0],
        },
    }


def _replies(s: Session, lo: datetime, hi: datetime, me: str) -> dict:
    """How long people wait for my reply. Clock starts at the first message since my last one."""
    rows = (s.query(Item.thread_key, Item.source, Item.ts, Item.from_me, Item.sender_name, Item.sender_email, Item.participants)
            .filter(Item.ts >= lo - MAX_REPLY, Item.ts < hi, Item.automated.is_(False), Item.source.in_(("mail", "chat")))
            .order_by(Item.thread_key, Item.ts).all())
    waits: dict[str, list[float]] = defaultdict(list)
    people: dict[str, list[float]] = defaultdict(list)
    names: dict[str, str] = {}
    pending: dict[str, tuple] = {}
    for key, source, ts, from_me, sender, email, participants in rows:
        if source == "chat" and len(participants or []) > 3:
            continue  # busy group chats: not everything is addressed to me
        ts = _aware(ts)
        if not from_me:
            pending.setdefault(key, (ts, (email or "").lower(), sender))
            continue
        p = pending.pop(key, None)
        if not p or ts < lo:
            continue
        wait = ts - p[0]
        if timedelta(0) < wait <= MAX_REPLY:
            m = wait.total_seconds() / 60
            waits[source].append(m)
            if p[1]:
                people[p[1]].append(m)
                names[p[1]] = p[2] or p[1]

    def stats(xs: list[float]) -> dict:
        if not xs:
            return {"count": 0}
        return {"count": len(xs), "median_minutes": round(median(xs)), "median": _minutes_label(median(xs)),
                "within_hour": round(100 * sum(x <= 60 for x in xs) / len(xs)),
                "within_day": round(100 * sum(x <= 1440 for x in xs) / len(xs))}

    by_person = sorted(((e, xs) for e, xs in people.items() if len(xs) >= 3), key=lambda kv: -len(kv[1]))[:10]
    return {
        "all": stats([x for xs in waits.values() for x in xs]),
        "by_channel": {k: stats(v) for k, v in waits.items()},
        "by_person": [{"email": e, "name": names[e], **stats(xs)} for e, xs in by_person],
    }


def summary_text(s: Session, weeks: int = 4) -> str:
    """A few lines for prompts (Ask, learning)."""
    p = analyse(s, weeks)
    k, m, r = p["kpis"], p["meetings"], p["replies"]
    top = ", ".join(f"{c['name']} {c['hours']}h" for c in m["by_client"][:4])
    cal = "" if not p["coverage"]["calendar_partial"] else f" (calendar from {p['coverage']['calendar_from']} only)"
    lines = [
        f"Last {weeks} weeks ({p['period']['from']} to {p['period']['to']}), {k['working_days']} working days "
        f"({k['days_onsite']} onsite or at events), {k['days_away']} off{cal}:",
        f"- Meetings: {k['meeting_hours_per_week']} h a week attended (+{k['unanswered_hours_per_week']} h unanswered invites); "
        f"{m['organised_by_me']} of {m['count']} organised by me, {m['with_external']} with people outside, "
        f"{m['back_to_back']} back to back, {m['outside_hours']} outside working hours. By client: {top or 'none'}.",
        f"- Focus: {k['focus_hours_per_week']} h a week in blocks of an hour or more, {k['deep_focus_blocks']} blocks of 2 h+.",
        f"- Messages: {k['messages_per_day']} a working day; {k['after_hours_share']}% outside working hours; "
        f"{p['messages']['evenings']} evenings and {p['messages']['weekend_days']} weekend days with activity.",
        f"- Typical day: {p['day']['typical_start'] or '?'} to {p['day']['typical_end'] or '?'}.",
    ]
    if r["all"].get("count"):
        lines.append(f"- Replies: median {r['all']['median']}, {r['all']['within_hour']}% within an hour"
                     + "".join(f"; {ch} {v['median']}" for ch, v in r["by_channel"].items() if v.get("count")) + ".")
    if p["browser"]["kinds"]:
        lines.append("- Browser visits by kind of site: " + ", ".join(f"{x['kind']} {x['share']}%" for x in p["browser"]["kinds"][:6]) + ".")
    return "\n".join(lines)
