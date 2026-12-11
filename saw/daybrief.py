"""Start my day and Wrap up my day (#122): summaries on Today, from what WorkStation already has. Nothing is sent.

Start my day: today's meetings in order (what each is about, who's external, the latest conversation with those
people), flags (no agenda, back to back, external and needing prep), and what needs me. Wrap up my day: what came in
today, sorted into needs me / can wait / can ignore, what I promised today, and a ranked list for tomorrow with
tomorrow's first meetings.

The lists are built here, so every item is real and the summary works without a model. With one, it writes the
headline, picks the meeting to prepare for first and adds a short note to each item; it can't add items. The last
of each is kept, per day, until asked again.
"""

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from .calendar_kind import is_background
from . import llm_usage
from .config import settings
from .crimes import internal_domains
from .followup import Followup, open_lists
from .models import Event, Item, Task, Thread
from .state import get_state, set_state
from .text import aware, iso_z

log = logging.getLogger(__name__)

KINDS = ("start", "wrap")
KEY = "day.{kind}"
CLOSED = ("done", "dismissed", "acknowledged")
GAP = timedelta(minutes=5)  # meetings closer than this are back to back
AGENDA_CHARS = 40  # an invite with less text than this has no agenda

START_SYSTEM = """You are WorkStation, helping {given} start the day. You get today's meetings (m1, m2...) with
their flags and the latest conversation with the people in each, then what needs {given} (n1, n2...). Write a short,
scannable start-of-day summary.

Rules:
- Only use what's given. Names, times, what was actually said. No generic advice.
- Write to {given} as "you". Never write the ids (m1, n2...) in your sentences; they only go in the JSON keys.
- "first": the one meeting to prepare for first, and why in one sentence. External meetings and ones where {given}
  presents or decides come first. null if there are no meetings.
- A note per meeting (at most one sentence): what {given} needs from it or should have ready. Skip ones with nothing.
- A note per needs-me item (at most one sentence): what's being asked. Skip ones with nothing.
- {english}. Plain, direct.

Respond with JSON only:
{{"headline": "one or two sentences: the shape of the day",
  "first": {{"ref": "m1", "why": "..."}},
  "meetings": {{"m1": "note"}},
  "needs_me": {{"n1": "note"}}}}"""

WRAP_SYSTEM = """You are WorkStation, helping {given} wrap up the day. You get what {given} did today (replies,
things closed, meetings held, tasks completed), the conversations that came in today (c1, c2...), each with its
status and summary, what {given} promised today (p1...), open tasks (t1...) and tomorrow's first meetings.

Rules:
- Only use what's given. Don't invent items.
- Write to {given} as "you". Use ids only in the JSON lists and refs; never write them (c1, p2...) in a sentence.
- "achieved": one or two short sentences, at most 35 words, on what {given} got done today: the most worthwhile
  things by name, not a count of everything. Warm but not gushing. If little was done, say so kindly.
- "headline": one sentence, at most 25 words: what's still open going into tomorrow.
- "action": ids that still need {given}, most consequential first. "later": ids that can safely wait.
  "ignore": ids {given} can ignore (FYIs, noise, already handled). Every c id goes in exactly one.
- "tomorrow": the ids (c, p or t) to do first tomorrow, most consequential first, at most 4, each with why in at
  most 15 words.
- {english}. Plain, direct.

Respond with JSON only:
{{"achieved": "...", "headline": "...",
  "action": ["c1"], "later": ["c2"], "ignore": ["c3"],
  "tomorrow": [{{"ref": "c1", "why": "..."}}]}}"""

TOMORROW = 4


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def _day(now: datetime) -> tuple[date, datetime, datetime]:
    d = now.astimezone(_tz()).date()
    start = datetime.combine(d, time.min, _tz())
    return d, start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def _me(s: Session) -> dict:
    return get_state(s, "me") or {}


def _clip(text: str | None, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _local(dt: datetime | None) -> str:
    return aware(dt).astimezone(_tz()).strftime("%H:%M") if dt else "?"


def _external(emails: list[str], internal: set[str]) -> list[str]:
    return sorted({e for e in emails if "@" in e and not any(e.endswith("@" + d) or e.endswith("." + d) for d in internal)})


BIG_GROUP = 15  # a conversation with more people than this says little about one meeting


WORD = re.compile(r"[a-z0-9]{3,}")
STOP = {"the", "and", "for", "with", "meeting", "call", "sync", "catch", "weekly", "daily", "re", "fw", "fwd"}


def _words(text: str | None) -> set[str]:
    return {w for w in WORD.findall((text or "").lower()) if w not in STOP}


def _latest_with(s: Session, emails: list[str], since: datetime, project_id: int | None = None,
                 external: list[str] | None = None, subject: str | None = None) -> Thread | None:
    """The conversation that best goes with this meeting: its own chat or a thread with the same title first, then
    one with two of its people (or the only one), anyone from outside, or the meeting's topic. A single colleague in
    common and big group chats say little. Newest wins a tie."""
    want = {e.lower() for e in emails}
    outside = {e.lower() for e in external or []}
    title = _words(subject)
    if not want:
        return None
    need = min(2, len(want))
    best, best_score = None, 0
    for t in (s.query(Thread).filter(Thread.automated.is_(False), Thread.last_ts >= since)
              .order_by(Thread.last_ts.desc()).limit(500)):
        people = {(p.get("email") or "").lower() for p in t.participants or [] if isinstance(p, dict)}
        overlap = len(people & want)
        same_topic = bool(project_id) and t.project_id == project_id
        tw = _words(t.title)
        same_title = bool(title) and len(title & tw) >= max(1, round(0.6 * len(title)))
        if overlap < need and not ((same_topic or same_title or people & outside) and overlap):
            continue
        if len(people) > BIG_GROUP and len(want) <= BIG_GROUP // 2:
            continue
        score = overlap + (3 if same_topic else 0) + (5 if same_title else 0)
        score -= 2 if len(people) > max(4, 2 * len(want) + 1) else 0  # a much bigger group than the meeting
        if score > best_score:  # newest first, so a tie keeps the most recent
            best, best_score = t, score
    return best


# Ids the model wrote into a sentence despite being asked not to: "(c10)" and "(c4, c7)" are dropped; one used as a
# word ("promised in p4", "the installer in c1") becomes the item's name.
CITED = re.compile(r"\s*\((?:[cmnpt]\d{1,2}(?:\s*[,;/&]\s*|\s+and\s+)?)+\)")
BARE = re.compile(r"\b[cmnpt]\d{1,2}\b")


def _no_refs(names: dict[str, str] | None, text: str) -> str:
    out = CITED.sub("", text)
    out = BARE.sub(lambda m: f"\u201c{names[m.group(0)]}\u201d" if names and names.get(m.group(0)) else "", out)
    out = re.sub(r"\s{2,}", " ", out)
    return re.sub(r"\s+([.,;:])", r"\1", out).strip()


def _names(f: dict) -> dict[str, str]:
    out = {}
    for k in ("meetings", "needs_me", "came_in"):
        for x in f.get(k) or []:
            out[x["ref"]] = _clip(x.get("subject") or x.get("title") or "", 60)
    for x in f.get("promised") or []:
        out[x["ref"]] = _clip(x["text"], 60)
    for x in f.get("tasks") or []:
        out[x["ref"]] = _clip(x["title"], 60)
    return {k: v for k, v in out.items() if v}


def _thread(t: Thread) -> dict:
    return {"key": t.key, "title": t.title, "source": t.source, "last_ts": iso_z(aware(t.last_ts)) if t.last_ts else None,
            "status": t.status, "summary": _clip(t.summary, 300) or None}


def _meetings(s: Session, start: datetime, end: datetime, me_email: str) -> list[Event]:
    rows = (s.query(Event).filter(Event.start < end, Event.end > start, Event.cancelled.is_(False), Event.personal.is_(False),
                                  Event.all_day.is_(False)).order_by(Event.start).all())
    return [e for e in rows if not is_background(e)
            and any((a.get("email") or "").lower() != me_email for a in e.attendees or [])]


def start_facts(s: Session, now: datetime) -> dict:
    """Today's meetings with their flags and the latest conversation with those people, and what needs me."""
    d, start, end = _day(now)
    me = _me(s)
    me_email = (me.get("email") or "").lower()
    internal = internal_domains(me_email)
    events = _meetings(s, start, end, me_email)
    meetings = []
    for i, e in enumerate(events):
        emails = [(a.get("email") or "").lower() for a in e.attendees or [] if (a.get("email") or "").lower() != me_email]
        ext = _external(emails, internal)
        prev, nxt = (events[i - 1] if i else None), (events[i + 1] if i + 1 < len(events) else None)
        back_to_back = bool((prev and aware(e.start) - aware(prev.end) < GAP) or (nxt and aware(nxt.start) - aware(e.end) < GAP))
        latest = _latest_with(s, emails, now - timedelta(days=30), e.project_id, ext, e.subject)
        agenda = len((e.body_preview or "").strip()) >= AGENDA_CHARS
        meetings.append({
            "ref": f"m{i + 1}", "id": e.id, "subject": e.subject, "start": iso_z(aware(e.start)), "end": iso_z(aware(e.end)),
            "organised_by_me": bool(me_email) and (e.organizer_email or "").lower() == me_email,
            "organizer": e.organizer_name, "people": len(emails), "external": ext[:12],
            "agenda": _clip(e.body_preview, 400) if agenda else None, "online": bool(e.join_url),
            "flags": [f for f, on in (("no agenda", not agenda), ("back to back", back_to_back),
                                      ("external, needs prep", bool(ext))) if on],
            "latest": _thread(latest) if latest else None,
        })
    needs = (s.query(Thread).filter(Thread.automated.is_(False), Thread.status == "waiting_on_me",
                                    Thread.last_ts >= now - timedelta(days=14))
             .order_by(Thread.importance.desc(), Thread.last_ts.desc()).limit(8).all())
    return {"date": d.isoformat(), "meetings": meetings,
            "needs_me": [{"ref": f"n{i + 1}", **_thread(t)} for i, t in enumerate(needs)]}


def wrap_facts(s: Session, now: datetime) -> dict:
    """What came in today, what I promised today, open tasks, and tomorrow's first meetings."""
    d, start, end = _day(now)
    me_email = (_me(s).get("email") or "").lower()
    keys = {k for (k,) in s.query(Item.thread_key).filter(Item.ts >= start, Item.ts < end, Item.from_me.is_(False),
                                                          Item.automated.is_(False))}
    came_in = (s.query(Thread).filter(Thread.key.in_(keys), Thread.automated.is_(False))
               .order_by(Thread.importance.desc(), Thread.last_ts.desc()).limit(25).all()) if keys else []
    # A promise doesn't say when it was made: these are the ones in conversations I wrote in today.
    mine_today = {k for (k,) in s.query(Item.thread_key).filter(Item.ts >= start, Item.ts < end, Item.from_me.is_(True))}
    promised = []
    convs = (s.query(Thread).filter(Thread.key.in_(mine_today), Thread.status.notin_(CLOSED)).all()) if mine_today else []
    lists = open_lists(s, convs)  # leaves out what I've marked done, no longer needed or on hold
    for t in convs:
        for c in lists[t.key]["mine"]:
            if c.get("text"):
                promised.append({"text": _clip(c["text"], 200), "thread": t.key, "title": t.title})
    tasks = (s.query(Task).filter(Task.status != "completed").order_by(Task.due_at.is_(None), Task.due_at).limit(8).all())
    tomorrow = _meetings(s, end, end + timedelta(days=1), me_email)[:4]
    # What I got done: conversations I wrote in, ones I closed, meetings held, tasks completed.
    replied = (s.query(Thread).filter(Thread.key.in_(mine_today), Thread.automated.is_(False))
               .order_by(Thread.importance.desc(), Thread.last_ts.desc()).all()) if mine_today else []
    closed = (s.query(Thread).filter(Thread.status.in_(CLOSED), Thread.status_locked_at >= start, Thread.status_locked_at < end)
              .order_by(Thread.importance.desc()).all())
    held = [e for e in _meetings(s, start, end, me_email) if aware(e.end) <= now]
    finished = s.query(Task).filter(Task.completed_at >= start, Task.completed_at < end).all()
    done = {
        "replied": len(replied), "replied_titles": [t.title for t in replied[:8] if t.title],
        "closed": len(closed), "closed_titles": [t.title for t in closed[:8] if t.title],
        "meetings": len(held), "meeting_titles": [e.subject for e in held[:8] if e.subject],
        "tasks": len(finished), "task_titles": [t.title for t in finished[:8] if t.title],
    }
    return {
        "date": d.isoformat(),
        "done": done,
        "came_in": [{"ref": f"c{i + 1}", **_thread(t)} for i, t in enumerate(came_in)],
        "promised": [{"ref": f"p{i + 1}", **p} for i, p in enumerate(promised[:10])],
        "tasks": [{"ref": f"t{i + 1}", "id": t.id, "title": t.title, "due": iso_z(aware(t.due_at)) if t.due_at else None}
                  for i, t in enumerate(tasks)],
        "tomorrow_meetings": [{"id": e.id, "subject": e.subject, "start": iso_z(aware(e.start))} for e in tomorrow],
    }


# ---------------------------------------------------------------- the model's part


def _start_material(f: dict) -> str:
    lines = [f"Today is {f['date']}.", "Meetings:" if f["meetings"] else "No meetings with other people today."]
    for m in f["meetings"]:
        lines.append(f"[{m['ref']}] {_local(datetime.fromisoformat(m['start'].replace('Z', '+00:00')))}–"
                     f"{_local(datetime.fromisoformat(m['end'].replace('Z', '+00:00')))} {m['subject']} "
                     f"({'organised by me' if m['organised_by_me'] else 'organiser ' + (m['organizer'] or '?')}, {m['people']} others"
                     f"{', external: ' + ', '.join(m['external']) if m['external'] else ''}). Flags: {', '.join(m['flags']) or 'none'}.")
        if m["agenda"]:
            lines.append(f"    Invite: {m['agenda']}")
        if m["latest"]:
            lines.append(f"    Latest with them: {m['latest']['title']}: {m['latest']['summary'] or ''}")
    lines.append("Needs me:" if f["needs_me"] else "Nothing waiting on me.")
    lines += [f"[{n['ref']}] {n['title']}: {n['summary'] or ''}" for n in f["needs_me"]]
    return "\n".join(lines)


def _wrap_material(f: dict) -> str:
    d = f.get("done") or {}
    lines = [f"Today is {f['date']}.", "What I did today:",
             f"- Replied or wrote in {d.get('replied', 0)} conversations: {'; '.join(d.get('replied_titles') or []) or 'none'}",
             f"- Closed {d.get('closed', 0)}: {'; '.join(d.get('closed_titles') or []) or 'none'}",
             f"- Meetings held: {d.get('meetings', 0)}: {'; '.join(d.get('meeting_titles') or []) or 'none'}",
             f"- Tasks completed: {d.get('tasks', 0)}: {'; '.join(d.get('task_titles') or []) or 'none'}",
             "Came in today:" if f["came_in"] else "Nothing new came in today."]
    lines += [f"[{c['ref']}] ({c['status']}) {c['title']}: {c['summary'] or ''}" for c in f["came_in"]]
    if f["promised"]:
        lines.append("I promised today:")
        lines += [f"[{p['ref']}] {p['text']} (in: {p['title']})" for p in f["promised"]]
    if f["tasks"]:
        lines.append("Open tasks:")
        lines += [f"[{t['ref']}] {t['title']}{' (due ' + t['due'][:10] + ')' if t['due'] else ''}" for t in f["tasks"]]
    if f["tomorrow_meetings"]:
        lines.append("Tomorrow starts with: " + "; ".join(
            f"{_local(datetime.fromisoformat(m['start'].replace('Z', '+00:00')))} {m['subject']}" for m in f["tomorrow_meetings"]))
    return "\n".join(lines)


def _plain_start(f: dict) -> dict:
    n, ext = len(f["meetings"]), sum(1 for m in f["meetings"] if m["external"])
    headline = (f"{n} meeting{'s' if n != 1 else ''} today{f', {ext} with people outside' if ext else ''}, and "
                f"{len(f['needs_me'])} conversation{'s' if len(f['needs_me']) != 1 else ''} waiting on you."
                if n else f"No meetings with other people today, and {len(f['needs_me'])} conversations waiting on you.")
    first = next((m for m in f["meetings"] if m["external"]), f["meetings"][0] if f["meetings"] else None)
    return {"headline": headline, "first": {"ref": first["ref"], "why": None} if first else None, "meetings": {}, "needs_me": {}}


def _plain_achieved(f: dict) -> str:
    d = f.get("done") or {}
    bits = [f"replied in {n} conversation{'s' if n != 1 else ''}" for n in [d.get("replied", 0)] if n]
    bits += [f"closed {n}" for n in [d.get("closed", 0)] if n]
    bits += [f"had {n} meeting{'s' if n != 1 else ''}" for n in [d.get("meetings", 0)] if n]
    bits += [f"completed {n} task{'s' if n != 1 else ''}" for n in [d.get("tasks", 0)] if n]
    if not bits:
        return "A quiet day: nothing sent, closed or held."
    return "Today you " + (", ".join(bits[:-1]) + " and " + bits[-1] if len(bits) > 1 else bits[0]) + "."


def _plain_wrap(f: dict) -> dict:
    action = [c["ref"] for c in f["came_in"] if c["status"] == "waiting_on_me"]
    later = [c["ref"] for c in f["came_in"] if c["status"] == "waiting_on_others"]
    ignore = [c["ref"] for c in f["came_in"] if c["ref"] not in action and c["ref"] not in later]
    tomorrow = [{"ref": r, "why": None} for r in (action + [p["ref"] for p in f["promised"]])[:TOMORROW]]
    headline = (f"{len(f['came_in'])} conversation{'s' if len(f['came_in']) != 1 else ''} came in today; "
                f"{len(action)} still need{'s' if len(action) == 1 else ''} you.") if f["came_in"] else "Nothing new came in today."
    return {"achieved": _plain_achieved(f), "headline": headline, "action": action, "later": later, "ignore": ignore,
            "tomorrow": tomorrow}


def _keep(data: dict, f: dict, kind: str) -> dict:
    """The model's answer, kept to refs that exist; anything it leaves out falls back to the plain sort."""
    plain = _plain_start(f) if kind == "start" else _plain_wrap(f)
    if not isinstance(data, dict):
        return plain
    names = _names(f)
    if kind == "start":
        refs = {m["ref"] for m in f["meetings"]}
        nrefs = {n["ref"] for n in f["needs_me"]}
        first = data.get("first") if isinstance(data.get("first"), dict) and data["first"].get("ref") in refs else plain["first"]
        return {
            "headline": _no_refs(names, _clip(str(data.get("headline") or plain["headline"]), 400)),
            "first": {"ref": first["ref"], "why": _no_refs(names, _clip(str(first.get("why") or ""), 300)) or None} if first else None,
            "meetings": {k: _no_refs(names, _clip(str(v), 300)) for k, v in (data.get("meetings") or {}).items() if k in refs and v},
            "needs_me": {k: _no_refs(names, _clip(str(v), 300)) for k, v in (data.get("needs_me") or {}).items() if k in nrefs and v},
        }
    crefs = [c["ref"] for c in f["came_in"]]
    allrefs = set(crefs) | {p["ref"] for p in f["promised"]} | {t["ref"] for t in f["tasks"]}
    seen: set[str] = set()
    out = {}
    for bucket in ("action", "later", "ignore"):
        out[bucket] = [r for r in (data.get(bucket) or []) if r in crefs and r not in seen and not seen.add(r)]
    for r in crefs:  # anything the model didn't place goes where the plain sort puts it
        if r not in seen:
            out[next(b for b in ("action", "later", "ignore") if r in plain[b])].append(r)
    tomorrow = [{"ref": x["ref"], "why": _no_refs(names, _clip(str(x.get("why") or ""), 160)) or None}
                for x in (data.get("tomorrow") or []) if isinstance(x, dict) and x.get("ref") in allrefs][:TOMORROW]
    return {"achieved": _no_refs(names, _clip(str(data.get("achieved") or plain["achieved"]), 300)),
            "headline": _no_refs(names, _clip(str(data.get("headline") or plain["headline"]), 240)), **out,
            "tomorrow": tomorrow or plain["tomorrow"]}


def make(s: Session, kind: str, now: datetime | None = None, complete=None) -> dict:
    if kind not in KINDS:
        raise ValueError(kind)
    now = now or datetime.now(timezone.utc)
    f = start_facts(s, now) if kind == "start" else wrap_facts(s, now)
    used_model = False
    if settings.llm_enabled or complete:
        from .analyse import complete_json
        from .knowledge import profile_text

        given = _me(s).get("given") or "the user"
        known = profile_text(s, ("role", "work", "client", "preference"), limit=20, chars=1200)
        system = (START_SYSTEM if kind == "start" else WRAP_SYSTEM).format(english=settings.english, given=given)
        system += f"\n\nWhat you know about {given}:\n{known}" if known else ""
        try:
            with llm_usage.task("daybrief"):
                data = (complete or complete_json)(system, _start_material(f) if kind == "start" else _wrap_material(f))
            used_model = True
        except Exception as e:  # noqa: BLE001 - the plain summary still stands
            log.warning("day %s: the model didn't answer (%s); using the plain summary", kind, e)
            data = None
    else:
        data = None
    out = {"kind": kind, "date": f["date"], "generated_at": iso_z(now), "model": used_model,
           "facts": f, "summary": _keep(data, f, kind) if data is not None else (_plain_start(f) if kind == "start" else _plain_wrap(f))}
    set_state(s, KEY.format(kind=kind), out)
    return out


def looks_done(s: Session, days: int = 30) -> int:
    """How many items in Asked of me WorkStation thinks are done or no longer needed, waiting for me to confirm."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (s.query(Followup.proposal).join(Thread, Thread.key == Followup.thread_key)
            .filter(Followup.state == "proposed", Followup.gone_at.is_(None), Thread.automated.is_(False),
                    Thread.status.notin_(CLOSED), Thread.last_ts >= since))
    return sum(1 for (p,) in rows if (p or {}).get("verdict") in ("done", "not_needed"))


def latest(s: Session, kind: str, now: datetime | None = None) -> dict | None:
    """Today's, if it's been made today."""
    out = get_state(s, KEY.format(kind=kind))
    today = _day(now or datetime.now(timezone.utc))[0].isoformat()
    return out if out and out.get("date") == today else None
