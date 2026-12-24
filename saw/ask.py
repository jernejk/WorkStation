"""Ask: a multi-turn chat with WorkStation.

The model answers from the local database first and can look things up live in
Microsoft 365 through the Work IQ connectors. Every tool here is read-only.
"""

import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func, or_
from sqlalchemy.orm import Mapped, Session, mapped_column

from .attachments import question_content
from .calendar_kind import is_background
from . import org
from .config import settings
from .db import Base
from .followup import LABELS, LISTS, STATE_NAMES, hidden_items, marked_lists, open_lists
from .models import Client, Event, File, FileShare, Item, Project, Task, Thread, TopicItem
from .topic_exclusions import allowed

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 8
MAX_TOOL_OUTPUT = 6000
HISTORY_MESSAGES = 20
OPEN = ("waiting_on_me", "waiting_on_others")


class AskSession(Base):
    __tablename__ = "ask_session"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    # Who named it: "auto" (its first question, or the conversation it's about), "model" or "user". A name you give is kept.
    title_by: Mapped[str] = mapped_column(String(8), default="auto")
    thread_key: Mapped[str | None] = mapped_column(String(512))
    project_id: Mapped[int | None] = mapped_column(Integer, index=True)  # asked from a topic's Ask tab
    client_id: Mapped[int | None] = mapped_column(Integer, index=True)  # or a client's
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AskMessage(Base):
    __tablename__ = "ask_message"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("ask_session.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list] = mapped_column(JSON, default=list)
    attachments: Mapped[list] = mapped_column(JSON, default=list)  # [{id, name, kind}]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AskAttachment(Base):
    """A file attached to an Ask question (see saw/attachments.py): its text, or the image as a data URL."""

    __tablename__ = "ask_attachment"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("ask_session.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    size: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(8), default="text")  # text | image
    text: Mapped[str | None] = mapped_column(Text)
    image: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------- helpers


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _local(dt: datetime | None) -> str | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_tz()).strftime("%a %d %b %Y %H:%M")


def _cut(text: str | None, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def _compact(obj) -> str:
    out = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    return _cut(out, MAX_TOOL_OUTPUT)


class _Names(dict):
    clients: dict[int, str]


def _project_names(s: Session) -> _Names:
    names = _Names({p.id: p.name for p in s.query(Project).all()})
    names.clients = {c.id: c.name for c in s.query(Client).all()}
    return names


def _find_project(s: Session, name_or_id) -> Project | None:
    """A topic (the project table) by id or name."""
    if name_or_id is None:
        return None
    text = str(name_or_id).strip()
    if text.isdigit():
        p = s.get(Project, int(text))
        if p:
            return p
    return (s.query(Project).filter(Project.name.ilike(f"%{text}%"), Project.suggested.is_(False))
            .order_by(Project.name).first())


def _find_client(s: Session, name: str) -> Client | None:
    text = str(name or "").strip()
    return s.query(Client).filter(Client.name.ilike(f"%{text}%")).order_by(Client.name).first() if text else None


def _scope(s: Session, q, name: str):
    """Narrow a Thread query to a topic or a client by name. Returns (query, keep, label) or None."""
    p = _find_project(s, name)
    if p:
        q = allowed(q, Thread.key, p.id, "thread")
    if p and p.kind == "theme":
        return q, (lambda t: p.id in (t.theme_ids or [])), f"{p.name} (theme)"
    if p:
        return q.filter(Thread.project_id == p.id), None, f"{p.name} ({p.kind})"
    c = _find_client(s, name)
    if c:
        return q.filter(Thread.client_id == c.id), None, f"{c.name} (client)"
    return None


def _rows(q, keep, limit: int) -> list:
    if keep is None:
        return q.limit(limit).all()
    return [t for t in q.limit(limit * 20).all() if keep(t)][:limit]


def _thread_brief(t: Thread, names: dict[int, str]) -> dict:
    return {
        "key": t.key,
        "title": t.title,
        "source": t.source,
        "client": getattr(names, "clients", {}).get(t.client_id) if t.client_id else None,
        "topic": names.get(t.project_id) if t.project_id else None,
        "themes": [names[i] for i in (t.theme_ids or []) if i in names],
        "status": t.status,
        "last_ts": _local(t.last_ts),
        "last_sender": t.last_sender,
        "summary": _cut(t.summary, 400),
    }


# ---------------------------------------------------------------- tools (read-only)


def search_conversations(s: Session, query: str = "", days: int = 30, status: str | None = None, project: str | None = None):
    names = _project_names(s)
    q = s.query(Thread).filter(Thread.last_ts >= _now() - timedelta(days=max(1, min(int(days or 30), 365))))
    if status:
        q = q.filter(Thread.status == status)
    keep = None
    if project:
        scoped = _scope(s, q, project)
        if not scoped:
            return {"results": [], "note": f"No topic or client matching '{project}'"}
        q, keep, _ = scoped
    if query and query.strip():
        like = f"%{query.strip()}%"
        keys = s.query(Item.thread_key).filter(Item.body.ilike(like))
        q = q.filter(
            or_(Thread.title.ilike(like), Thread.summary.ilike(like), Thread.last_sender.ilike(like), Thread.key.in_(keys))
        )
    rows = _rows(q.order_by(Thread.importance.desc(), Thread.last_ts.desc()), keep, 15)
    return {"results": [_thread_brief(t, names) for t in rows], "count": len(rows)}


def get_conversation(s: Session, key: str):
    t = s.get(Thread, key)
    if not t:
        return {"error": f"No conversation with key '{key}'"}
    names = _project_names(s)
    items = s.query(Item).filter(Item.thread_key == key).order_by(Item.ts.desc()).limit(15).all()
    # What I've marked done, no longer needed or on hold leaves the open lists but is still said, so Ask can answer
    # questions about it without treating it as outstanding.
    lists = marked_lists(hidden_items(s, [key]), t)
    put_aside = [{"text": a.get("text"), "list": LABELS[lst], "marked": STATE_NAMES.get(a["state"], a["state"])}
                 for lst, (field, _) in LISTS.items() for a in lists[field] if isinstance(a, dict) and a.get("state")]
    still = {f: [a for a in v if not (isinstance(a, dict) and a.get("state"))] for f, v in lists.items()}
    return {
        **_thread_brief(t, names),
        "summary": t.summary,
        "participants": [p.get("name") or p.get("email") for p in (t.participants or [])][:20],
        "asks_of_me": still["asks"],
        "my_commitments": still["my_commitments"],
        "their_commitments": still["their_commitments"],
        "put_aside_by_me": put_aside,
        "decisions": t.decisions or [],
        "messages": [
            {
                "sender": "me" if i.from_me else (i.sender_name or i.sender_email),
                "ts": _local(i.ts),
                "body": _cut(i.body, 500),
            }
            for i in reversed(items)
        ],
    }


def list_open_items(s: Session, kind: str = "needs_me", project: str | None = None):
    status = "waiting_on_others" if kind == "waiting_on_others" else "waiting_on_me"
    names = _project_names(s)
    q = s.query(Thread).filter(
        Thread.automated.is_(False), Thread.status == status, Thread.last_ts >= _now() - timedelta(days=21)
    )
    keep = None
    if project:
        scoped = _scope(s, q, project)
        if not scoped:
            return {"results": [], "note": f"No topic or client matching '{project}'"}
        q, keep, _ = scoped
    rows = _rows(q.order_by(Thread.importance.desc(), Thread.last_ts.desc()), keep, 25)
    lists = open_lists(s, rows)
    out = []
    for t in rows:
        b = _thread_brief(t, names)
        b["importance"] = t.importance
        b["asks_of_me"] = lists[t.key]["asks"][:3] if status == "waiting_on_me" else []
        b["their_commitments"] = lists[t.key]["theirs"][:3] if status == "waiting_on_others" else []
        out.append(b)
    return {"kind": kind, "results": out, "count": len(out)}


def get_project(s: Session, name_or_id: str):
    """A topic or a client: recent conversations, open loops and upcoming meetings."""
    names = _project_names(s)
    now = _now()
    base = s.query(Thread).filter(Thread.automated.is_(False), Thread.last_ts >= now - timedelta(days=30))
    scoped = _scope(s, base, name_or_id)
    if not scoped:
        return {"error": f"No topic or client matching '{name_or_id}'", "topics": sorted(names.values()),
                "clients": sorted(names.clients.values())}
    q, keep, label = scoped
    threads = _rows(q.order_by(Thread.last_ts.desc()), keep, 60)
    p = _find_project(s, name_or_id)
    c = None if p else _find_client(s, name_or_id)
    asks, mine, theirs = [], [], []
    lists = open_lists(s, [t for t in threads if t.status in OPEN])
    for t in threads:
        if t.status not in OPEN:
            continue
        ref = {"thread": t.key, "title": t.title}
        asks += [{**a, **ref} for a in lists[t.key]["asks"]]
        mine += [{**a, **ref} for a in lists[t.key]["mine"]]
        theirs += [{**a, **ref} for a in lists[t.key]["theirs"]]
    eq = s.query(Event).filter(Event.start >= now, Event.cancelled.is_(False), Event.personal.is_(False))
    if c:
        eq = eq.filter(Event.client_id == c.id)
    elif p.kind != "theme":
        eq = eq.filter(Event.project_id == p.id)
    else:
        eq = eq.filter(Event.subject.ilike(f"%{p.name}%"))
    events = [e for e in eq.order_by(Event.start).limit(20).all() if not is_background(e)][:8]
    return {
        "topic_or_client": label,
        "description": p.description if p else None,
        "client": names.clients.get(p.client_id) if p and p.client_id else None,
        "topics_for_client": [x.name for x in s.query(Project).filter(Project.client_id == c.id)] if c else None,
        "active_threads_30d": len(threads),
        "waiting_on_me": sum(1 for t in threads if t.status == "waiting_on_me"),
        "waiting_on_others": sum(1 for t in threads if t.status == "waiting_on_others"),
        "recent_conversations": [_thread_brief(t, names) for t in threads[:10]],
        "open_asks_of_me": asks[:12],
        "my_commitments": mine[:12],
        "their_commitments": theirs[:12],
        "upcoming_meetings": [{"subject": e.subject, "start": _local(e.start), "organizer": e.organizer_name} for e in events],
    }


def _parse_day(v: str | None, default: date) -> date:
    try:
        return date.fromisoformat(str(v)[:10]) if v else default
    except ValueError:
        return default


def get_calendar(s: Session, start_date: str | None = None, end_date: str | None = None):
    tz = _tz()
    today = _now().astimezone(tz).date()
    d0 = _parse_day(start_date, today)
    d1 = _parse_day(end_date, d0)
    if d1 < d0:
        d0, d1 = d1, d0
    d1 = min(d1, d0 + timedelta(days=31))
    start = datetime.combine(d0, datetime.min.time(), tz)
    end = datetime.combine(d1 + timedelta(days=1), datetime.min.time(), tz)
    names = _project_names(s)
    events = s.query(Event).filter(Event.start < end, Event.end > start).order_by(Event.start).limit(80).all()
    out = []
    for e in events:
        if e.personal:
            out.append({"subject": "Private appointment", "start": _local(e.start), "end": _local(e.end)})
            continue
        out.append(
            {
                "subject": e.subject,
                "start": _local(e.start),
                "end": _local(e.end),
                "all_day": e.all_day,
                "background": is_background(e),
                "cancelled": e.cancelled,
                "organizer": e.organizer_name,
                "attendees": len(e.attendees or []),
                "online": bool(e.join_url),
                "location": e.location,
                "response": e.response,
                "project": names.get(e.project_id) if e.project_id else None,
                "recap_thread": f"event:{e.ical_uid or e.id}" if e.recap_status == "done" else None,
            }
        )
    return {"from": d0.isoformat(), "to": d1.isoformat(), "events": out}


def _live(server: str, tool: str, query: str):
    from .mcp import McpClient

    try:
        client = McpClient(settings.proxy_url, timeout=150)
    except Exception as e:
        return f"Live lookup unavailable: {e}"
    try:
        return client.call(server, tool, {"message": query})
    except Exception as e:
        return f"Live lookup failed: {str(e)[:400]}"
    finally:
        client.close()


def search_m365(s: Session, query: str):
    return _live("copilot", "copilot_chat", query)


def search_teams_live(s: Session, query: str):
    return _live("teams", "SearchTeamsMessages", query)


def search_mail_live(s: Session, query: str):
    return _live("mail", "SearchMessages", query)


def list_tasks(s: Session, project: str = "", include_completed: bool = False):
    """Planner tasks assigned to me and my To Do tasks (incl. flagged emails), optionally for a topic or client."""
    names = _project_names(s)
    q = s.query(Task)
    if not include_completed:
        q = q.filter(Task.status != "completed")
    note = None
    if project:
        p = _find_project(s, project)
        c = None if p else _find_client(s, project)
        if p:
            q = q.filter(Task.project_id == p.id)
        elif c:
            q = q.filter(Task.client_id == c.id)
        else:
            note = f"No topic or client matching '{project}'; showing all tasks"
    rows = q.order_by(Task.due_at.is_(None), Task.due_at).limit(60).all()
    out = [{
        "title": t.title, "where": "Planner: " + (t.container or "") if t.source == "planner" else (t.container or "To Do"),
        "status": t.status, "due": _local(t.due_at), "priority": t.priority,
        "client": names.clients.get(t.client_id), "topic": names.get(t.project_id), "notes": _cut(t.notes, 300),
        "link": t.web_url,
    } for t in rows]
    return {"tasks": out, "count": len(out), **({"note": note} if note else {})}


def find_files(s: Session, query: str = "", project: str = ""):
    """Files for a topic or client (my client folders, search results, shared in conversations), or by name."""
    q = s.query(File).filter(File.is_folder.is_(False))
    if query.strip():
        q = q.filter(File.name.ilike(f"%{query.strip()}%"))
    if project:
        p = _find_project(s, project)
        c = None if p else _find_client(s, project)
        if not p and not c:
            return {"files": [], "note": f"No topic or client matching '{project}'"}
        tq, keep, _ = _scope(s, s.query(Thread), project)
        keys = [t.key for t in tq if keep is None or keep(t)]
        shared = [f for (f,) in s.query(FileShare.file_id).filter(FileShare.thread_key.in_(keys or ["-"]))]
        own = File.project_id == p.id if p else File.client_id == c.id
        q = q.filter(or_(own, File.id.in_(shared or ["-"])))
        if p:
            q = allowed(q, File.id, p.id, "file")
    rows = q.order_by(File.modified_at.desc().nullslast()).limit(25).all()
    return {"files": [{"name": f.name, "where": f.folder_path or {"shared": "shared in a conversation",
                                                                 "search": "found by search"}.get(f.origin, f.origin),
                       "modified": _local(f.modified_at), "by": f.modified_by, "link": f.web_url} for f in rows]}


def read_document(s: Session, url: str):
    """The text of a Word document in SharePoint/OneDrive (by its link), via Work IQ Word. Read-only."""
    from .mcp import McpClient

    if not (url or "").startswith("https://"):
        return {"error": "Give the document's SharePoint or OneDrive link"}
    try:
        client = McpClient(settings.proxy_url, timeout=150)
    except Exception as e:
        return f"Document reading unavailable: {e}"
    try:
        r = client.call("word", "GetDocumentContent", {"url": url})
    except Exception as e:
        return f"Couldn't read it: {str(e)[:300]} (only Word documents can be read)"
    finally:
        client.close()
    text = (r.get("content") if isinstance(r, dict) else None) or ""
    return {"name": r.get("fileName") if isinstance(r, dict) else None, "chars": len(text), "text": text[:20000],
            **({"note": "truncated to the first 20,000 characters"} if len(text) > 20000 else {})}


def find_notes(s: Session, query: str = "", project: str = ""):
    """My OneNote pages (work notebooks), by words in the title or text, and/or for a topic or client."""
    from .models import Note

    q = s.query(Note)
    if project:
        p = _find_project(s, project)
        c = None if p else _find_client(s, project)
        if not p and not c:
            return {"notes": [], "note": f"No topic or client matching '{project}'"}
        q = q.filter(Note.project_id == p.id if p else Note.client_id == c.id)
    for w in (query or "").split()[:6]:
        q = q.filter(or_(Note.title.ilike(f"%{w}%"), Note.text.ilike(f"%{w}%")))
    rows = q.order_by(Note.modified_at.desc()).limit(12).all()
    return {"notes": [{"title": n.title, "where": f"{n.notebook} › {n.section or ''}", "modified": _local(n.modified_at),
                       "text": _cut(n.text, 1500), "link": n.web_url} for n in rows]}


def person_profile(s: Session, query: str):
    """Who someone is: directory title, department, organisation, office and manager (mine as I set it, if I did)."""
    from . import manager
    from .collect.people import profiles
    from .state import get_state

    ql = (query or "").lower().strip()
    if not ql:
        return {"error": "Give a name or email"}
    hits = [{"email": e, **{k: v for k, v in p.items() if k not in ("fetched", "team", "team_lead")}} for e, p in profiles(s).items()
            if ql in e or ql in (p.get("displayName") or "").lower()]
    me = ((get_state(s, "me") or {}).get("email") or "").lower()
    if (mine := manager.picked(s)) and (row := next((h for h in hits if h["email"] == me), None)):
        row.update(manager=mine["name"], manager_email=mine.get("email"), manager_title=mine.get("title"))
    return {"people": hits[:8]} if hits else {"people": [], "note": "Not in the directory cache; try search_m365"}


def browsing_activity(s: Session, days: int = 7, project: str = "", kind: str = ""):
    """What I've had open in my work browser: documents, sites, apps and searches, most-used first."""
    from .models import BrowseDay, BrowsePage

    days = max(1, min(int(days or 7), 90))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = s.query(BrowsePage).filter(BrowsePage.last_seen >= since)
    if kind in ("doc", "site", "app", "search", "web"):
        q = q.filter(BrowsePage.kind == kind)
    if project:
        p = _find_project(s, project)
        c = None if p else _find_client(s, project)
        if p:
            q = q.filter(BrowsePage.project_id == p.id)
        elif c:
            q = q.filter(BrowsePage.client_id == c.id)
    rows = q.order_by(BrowsePage.visits.desc()).limit(40).all()
    sites = (s.query(BrowseDay.domain, func.sum(BrowseDay.visits), func.sum(BrowseDay.seconds))
             .filter(BrowseDay.day >= since.date()).group_by(BrowseDay.domain)
             .order_by(func.sum(BrowseDay.visits).desc()).limit(15).all())
    return {
        "pages": [{"name": b.name or b.title, "kind": b.kind, "visits": b.visits, "last": _local(b.last_seen),
                   "link": b.url if b.kind != "search" else None} for b in rows],
        "top_sites": [{"site": d, "visits": int(v or 0), "minutes": int((sec or 0) / 60)} for d, v, sec in sites],
    }


def work_patterns(s: Session, weeks: int = 4):
    """My work patterns: meeting load by client, focus time, after-hours work, reply times, browser time."""
    from .patterns import summary_text

    return {"patterns": summary_text(s, max(1, min(int(weeks or 4), 26)))}


def remember(s: Session, text: str, category: str = "other", subject: str | None = None):
    """The one thing Ask can write: a fact about the user, into WorkStation's own memory."""
    from .knowledge import CATEGORIES, tell

    if not (text or "").strip():
        return {"error": "Nothing to remember"}
    f = tell(s, text, category if category in CATEGORIES else "other", (subject or "").strip() or None)
    s.commit()
    return {"remembered": f.text, "category": f.category, "id": f.id}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


TOOLS: dict[str, dict] = {
    "search_conversations": {
        "fn": search_conversations,
        "description": "Search the local database of email, Teams chat, Viva Engage and meeting-recap conversations by keyword "
        "(matches title, summary, last sender and message bodies). Returns key, title, project, status, last_ts, summary.",
        "parameters": _obj(
            {
                "query": {"type": "string", "description": "Keyword or phrase; empty string to list recent"},
                "days": {"type": "integer", "description": "How many days back (default 30)"},
                "status": {"type": "string", "enum": ["waiting_on_me", "waiting_on_others", "fyi", "done", "unknown"]},
                "project": {"type": "string", "description": "Topic or client name to filter by"},
            },
            ["query"],
        ),
        "status": lambda a: f"Searching conversations for “{a.get('query') or 'recent activity'}”…",
    },
    "get_conversation": {
        "fn": get_conversation,
        "description": "Get one conversation by key: analysis (summary, open asks and commitments, items I've marked done, no longer needed or on hold, decisions) and the last 15 messages.",
        "parameters": _obj({"key": {"type": "string"}}, ["key"]),
        "status": lambda a: "Reading a conversation…",
    },
    "list_open_items": {
        "fn": list_open_items,
        "description": "List open conversations: needs_me (waiting on the user) or waiting_on_others. Optional project filter.",
        "parameters": _obj(
            {
                "kind": {"type": "string", "enum": ["needs_me", "waiting_on_others"]},
                "project": {"type": "string"},
            },
            ["kind"],
        ),
        "status": lambda a: "Checking who you're waiting on…"
        if a.get("kind") == "waiting_on_others"
        else "Checking what needs you…",
    },
    "get_project": {
        "fn": get_project,
        "description": "Get a topic (engagement, opportunity, theme, event or internal work) or a client by name: "
        "recent conversations, open asks/commitments and upcoming meetings.",
        "parameters": _obj({"name_or_id": {"type": "string"}}, ["name_or_id"]),
        "status": lambda a: f"Looking at {a.get('name_or_id')}…",
    },
    "get_calendar": {
        "fn": get_calendar,
        "description": "Get calendar events between two dates (YYYY-MM-DD, inclusive, local time). Max 31 days. "
        "An event with background=true is a booking longer than 10 hours (often running for days or weeks): "
        "context, like an all-day event, not a meeting or busy time.",
        "parameters": _obj({"start_date": {"type": "string"}, "end_date": {"type": "string"}}, ["start_date", "end_date"]),
        "status": lambda a: f"Checking your calendar ({a.get('start_date')} to {a.get('end_date')})…",
    },
    "list_tasks": {
        "fn": list_tasks,
        "description": "List the user's Planner tasks (assigned to them) and Microsoft To Do tasks, including flagged "
        "emails: title, plan/list, due date, priority, client and topic. Optionally for one topic or client.",
        "parameters": _obj(
            {
                "project": {"type": "string", "description": "Topic or client name, or empty for all"},
                "include_completed": {"type": "boolean"},
            },
            ["project", "include_completed"],
        ),
        "status": lambda a: f"Checking your tasks{' for ' + a['project'] if a.get('project') else ''}…",
    },
    "find_files": {
        "fn": find_files,
        "description": "Find documents for a topic or client: files in the user's OneDrive client folders, files found "
        "by searching SharePoint/OneDrive, and files shared in their conversations (attachments, links). "
        "Optionally filter by name.",
        "parameters": _obj(
            {
                "query": {"type": "string", "description": "Part of a file name, or empty"},
                "project": {"type": "string", "description": "Topic or client name, or empty"},
            },
            ["query", "project"],
        ),
        "status": lambda a: f"Looking for files{' for ' + a['project'] if a.get('project') else ''}…",
    },
    "read_document": {
        "fn": read_document,
        "description": "Read the text of a Word document in SharePoint or OneDrive, given its link (from find_files or "
        "a conversation). Use it to answer questions about what a document says. Word documents only.",
        "parameters": _obj({"url": {"type": "string", "description": "The document's https link"}}, ["url"]),
        "status": lambda a: "Reading the document…",
    },
    "find_notes": {
        "fn": find_notes,
        "description": "Search the user's OneNote pages (work notebooks) by words, and/or for a topic or client. Returns "
        "title, notebook › section, modified date, the text and a link.",
        "parameters": _obj(
            {
                "query": {"type": "string", "description": "Words to find, or empty"},
                "project": {"type": "string", "description": "Topic or client name, or empty"},
            },
            ["query", "project"],
        ),
        "status": lambda a: "Looking through your OneNote…",
    },
    "person_profile": {
        "fn": person_profile,
        "description": "Who someone is in the organisation: job title, department, company, office and manager, "
        "by name or email (people the user deals with).",
        "parameters": _obj({"query": {"type": "string"}}, ["query"]),
        "status": lambda a: f"Looking up {a.get('query')}…",
    },
    "browsing_activity": {
        "fn": browsing_activity,
        "description": "What the user has had open in their work browser over the last N days: documents, SharePoint "
        "sites, apps and web searches, with visit counts, plus the sites they spend most time in. Optionally for a "
        "topic or client, or one kind (doc, site, app, search, web).",
        "parameters": _obj(
            {
                "days": {"type": "integer", "description": "How many days back (1-90, default 7)"},
                "project": {"type": "string", "description": "Topic or client name, or empty"},
                "kind": {"type": "string", "description": "doc, site, app, search, web, or empty for all"},
            },
            ["days", "project", "kind"],
        ),
        "status": lambda a: "Checking what you've had open…",
    },
    "work_patterns": {
        "fn": work_patterns,
        "description": "The user's work patterns over the last N weeks: meeting hours (by client), focus time, messages "
        "and after-hours work, typical day start and end, how quickly they reply (by channel), and browser time by "
        "kind of site. Use for questions about workload, time, focus, balance or how they spend their week.",
        "parameters": _obj({"weeks": {"type": "integer", "description": "How many weeks (1-26, default 4)"}}, ["weeks"]),
        "status": lambda a: "Looking at your work patterns…",
    },
    "remember": {
        "fn": remember,
        "description": "Save a fact about the user to WorkStation's memory (shown on their Profile page and used in "
        "future answers). Only when the user asks you to remember something, or states a durable fact about their "
        "work, role, clients, people, preferences or how they work. Work-related only; one short sentence.",
        "parameters": _obj(
            {
                "text": {"type": "string", "description": "The fact, one short sentence, third person"},
                "category": {"type": "string", "enum": ["role", "work", "client", "person", "pattern", "preference",
                                                         "expertise", "style", "other"]},
                "subject": {"type": "string", "description": "Person, client or topic it's about, or empty"},
            },
            ["text", "category", "subject"],
        ),
        "status": lambda a: "Remembering that…",
    },
    "search_m365": {
        "fn": search_m365,
        "description": "LIVE: ask Microsoft 365 Copilot (mail, chats, meetings, files) a natural-language question. "
        "Slower; use when the local database doesn't have it or for documents/files.",
        "parameters": _obj({"query": {"type": "string"}}, ["query"]),
        "status": lambda a: f"Asking Microsoft 365 about “{_cut(a.get('query'), 60)}”…",
    },
    "search_teams_live": {
        "fn": search_teams_live,
        "description": "LIVE: search Teams messages in Microsoft 365 with a natural-language query.",
        "parameters": _obj({"query": {"type": "string"}}, ["query"]),
        "status": lambda a: f"Searching Teams live for “{_cut(a.get('query'), 60)}”…",
    },
    "search_mail_live": {
        "fn": search_mail_live,
        "description": "LIVE: search the mailbox in Microsoft 365 with a natural-language query.",
        "parameters": _obj({"query": {"type": "string"}}, ["query"]),
        "status": lambda a: f"Searching your mailbox live for “{_cut(a.get('query'), 60)}”…",
    },
}


def tool_specs() -> list[dict]:
    return [
        {"type": "function", "name": n, "description": t["description"], "parameters": t["parameters"]}
        for n, t in TOOLS.items()
    ]


def run_tool(s: Session, name: str, args: dict) -> str:
    t = TOOLS.get(name)
    if not t:
        return json.dumps({"error": f"Unknown tool {name}"})
    try:
        return _compact(t["fn"](s, **args))
    except TypeError as e:
        return json.dumps({"error": f"Bad arguments: {e}"})
    except Exception as e:
        log.exception("ask tool %s failed", name)
        s.rollback()
        return json.dumps({"error": f"{name} failed: {str(e)[:300]}"})


def status_text(name: str, args: dict) -> str:
    t = TOOLS.get(name)
    try:
        return t["status"](args) if t else f"Running {name}…"
    except Exception:
        return f"Running {name}…"


# ---------------------------------------------------------------- prompt + model loop

SYSTEM = """You are WorkStation, a calm, practical chief-of-staff for {name}{role}.
{given} is autistic and has ADHD: be direct, structured and concise. Lead with the answer.
Use short paragraphs and bullet lists. Be concrete: names, dates, deliverables. No filler or pleasantries.
Use {english}.

Today is {today} ({tz}). Times from tools are already local.

How to work:
- Work is organised into clients (who it's for) and topics (what it's about): engagements, opportunities,
  themes that cut across clients, events and internal work. get_project accepts a topic or a client.
- Always use tools before answering questions about work, people, clients, topics, meetings or messages.
  Start with the local database (search_conversations, list_open_items, get_project, get_calendar,
  get_conversation). Use the LIVE Microsoft 365 tools when the local data is missing, stale or the
  question is about documents/files.
- You are read-only in Microsoft 365: you cannot send, reply, delete or change anything; say so if asked.
  The one thing you can write is WorkStation's own memory of {given}: use remember when asked to remember
  something, or when {given} states a durable fact about their work. Confirm briefly what you saved.
- When you mention a conversation from the local database, cite it as a markdown link
  [title](thread:KEY) using its exact key so {given} can open it.
- If you can't find something, say plainly that it wasn't found and where you looked.
- Only state what the data supports."""


def topic_context(s: Session, project_id: int | None, client_id: int | None = None) -> str:
    """For a conversation started on a topic's or a client's Ask tab: what it's about, and my notes and links on it."""
    p = s.get(Project, project_id) if project_id else None
    c = None if p else (s.get(Client, client_id) if client_id else None)
    if p:
        lines = [f"This conversation is about the topic \"{p.name}\" ({p.kind}) (id {p.id}). Unless asked otherwise, answer about "
                 f"this topic: start with get_project(\"{p.id}\") and scope searches to it."]
        items = s.query(TopicItem).filter(TopicItem.project_id == p.id)
    elif c:
        topics = [x.name for x in s.query(Project).filter(Project.client_id == c.id, Project.active.is_(True))]
        lines = [f"This conversation is about the client \"{c.name}\" and all its topics ({', '.join(topics) or 'none yet'}). "
                 f"Unless asked otherwise, answer about this client: start with get_project(\"{c.name}\") and scope searches to it."]
        items = s.query(TopicItem).filter(TopicItem.client_id == c.id)
    else:
        return ""
    items = items.order_by(TopicItem.created_at.desc()).limit(30).all()
    if items:
        lines.append(f"My own notes and links on this {'topic' if p else 'client'} (written or saved by me; trust them):")
        for it in items:
            head = f"- [{it.kind}] {it.title or ''}".rstrip() + (f" <{it.url}>" if it.url else "")
            lines.append(head + (f": {_cut(it.text, 800)}" if it.text else ""))
    return "\n".join(lines)


def system_prompt(me: dict | None, profile: str = "") -> str:
    me = me or {}
    tz = _tz()
    given = me.get("given") or (me.get("name") or "the user").split(" ")[0]
    note = org.prompt_note(given)
    known = (
        f"\n\nWhat you know about {given} (confirmed by them; use it to tailor answers, don't recite it):\n{profile}"
        if profile else ""
    )
    return SYSTEM.format(english=settings.english, 
        name=me.get("name") or "the user",
        role=org.role(me.get("title")),
        given=given,
        today=_now().astimezone(tz).strftime("%A %d %B %Y, %H:%M"),
        tz=settings.timezone,
    ) + (f"\n\n{note}" if note else "") + known


def _text(resp: dict) -> str:
    return resp.get("output_text") or "".join(
        c.get("text", "")
        for o in resp.get("output", [])
        if o.get("type") == "message"
        for c in o.get("content", [])
        if c.get("type") in ("output_text", "text")
    )


def call_model(input_items: list[dict]) -> dict:
    """One Responses API round. Monkeypatched in tests."""
    from . import llm_call, llm_usage

    body = {
        "model": settings.llm_model,
        "input": input_items,
        "tools": tool_specs(),
        "max_output_tokens": 6000,
    }
    if settings.llm_reasoning_effort:
        body["reasoning"] = {"effort": settings.llm_reasoning_effort}
    try:
        resp = llm_call.post(body)
    except Exception:
        llm_usage.record("ask", None, failed=True)
        raise
    llm_usage.record("ask", resp.get("usage"))
    return resp


def run_agent(
    s: Session,
    system: str,
    history: list[dict],
    question: str | list,
    on_status: Callable[[str], None] = lambda _m: None,
    on_wait: Callable[[str | None], None] | None = None,
) -> tuple[str, list[dict]]:
    """Answer ``question`` (text, or input_text/input_image parts) with tools. Returns (answer, steps).
    ``on_wait``: what to show while a busy model means waiting before trying again, then None."""
    from . import llm_usage

    if not settings.llm_enabled and call_model is _real_call_model:
        raise RuntimeError("No language model is configured (Settings → AI model), so chat isn't available.")
    items: list[dict] = [{"role": "system", "content": system}, *history, {"role": "user", "content": question}]
    steps: list[dict] = []
    on_status("Thinking…")

    def lookup(name: str, args: dict) -> str:
        label = status_text(name, args)
        on_status(label)
        started = time.monotonic()
        out = run_tool(s, name, args)
        steps.append({"tool": name, "args": args, "label": label.rstrip("…"),
                      "ms": int((time.monotonic() - started) * 1000)})
        if settings._subscription != sub:  # switched or disconnected while it looked: send this provider nothing more
            raise RuntimeError(PROVIDER_CHANGED)
        return out

    # Providers with their own tool loop use the same lookup callback and session.
    sub = settings._subscription
    if sub and sub.provider in ("copilot", "claude_code", "claude_api") and call_model is _real_call_model:
        from . import llm_call

        with llm_usage.task("ask", on_wait=on_wait):
            try:
                body = {"input": items, "tools": tool_specs(), "max_output_tokens": 6000}
                if settings.llm_reasoning_effort:
                    body["reasoning"] = {"effort": settings.llm_reasoning_effort}
                resp = llm_call.subscribed(sub, body, lookup=lookup)
            except Exception:
                llm_usage.record("ask", None, failed=True)
                raise
            llm_usage.record("ask", resp.get("usage"))
            return _text(resp).strip(), steps

    for _round in range(MAX_TOOL_ROUNDS + 1):
        if settings._subscription != sub:
            raise RuntimeError(PROVIDER_CHANGED)
        with llm_usage.task("ask", on_wait=on_wait):
            resp = call_model(items)
        output = resp.get("output", []) or []
        calls = [o for o in output if o.get("type") == "function_call"]
        if not calls or _round == MAX_TOOL_ROUNDS:
            text = _text(resp).strip()
            if not text and calls:
                text = "I ran out of lookups before I could finish. Try a narrower question."
            return text or "I couldn't produce an answer.", steps
        items += [o for o in output if o.get("type") in ("function_call", "reasoning")]
        for c in calls:
            name = c.get("name", "")
            try:
                args = json.loads(c.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            out = lookup(name, args)
            items.append({"type": "function_call_output", "call_id": c.get("call_id"), "output": out})
        on_status("Thinking…")
    return "I couldn't produce an answer.", steps


_real_call_model = call_model
PROVIDER_CHANGED = "The AI provider changed. Please ask again."


# ---------------------------------------------------------------- session helpers

# A conversation is named by the model after its first answer, and again after its third, when there's more to go
# on than the opening question. A name you give is never replaced.
NAME_AFTER = (1, 3)

NAME_SYSTEM = """Name this conversation for a list of past conversations, so it's easy to find again.
Rules:
- 3 to 7 words, sentence case, no quotes and no full stop.
- Be specific: name the client, topic, person, document or decision it's about, not the kind of request.
- Describe what the conversation is about overall, not just the first question.
- Write in the same language as the conversation.
Respond with JSON only: {"title": "..."}"""


def _name_model(system: str, user: str) -> dict:
    from . import llm_usage
    from .analyse import complete_json

    # The answer's already on screen and the next question waits for this, so don't keep trying for long.
    with llm_usage.task("ask_title", patience=10):
        return complete_json(system, user)


def _clean_title(raw) -> str:
    t = " ".join(str(raw or "").split()).strip(" \"'“”‘’`.")
    return t if len(t) <= 80 else t[:79].rstrip() + "…"


def name_session(s: Session, a: AskSession) -> bool:
    """Give the conversation a better name when it's due one. True if it was renamed."""
    if (a.title_by or "auto") == "user" or not settings.llm_enabled:
        return False
    rows = s.query(AskMessage).filter(AskMessage.session_id == a.id).order_by(AskMessage.id).all()
    if sum(1 for m in rows if m.role == "assistant") not in NAME_AFTER:
        return False
    lines = [f"{'Me' if m.role == 'user' else 'WorkStation'}: {' '.join((m.content or '').split())[:600]}" for m in rows[:8]]
    try:
        title = _clean_title(_name_model(NAME_SYSTEM, "\n\n".join(lines)).get("title"))
    except Exception as e:  # noqa: BLE001 - the name it has is fine
        log.warning("Couldn't name Ask conversation %s: %s", a.id, e)
        return False
    s.refresh(a)  # you may have renamed it while the answer was being written
    if not title or a.title_by == "user" or title == a.title:
        return False
    a.title, a.title_by = title[:200], "model"
    s.commit()
    return True


def session_out(a: AskSession) -> dict:
    return {
        "id": a.id,
        "title": a.title,
        "title_by": a.title_by or "auto",
        "thread_key": a.thread_key,
        "project_id": a.project_id,
        "client_id": a.client_id,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
    }


def message_out(m: AskMessage) -> dict:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "steps": m.steps or [],
        "attachments": m.attachments or [],
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def history_for(s: Session, session_id: int) -> list[dict]:
    rows = (
        s.query(AskMessage)
        .filter(AskMessage.session_id == session_id)
        .order_by(AskMessage.id.desc())
        .limit(HISTORY_MESSAGES)
        .all()
    )
    out = []
    for m in reversed(rows):
        if not m.content:
            continue
        files = [f for f in (s.get(AskAttachment, a["id"]) for a in (m.attachments or []) if a.get("id")) if f]
        content = question_content(m.content, [f for f in files if f.kind == "text"]) if files else m.content
        if any(f.kind == "image" for f in files):
            content += "\n(Also attached then: " + ", ".join(f.name for f in files if f.kind == "image") + ")"
        out.append({"role": m.role, "content": content})
    return out


def thread_context(s: Session, key: str | None) -> str | None:
    if not key:
        return None
    t = s.get(Thread, key)
    if not t:
        return None
    return (
        f"The user opened this chat from a specific conversation. Unless they say otherwise, questions are about it.\n"
        f"Conversation: [{t.title or '(no title)'}](thread:{t.key})\nStatus: {t.status}\n"
        f"Last activity: {_local(t.last_ts)} by {t.last_sender or 'unknown'}\nSummary: {t.summary or '(none)'}\n"
        f"Use get_conversation with key {json.dumps(t.key)} for the messages."
    )
