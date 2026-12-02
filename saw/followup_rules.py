"""Tidying finished items in Asked of me, I said I'd and Waiting on others by rule, without the AI model.

- In-the-moment promises ("join within two minutes", "meet in the lobby", "jumping on now") are tidied once that
  moment has clearly passed.
- A promise to meet or talk with someone on a given day, once the day has passed: if the calendar has a meeting with
  them since, that meeting is kept as evidence for the next step (which proposes "done"); if not, the item asks
  "Did this happen?". Never tidied: the call may have happened without a meeting on the calendar.
- Anything else with a deadline that has passed asks "Overdue: done or still needed?". Never tidied.
- The same piece of work listed more than once (often from different conversations) is merged into the oldest.

Tidied and merged items leave the lists, are logged in Done for you with the reason and the message they came from,
and can be undone. Nothing the person has decided is overridden, and an undone tidy or merge isn't redone unless the
item's wording changes.

The classifiers (`classify`, `duplicates`) are pure, so they can be tried on real lists without changing anything
(scripts/followup_dry_run.py).
"""

import logging
import re
import threading
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from .actions import ActionLog
from .calendar_kind import is_background
from .config import settings
from .followup import SHOWN, Followup, _aware, decide, fingerprint
from .knowledge import similar
from .models import Event, Item, Thread
from .state import get_state, set_state

log = logging.getLogger(__name__)

# Held while the rules or the AI check (saw/followup_check.py) change the lists, so the collection and Check what I've
# done never work on the same items at once. Within one process: the desktop app runs both in it.
BUSY = threading.Lock()

MOMENT_PASSED = timedelta(hours=6)  # an in-the-moment promise is over this long after it was made
SWEEP_KEY = "followup.rules.sweep"  # the day of the last sweep of all open items
RUN_KEY = "followup.rules.run"  # when the rules last ran, for "threads analysed since"
MAX_MEETING = 10  # a meeting with more people than this doesn't show I met someone
DUP_SAME = 0.7  # this similar on its own is the same piece of work
DUP_RELATED = 0.5  # ...or this similar, for the same client or topic with people in common

_N = r"(?:a|an|one|two|three|four|five|ten|fifteen|a few|few|couple of|a couple of|\d+)"
MINUTES = re.compile(rf"\b(?:within|in) {_N} ?(?:min|mins|minutes?|secs?|seconds?)\b", re.I)
PRESENCE = re.compile(r"\b(?:join\w*|meet\w*|call\w*|dial\w*|ring\w*|jump\w*|hop\w*|come|coming|head\w*|be there|"
                      r"arriv\w*|walk\w* over|pop\w*|grab\w*|on (?:my|the) way)\b", re.I)
IMMEDIATE = re.compile(r"\b(?:in the lobby|at reception|on (?:this|the) call|on my way|right now|now|right away|"
                       r"straight away|shortly|in a (?:sec|second|moment|tick|minute))\b", re.I)
CLOCK = re.compile(r"\b(?:at )?\d{1,2}[:.]\d{2}\s*(?:utc|am|pm)?\b|\b\d{1,2}\s*(?:am|pm)\b", re.I)
LATER_DAY = re.compile(r"\b(?:tomorrow|next week|next month|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                       r"later this week|on \d{1,2}(?:st|nd|rd|th)?\b|\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|"
                       r"nov|dec)\w*)", re.I)
MEETING = re.compile(r"\b(?:call|calls|meet|meeting|catch[- ]?up|talk|chat|speak|sync|session|discuss\w*|book time|"
                     r"connect with|walk \w+ through|go through \w+ with)\b", re.I)
SAME_DAY = re.compile(r"\b(?:today|tonight|this (?:morning|afternoon|evening)|(?:by|in|before) the (?:afternoon|"
                      r"morning|evening)|afternoon|end of (?:the )?day|eod|cob|close of business|later today)\b", re.I)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NOT_NAMES = {"I", "I'll", "Loryan", "Station", "Work", "WorkStation", "Monday", "Tuesday", "Wednesday", "Thursday",
             "Friday", "Saturday", "Sunday", "UTC", "AM", "PM", "Teams", "Microsoft", "Copilot", "Azure", "M365",
             "Try", "Join", "Meet", "Talk", "Chat", "Call", "Discuss", "Book", "Connect", "Catch", "Get", "Have"}


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(settings.timezone or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone shouldn't stop the rules
        return ZoneInfo("UTC")


def _day(d: date | datetime) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def due_date(due: str | None) -> date | None:
    """The last day a `due` covers: "2026-11-02", "2026-10-26 to 2026-11-01", "Week commencing 2026-11-09"."""
    days = [date.fromisoformat(d) for d in re.findall(r"\d{4}-\d{2}-\d{2}", due or "")]
    if not days:
        return None
    last = max(days)
    return last + timedelta(days=6) if re.search(r"week (?:commencing|of|starting)", due or "", re.I) else last


def _due_time(due: str | None) -> datetime | None:
    m = re.search(r"(\d{4}-\d{2}-\d{2})[ T](\d{1,2}):(\d{2})\s*(utc|z)?", due or "", re.I)
    if not m:
        return None
    return datetime.combine(date.fromisoformat(m[1]), time(int(m[2]), int(m[3])), tzinfo=timezone.utc)


def said_day(text: str, said: date) -> date | None:
    """The day wording like "today", "tomorrow", "before Monday" points at, from the day it was said. "Until next week"
    or "after Monday" is when something can start, not a deadline, so it's left out."""
    low = re.sub(r"\b(?:until|till|after|from)\s+(?:next week|tomorrow|(?:next |this )?\w+day)\b", "", text.lower())
    if SAME_DAY.search(low):
        return said
    if "tomorrow" in low:
        return said + timedelta(days=1)
    m = re.search(r"\b(?:on|by|before|this|next)? ?(" + "|".join(WEEKDAYS) + r")\b", low)
    if m:
        ahead = (WEEKDAYS.index(m[1]) - said.weekday()) % 7 or 7
        return said + timedelta(days=ahead)
    if "next week" in low:
        return said + timedelta(days=7 - said.weekday() + 4)  # Friday of next week
    return None


def names_in(text: str, person: str | None = None) -> list[str]:
    """Who an item names: capitalised words that aren't the start of it or known non-names, plus its person."""
    words = re.findall(r"(?<![\w@])([A-Z][a-z][\w'’-]*)", text)
    out = [w.rstrip("'’s") if w.endswith(("'s", "’s")) else w for w in words[1:] if w not in NOT_NAMES]
    if person:
        out += [p for p in re.findall(r"[A-Z][a-z][\w'’-]*", person)[:1]]
    seen: list[str] = []
    for w in out:
        if w not in seen and w not in NOT_NAMES:
            seen.append(w)
    return seen


def classify(lst: str, text: str, due: str | None, person: str | None, said_at: datetime, now: datetime,
             tz: ZoneInfo | None = None) -> dict | None:
    """What the rules make of one item, or None to leave it. Pure: no database.

    {"rule": "moment", "reason"} tidy it · {"rule": "meeting", "names", "day", "reason"} check the calendar ·
    {"rule": "overdue", "day", "reason"} ask "done or still needed?"."""
    tz = tz or ZoneInfo("UTC")
    said_at, now = _aware(said_at), _aware(now)
    said = said_at.astimezone(tz).date()
    today = now.astimezone(tz).date()
    later = LATER_DAY.search(text)
    clock = _due_time(due)
    minutes = MINUTES.search(text)
    cue = IMMEDIATE.search(text) or CLOCK.search(text)
    if minutes or (PRESENCE.search(text) and not later and (cue or clock)):
        if now < max(said_at, clock or said_at) + MOMENT_PASSED:
            return None
        hint = (minutes or cue).group(0) if (minutes or cue) else "at that time"
        return {"rule": "moment", "reason": f"It was for that moment (“{hint}”), which passed on "
                                            f"{_day(said_at.astimezone(tz))}."}
    day = due_date(due) or said_day(text, said)
    involves_me = lst != "theirs" or re.search(r"\b(?:loryan|me|you)\b", text, re.I)
    # Only when meeting is what the item is about: "Join a call with Rhys", not "Install the tool ... a session later".
    head = " ".join(text.split(";")[0].split()[:4])
    if MEETING.search(head) and involves_me:
        names = names_in(text, person)
        if names:
            if day is None or day >= today:
                return None
            return {"rule": "meeting", "names": names, "day": day.isoformat(),
                    "reason": f"It was meant to happen by {_day(day)}."}
    if day is not None and day < today:
        return {"rule": "overdue", "day": day.isoformat(), "reason": f"It was due {_day(day)}."}
    return None


def _different_people(a: str, b: str) -> bool:
    na, nb = set(names_in(a)), set(names_in(b))
    return bool(na - nb) and bool(nb - na)


def duplicates(items: list[dict]) -> list[tuple[dict, dict, float]]:
    """Pairs (duplicate, kept, score): the same piece of work listed more than once, in the same list. The oldest is
    kept. Pure. Each item: {"id", "list", "text", "first_seen", "client_id", "project_id", "people": set}."""
    out: list[tuple[dict, dict, float]] = []
    by_list: dict[str, list[dict]] = {}
    for a in items:
        by_list.setdefault(a["list"], []).append(a)
    for rows in by_list.values():
        rows = sorted(rows, key=lambda a: (_aware(a["first_seen"]), a["id"]))
        kept: list[dict] = []
        for a in rows:
            best, score = None, 0.0
            for k in kept:
                sc = similar(a["text"], k["text"])
                related = ((a.get("project_id") and a.get("project_id") == k.get("project_id"))
                           or (a.get("client_id") and a.get("client_id") == k.get("client_id")))
                if _different_people(a["text"], k["text"]):
                    continue  # "Add Richard Jones to the tenant" and "Add Jack Turner to the tenant" are two jobs
                if sc >= DUP_SAME or (sc >= DUP_RELATED and related and a.get("people", set()) & k.get("people", set())):
                    if sc > score:
                        best, score = k, sc
            if best:
                out.append((a, best, score))
            else:
                kept.append(a)
    return out


# --- applying them -------------------------------------------------------------------------------------------------

def _people(t: Thread | None, person: str | None, me: str | None) -> set[str]:
    """Everyone in the conversation but me, by email (or name), plus the item's person."""
    out = {(p.get("email") or p.get("name") or "").lower() for p in (t.participants or []) if isinstance(p, dict)} if t else set()
    if person:
        out.add(person.split(",")[0].strip().lower())
    out -= {"", (me or "").lower()}
    return out


def source(s: Session, f: Followup, t: Thread | None) -> dict:
    """The message an item most likely came from: who said it, when, and the words."""
    q = s.query(Item).filter(Item.thread_key == f.thread_key)
    if _aware(f.first_seen):
        q = q.filter(Item.ts <= _aware(f.first_seen) + timedelta(minutes=5))
    items = q.order_by(Item.ts.desc()).limit(60).all()
    if f.list == "mine":
        items = [i for i in items if i.from_me] or items
    else:
        first = (f.person or "").split()[0].lower() if f.person else ""
        theirs = [i for i in items if not i.from_me]
        items = [i for i in theirs if first and first in (i.sender_name or "").lower()] or theirs or items
    best = max(items, key=lambda i: similar(f.text, i.body or ""), default=None) if items else None
    if best is None:
        when = _aware(t.last_ts) if t else _aware(f.first_seen)
        return {"quote": None, "who": f.person, "when": when, "thread_key": f.thread_key, "title": t.title if t else None}
    body = re.sub(r"\s+", " ", best.body or "").strip()
    return {"quote": body[:240] + ("…" if len(body) > 240 else ""), "who": "You" if best.from_me else best.sender_name,
            "when": _aware(best.ts), "thread_key": f.thread_key, "title": t.title if t else None}


def _ev(src: dict) -> dict:
    return {**src, "when": src["when"].isoformat() if src.get("when") else None}


def meetings_with(s: Session, names: list[str], since: datetime, until: datetime) -> list[Event]:
    """Meetings (not cancelled, not too big) from `since` with anyone whose name has one of these words."""
    want = {n.lower() for n in names}
    out = []
    for e in (s.query(Event).filter(Event.start >= since, Event.start <= until, Event.cancelled.is_(False))
              .order_by(Event.start)):
        people = [a for a in (e.attendees or []) if isinstance(a, dict)]
        if len(people) > MAX_MEETING or is_background(e):
            continue
        who = " ".join([a.get("name") or "" for a in people] + [e.organizer_name or ""]).lower()
        if want & set(re.findall(r"[a-z][\w'-]*", who)):
            out.append(e)
    return out


def _my_text(s: Session, f: Followup) -> str | None:
    """The wording when I last decided about this item, from the log."""
    e = (s.query(ActionLog).filter(ActionLog.followup_id == f.id, ActionLog.actor == "me",
                                   ActionLog.action.in_(("changed", "undone", "confirmed")))
         .order_by(ActionLog.id.desc()).first())
    return (e.subject or {}).get("text") if e else None


def eligible(s: Session, f: Followup) -> bool:
    """Open (or proposed by the rules), still listed, and not something I've decided on, unless its wording has
    changed since."""
    if f.gone_at is not None or f.state not in SHOWN:
        return False
    if f.decided_by != "me":
        return True
    mine = _my_text(s, f)
    return mine is not None and fingerprint(mine) != f.fingerprint


def apply(s: Session, rows: list[Followup], now: datetime | None = None, me: str | None = None) -> dict:
    """Run the rules over these items. Returns counts of what was done."""
    now = now or datetime.now(timezone.utc)
    tz = _tz()
    stats = {"tidied": 0, "overdue": 0, "did_it_happen": 0, "met": 0, "merged": 0}
    rows = [f for f in rows if eligible(s, f)]
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_({f.thread_key for f in rows}))} if rows else {}
    for f in rows:
        t = threads.get(f.thread_key)
        if t is None or t.automated:
            continue
        basis = f"{f.fingerprint}|{f.due or ''}"
        if (f.proposal or {}).get("basis") == basis and (f.state == "proposed" or f.proposal.get("verdict") == "met"):
            continue  # already settled for this wording
        src = source(s, f, t)
        said_at = src["when"] or _aware(f.first_seen) or now
        v = classify(f.list, f.text, f.due, f.person, said_at, now, tz)
        if v is None:
            if f.state == "proposed" and f.decided_by == "auto":
                # Its wording or date has changed and the question no longer applies.
                decide(s, f, "open", by="auto", now=now, action="changed", reason="Its date or wording changed.")
                f.proposal = None
            continue
        if v["rule"] == "moment":
            decide(s, f, "tidied", by="auto", now=now, action="tidied", reason=v["reason"], evidence=[_ev(src)])
            f.proposal = {"verdict": "moment_passed", "reason": v["reason"], "evidence": [_ev(src)], "basis": basis,
                          "checked_at": now.isoformat()}
            stats["tidied"] += 1
        elif v["rule"] == "meeting":
            since = datetime.combine(said_at.astimezone(tz).date(), time(), tzinfo=tz)
            met = meetings_with(s, v["names"], since, now)
            if met:
                e = met[0]
                ev = {"kind": "meeting", "quote": e.subject, "who": ", ".join(
                    a.get("name") or "" for a in (e.attendees or [])[:6] if isinstance(a, dict)),
                      "when": _aware(e.start).isoformat(), "event_id": e.id, "thread_key": None, "title": e.subject}
                if (f.proposal or {}).get("basis") != basis:
                    f.proposal = {"verdict": "met", "reason": f"You had a meeting with {v['names'][0]} since.",
                                  "evidence": [ev, _ev(src)], "basis": basis, "checked_at": now.isoformat(),
                                  **_carry(f.proposal)}
                    stats["met"] += 1
                continue
            _propose(s, f, "did_it_happen", f"{v['reason']} There's no meeting with {', '.join(v['names'][:2])} "
                     "on your calendar since.", [_ev(src)], basis, now)
            stats["did_it_happen"] += 1
        elif v["rule"] == "overdue":
            _propose(s, f, "overdue", v["reason"], [_ev(src)], basis, now)
            stats["overdue"] += 1
    stats["merged"] = merge_duplicates(s, now, me)
    return stats


def _propose(s, f, verdict, reason, evidence, basis, now):
    f.proposal = {"verdict": verdict, "reason": reason, "evidence": evidence, "basis": basis,
                  "checked_at": now.isoformat(), **_carry(f.proposal)}
    if f.state != "proposed":
        decide(s, f, "proposed", by="auto", now=now, action="proposed", reason=reason, evidence=evidence)


def _carry(p: dict | None) -> dict:
    """What the evidence check (followup_check) noted about an item, kept when the rules ask a new question."""
    return {k: p[k] for k in ("check", "not_same") if p and k in p}


def merge_duplicates(s: Session, now: datetime, me: str | None = None) -> int:
    """Merge items listed more than once into the oldest. Looks across all open items, since duplicates are often
    in different conversations."""
    rows = [f for f in s.query(Followup).filter(Followup.gone_at.is_(None), Followup.state.in_(SHOWN)) if eligible(s, f)]
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_({f.thread_key for f in rows}))} if rows else {}
    items = []
    for f in rows:
        t = threads.get(f.thread_key)
        if t is None or t.automated:
            continue
        items.append({"id": f.id, "list": f.list, "text": f.text, "first_seen": f.first_seen, "client_id": t.client_id,
                      "project_id": t.project_id, "people": _people(t, f.person, me), "row": f, "thread": t})
    n = 0
    for dup, kept, score in duplicates(items):
        f, k, kt = dup["row"], kept["row"], kept["thread"]
        reason = f"The same as “{k.text[:120]}”, from {kt.title or 'another conversation'}, which is kept."
        src = source(s, k, kt)
        decide(s, f, "merged", by="auto", now=now, action="merged", reason=reason,
               evidence=[_ev(source(s, f, dup["thread"])), _ev(src)], merged_into=k.id)
        n += 1
    return n


def run(s: Session, now: datetime | None = None) -> dict:
    """After each collection: items from conversations analysed since the last run; once a day, every open item.
    Skipped while Check what I've done is running (it runs the rules itself)."""
    if not BUSY.acquire(blocking=False):
        return {}
    try:
        return _run(s, now)
    finally:
        BUSY.release()


def _run(s: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    me = (get_state(s, "me") or {}).get("email")
    today = now.astimezone(_tz()).date().isoformat()
    q = s.query(Followup).filter(Followup.gone_at.is_(None), Followup.state.in_(SHOWN))
    if get_state(s, SWEEP_KEY) != today:
        rows = q.all()
        set_state(s, SWEEP_KEY, today)
    else:
        last = get_state(s, RUN_KEY)
        since = datetime.fromisoformat(last) if last else now - timedelta(days=1)
        rows = q.filter(Followup.last_seen >= since).all()
    set_state(s, RUN_KEY, now.isoformat())
    stats = apply(s, rows, now, me)
    if any(stats.values()):
        log.info("follow-up rules: %s", stats)
    return {f"followup_{k}": v for k, v in stats.items()}

