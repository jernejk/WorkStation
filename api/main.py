"""WorkStation API + portal. Binds to localhost only (desktop/launcher.py)."""

import logging
import re
import time as time_mod
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, or_
from sqlalchemy.orm import Session

from saw import APP_VERSION
from saw.assign import rebuild_threads
from saw.calendar_kind import is_background
from saw import appconfig, backup, connection_health, copilot_usage, cowork_usage, intros, llmconfig, manager, org, rematch, setup_model, telemetry, updates, whats_new
from saw.config import settings
from saw.db import SessionLocal, init_db
from saw.collect.engage import INTERESTS_KEY as ENGAGE_INTERESTS
from saw.collect.engage import bystander
from saw.collect.engage import interests as engage_interests
from saw.actions import ActionError, ActionLog
from saw import followup_check
from saw.followup_check import done_all as followup_done_all
from saw.followup_check import review as review_followup
from saw.followup import HIDDEN as FOLLOWUP_HIDDEN
from saw.followup import SHOWN as FOLLOWUP_SHOWN
from saw.followup import STATES as FOLLOWUP_STATES
from saw.followup import TIDIED as FOLLOWUP_TIDIED
from saw.followup import Followup, decide, hidden_items, is_hidden, marked_lists, sync_all as sync_followups
from saw.mcp import McpClient, m365_client
from saw.models import KINDS, Client, Event, File, FileShare, Item, PersonPhoto, Project, Run, Task, Thread, TopicItem
from saw.pipeline import seed_projects_if_empty
from saw.purge import other_participants, purge_excluded
from saw.rules import PERSONAL_KEY, load_exclusions_for, personal_addresses
from saw.rules import _keyword_hits
from saw.knowledge import record_feedback
from saw import topics as topic_suggestions
from saw.topics import remember_rejected
from saw.search import search as search_all
from saw.state import get_state, set_state
from saw.text import fix_teams_link, tidy_links

from .actions import router as actions_router
from .ask import router as ask_router
from .backup import router as backup_router
from .crimes import router as crimes_router
from .files import router as files_router
from .history import router as history_router
from .knowledge import router as knowledge_router
from .model import router as model_router
from .schedule import router as schedule_router
from .setup import router as setup_router
from .topic_exclusions import router as topic_exclusions_router
from saw.topic_exclusions import allowed, clear as clear_exclusion, clear_owned_client_lock

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)
app = FastAPI(title="WorkStation", version=APP_VERSION)
app.include_router(actions_router)
app.include_router(ask_router)
app.include_router(backup_router)
app.include_router(crimes_router)
app.include_router(files_router)
app.include_router(history_router)
app.include_router(knowledge_router)
app.include_router(model_router)
app.include_router(schedule_router)
app.include_router(setup_router)
app.include_router(topic_exclusions_router)
TZ = ZoneInfo(settings.timezone)
OPEN = ("waiting_on_me", "waiting_on_others")
# acknowledged: seen and noted, nothing to do (not the same as done). Like done and dismissed, it holds
# until someone else writes in the conversation.
CLOSED = ("done", "acknowledged", "dismissed")
STATUSES = {"waiting_on_me", "waiting_on_others", "fyi", "done", "acknowledged", "dismissed", "unknown"}


@app.on_event("startup")
def _startup() -> None:
    init_db()
    seed_projects_if_empty()
    with SessionLocal() as s:
        llmconfig.load(s)  # model settings changed in Settings, over .env's
        appconfig.load(s)  # proxy URL, GitHub token and Edge profiles, likewise
        org.load(s)  # my organisation's name, internal domains and partners
        manager.migrate(s)  # once: team-lead facts out, "People lead" facts become "Manager"
        whats_new.on_start(s)  # a fresh install has nothing to catch up on
        s.commit()
    # Clear out anything the exclusion rules say shouldn't be here (e.g. after a rule change).
    with SessionLocal() as s:
        try:
            if purge_excluded(s, load_exclusions_for(s)):
                s.commit()
        except Exception:
            s.rollback()
            log.exception("start-up purge failed")
    # One row per item in Asked of me / I said I'd / Waiting on others; catches up conversations analysed before.
    with SessionLocal() as s:
        try:
            sync_followups(s)
            s.commit()
        except Exception:
            s.rollback()
            log.exception("start-up follow-up sync failed")


def db():
    s = SessionLocal()
    try:
        org.refresh(s)  # the worker may have learnt my organisation's name from the directory
        yield s
    finally:
        s.close()


@app.get("/api/settings/org")
def org_get(probe: bool = False, s: Session = Depends(db)):
    """My organisation. ``probe`` (setup, before the first collection): ask Microsoft 365 who I am first."""
    if probe and settings.m365_connected:
        _probe_me(s)
    return org.view(s)


def _probe_me(s: Session) -> None:
    from saw.collect.base import load_identity
    from saw.collect.people import KEY as PROFILES, lookup

    client = m365_client(timeout=30)
    try:
        me = load_identity(s, client)
        known = dict(get_state(s, PROFILES) or {})
        if not settings.direct_outlook and me.email and not (known.get(me.email) or {}).get("companyName"):
            known[me.email] = {**(known.get(me.email) or {}), **lookup(client, me.email), "fetched": _iso(_now())}
            set_state(s, PROFILES, known)
        s.commit()
    except Exception as e:  # noqa: BLE001 - the domain guess still works
        s.rollback()
        log.info("couldn't ask who I am: %s", str(e)[:200])
    finally:
        client.close()


class OrgIn(BaseModel):
    name: str | None = None
    internal_domains: list[str] | None = None
    partners: list[dict] | None = None


@app.put("/api/settings/org")
def org_put(body: OrgIn, s: Session = Depends(db)):
    try:
        out = org.save(s, **body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.commit()
    return out


@app.post("/api/settings/org/checked")
def org_checked(s: Session = Depends(db)):
    out = org.mark_checked(s)
    s.commit()
    return out


@app.get("/api/settings/manager")
def manager_get(s: Session = Depends(db)):
    return manager.view(s)


class ManagerIn(BaseModel):
    name: str
    email: str | None = None
    title: str | None = None


@app.put("/api/settings/manager")
def manager_put(body: ManagerIn, s: Session = Depends(db)):
    person = body.model_dump()
    if person.get("email") and not person.get("title") and settings.proxy_url and not settings.direct_outlook:
        person = {**_directory_person(person["email"]), **{k: v for k, v in person.items() if v}}
    try:
        out = manager.pick(s, person)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.commit()
    return out


@app.delete("/api/settings/manager")
def manager_clear(s: Session = Depends(db)):
    out = manager.clear(s)
    s.commit()
    return out


def _directory_person(email: str) -> dict:
    """Name and title from the directory, for someone picked by email; {} if they aren't there."""
    from saw.collect.people import lookup

    client = m365_client(timeout=30)
    try:
        p = lookup(client, email)
    except Exception:  # noqa: BLE001 - the name given is enough
        return {}
    finally:
        client.close()
    return {k: v for k, v in (("name", p.get("displayName")), ("title", p.get("jobTitle"))) if v}


@app.get("/api/people/find")
def people_find(q: str = "", limit: int = 8, s: Session = Depends(db)):
    """People I deal with whose name or email matches, for a picker: the directory's details where it has them."""
    from saw.collect.people import profiles

    ql = " ".join(q.lower().split())
    if len(ql) < 2:
        return []
    me = ((get_state(s, "me") or {}).get("email") or "").lower()
    found: dict[str, dict] = {}
    for e, p in profiles(s).items():
        if isinstance(p, dict) and not p.get("external") and (ql in e or ql in (p.get("displayName") or "").lower()):
            found[e] = {"email": e, "name": p.get("displayName") or e, "title": p.get("jobTitle")}
    pattern = f"%{ql}%"
    rows = (s.query(Item.sender_email, Item.sender_name).filter(Item.sender_email.isnot(None))
            .filter(or_(Item.sender_email.ilike(pattern), Item.sender_name.ilike(pattern))).distinct().limit(50).all())
    for e, name in rows:
        e = (e or "").lower()
        if e and e not in found and "@" in e:
            found[e] = {"email": e, "name": name or e, "title": None}
    out = [p for e, p in found.items() if e != me]
    out.sort(key=lambda p: (not p["name"].lower().startswith(ql), p["name"].lower()))
    return out[: max(1, min(limit, 20))]


def _iso(dt: datetime | None) -> str | None:
    # SQLite returns our UTC columns without an offset. astimezone alone would assume the host zone.
    return _aware_dt(dt).astimezone(timezone.utc).isoformat() if dt else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Names(dict):
    """Topic id -> name, plus client names, topic kinds and who's who for the serialisers."""

    clients: dict[int, str]
    kinds: dict[int, str]
    orgs: dict[str, str]  # email domain -> partner or client name (partners first)
    org: dict  # my organisation (saw/org.py)
    me: str


def _project_names(s: Session) -> Names:
    names = Names()
    names.kinds = {}
    for pid, name, kind in s.query(Project.id, Project.name, Project.kind):
        names[pid] = name
        names.kinds[pid] = kind
    names.clients = {}
    names.org = org.effective(s, suggest=False)
    names.orgs = {d: p["name"] for p in names.org["partners"] for d in p["domains"]}
    for cid, name, domains in s.query(Client.id, Client.name, Client.domains):
        names.clients[cid] = name
        for d in domains or []:
            names.orgs.setdefault(d.lower(), name)
    names.me = ((get_state(s, "me") or {}).get("email") or "").lower()
    return names


def _org(domain: str, orgs: dict[str, str]) -> str:
    """A partner's or client's name for the domain or one it's under ('au.contoso.com'), else a guess from the domain
    ('fabrikam.com.au' -> 'Fabrikam'), else the domain as it is."""
    parts = domain.split(".")
    for i in range(len(parts) - 1):
        if ".".join(parts[i:]) in orgs:
            return orgs[".".join(parts[i:])]
    return org.guess_name(domain) or domain


def _attendee_orgs(e: Event, names) -> tuple[list[dict], int]:
    """Who's coming, by organisation (excluding me): clients and others outside first, then partners, then my own
    organisation; by size within each."""
    me = getattr(names, "me", "")
    mine = getattr(names, "org", None) or {"name": "", "my_domain": None, "internal_domains": [], "partners": []}
    partners = {p["name"] for p in mine["partners"]}
    counts: Counter = Counter()
    for a in e.attendees or []:
        email = (a.get("email") or "").lower()
        if "@" not in email or email == me:
            continue
        domain = email.split("@")[-1]
        if org.matches(domain, [mine["my_domain"]] if mine["my_domain"] else []):
            counts[(mine["name"] or org.guess_name(domain) or domain, "internal")] += 1
        elif org.matches(domain, mine["internal_domains"]):
            counts[(org.guess_name(domain) or domain, "internal")] += 1  # a sister company keeps its own name
        else:
            name = _org(domain, getattr(names, "orgs", {}))
            counts[(name, "partner" if name in partners else "external")] += 1
    order = {"external": 0, "partner": 1, "internal": 2}
    rows = [{"name": n, "count": c, "internal": k == "internal", "partner": k == "partner"} for (n, k), c in counts.items()]
    rows.sort(key=lambda r: (order["internal" if r["internal"] else "partner" if r["partner"] else "external"], -r["count"], r["name"]))
    return rows, sum(counts.values())


def _scheduled_out(r) -> dict | None:
    """The pill on a card: its next reminder or block (saw/schedule.py)."""
    if r is None:
        return None
    start, end = _aware_dt(r.start_at), _aware_dt(r.end_at)
    return {"id": r.id, "kind": r.kind, "start": _iso(start), "end": _iso(end),
            "due": r.kind == "remind" and start <= datetime.now(timezone.utc)}


def thread_out(t: Thread, names: dict[int, str], aside: dict | None = None, scheduled=None) -> dict:
    """A conversation for the page. Pass `aside` (hidden_items) to mark items I've put aside with their state;
    the views of the conversation still show them, the lists and headlines don't. `scheduled`: its next reminder or
    block, if it has one."""
    lists = marked_lists(aside, t) if aside else {
        "asks": t.asks or [], "my_commitments": t.my_commitments or [], "their_commitments": t.their_commitments or []}
    return {
        "key": t.key,
        "source": t.source,
        "title": t.title,
        "last_ts": _iso(t.last_ts),
        "first_ts": _iso(t.first_ts),
        "item_count": t.item_count,
        "last_from_me": t.last_from_me,
        "last_sender": t.last_sender,
        "participants": t.participants or [],
        "web_url": fix_teams_link(t.web_url),
        "automated": t.automated,
        "project_id": t.project_id,
        "project": names.get(t.project_id) if t.project_id else None,
        "project_locked": t.project_locked,
        "project_kind": getattr(names, "kinds", {}).get(t.project_id) if t.project_id else None,
        "client_id": t.client_id,
        "client": getattr(names, "clients", {}).get(t.client_id) if t.client_id else None,
        "client_locked": t.client_locked,
        "themes": [{"id": i, "name": names[i]} for i in (t.theme_ids or []) if i in names],
        "status": t.status,
        "status_locked": t.status_locked,
        "summary": t.summary,
        "asks": lists["asks"],
        "my_commitments": lists["my_commitments"],
        "their_commitments": lists["their_commitments"],
        "decisions": t.decisions or [],
        "importance": t.importance,
        "analysis_source": t.analysis_source,
        "place": (t.meta or {}).get("place"),
        "why": (t.meta or {}).get("why") or [],
        "scheduled": _scheduled_out(scheduled),
    }


def threads_out(s: Session, threads: list[Thread], names: dict[int, str]) -> list[dict]:
    from saw.schedule import pending_for

    keys = [t.key for t in threads]
    aside = hidden_items(s, keys)
    scheduled = pending_for(s, keys, datetime.now(timezone.utc))
    return [thread_out(t, names, aside, scheduled.get(t.key)) for t in threads]


def event_out(e: Event, names: dict[int, str]) -> dict:
    orgs, others = _attendee_orgs(e, names)
    me = getattr(names, "me", "")
    return {
        "organised_by_me": bool(me) and (e.organizer_email or "").lower() == me,
        # Just me: a reminder, travel or focus time. No RSVP or invite count to show.
        "solo": others == 0,
        "attendee_orgs": orgs,
        "others_count": others,
        "id": e.id,
        "subject": e.subject,
        "start": _iso(e.start),
        "end": _iso(e.end),
        "all_day": e.all_day,
        # Longer than 10 hours: shown like an all-day event, never as a meeting.
        "background": is_background(e),
        "cancelled": e.cancelled,
        "online": bool(e.join_url),
        "join_url": e.join_url,
        "organizer": e.organizer_name,
        "attendees": e.attendees or [],
        "attendee_count": len(e.attendees or []),
        "location": e.location,
        "show_as": e.show_as,
        "response": e.response,
        "web_link": e.web_link,
        "personal": e.personal,
        "project_id": e.project_id,
        "project": names.get(e.project_id) if e.project_id else None,
        "client_id": e.client_id,
        "client": getattr(names, "clients", {}).get(e.client_id) if e.client_id else None,
        "recap_status": e.recap_status,
        "recap_thread": f"event:{e.ical_uid or e.id}" if e.recap_status == "done" else None,
    }


def file_out(f: File, shares: list[dict] | None = None) -> dict:
    return {
        "id": f.id,
        "source": f.source,
        "name": f.name,
        "web_url": f.web_url,
        "modified_at": _iso(f.modified_at),
        "modified_by": f.modified_by,
        "is_folder": f.is_folder,
        "project_id": f.project_id,
        "client_id": f.client_id,
        "origin": f.origin,
        # "aaCLIENTS/Meridian - Q7 Transformation/tenant config" -> shown as where I filed it
        "folder_path": f.folder_path,
        "location": f.location,
        "tag_reason": f.tag_reason,
        "size": f.size,
        "shares": shares or [],
    }


def _shares(s: Session, file_ids: list[str] | None = None, thread_keys: list[str] | None = None) -> dict[str, list[dict]]:
    """Where each file was shared: conversation, by whom, when. Newest first."""
    q = s.query(FileShare, Thread.title).outerjoin(Thread, Thread.key == FileShare.thread_key)
    if file_ids is not None:
        q = q.filter(FileShare.file_id.in_(file_ids))
    if thread_keys is not None:
        q = q.filter(FileShare.thread_key.in_(thread_keys))
    out: dict[str, list[dict]] = defaultdict(list)
    for sh, title in q.order_by(FileShare.shared_at.desc()):
        out[sh.file_id].append({"thread": sh.thread_key, "title": title, "shared_by": "You" if sh.from_me else sh.shared_by,
                                "shared_at": _iso(sh.shared_at), "how": sh.how})
    return out


def _related_scope(s: Session, p: Project | None, client_id: int | None):
    """Which files belong to a topic or client: a query for the ones filed or found for it, and the conversations
    whose shared files count too."""
    if client_id:
        topic_ids = [x for (x,) in s.query(Project.id).filter(Project.client_id == client_id)]
        direct = s.query(File).filter(or_(File.client_id == client_id, File.project_id.in_(topic_ids or [-1])))
        keys = [k for (k,) in s.query(Thread.key).filter(Thread.client_id == client_id)]
    else:
        direct = s.query(File).filter(File.project_id == p.id)
        if p.kind == "theme":
            tq = s.query(Thread).filter(Thread.last_ts >= _now() - timedelta(days=365))
            keys = [th.key for th in _scoped_threads(tq, p)]
        else:
            keys = [k for (k,) in s.query(Thread.key).filter(Thread.project_id == p.id)]
    return direct.filter(or_(File.is_folder.is_(False), File.origin == "shared")), keys


def _blocked_files(s: Session, p: Project | None, client_id: int | None) -> set[str]:
    """Files taken off this topic by hand."""
    if p is None or client_id:
        return set()
    from saw.models import TopicExclusion

    return {key for (key,) in s.query(TopicExclusion.key).filter(
        TopicExclusion.project_id == p.id, TopicExclusion.kind == "file")}


def _related_count(s: Session, p: Project | None, client_id: int | None, limit: int = 500) -> int:
    """How many files _related_files would list. A summary only shows the number, so it reads ids, not files."""
    if not p and not client_id:
        return 0
    direct, keys = _related_scope(s, p, client_id)
    ids = {fid for (fid,) in direct.with_entities(File.id)}
    for i in range(0, len(keys), 500):
        ids.update(fid for (fid,) in s.query(File.id).join(FileShare, FileShare.file_id == File.id)
                   .filter(FileShare.thread_key.in_(keys[i:i + 500])).distinct())
    return min(len(ids - _blocked_files(s, p, client_id)), limit)


def _related_files(s: Session, p: Project | None, client_id: int | None, limit: int = 60) -> list[dict]:
    """Files for a topic or client: filed in my client folders, found by search, or shared in its conversations."""
    if not p and not client_id:
        return []
    direct, keys = _related_scope(s, p, client_id)
    files = {f.id: f for f in direct}
    shares = _shares(s, thread_keys=keys) if keys else {}
    missing = [fid for fid in shares if fid not in files]
    if missing:
        files.update({f.id: f for f in s.query(File).filter(File.id.in_(missing))})
    if files:
        for fid, rows in _shares(s, file_ids=[f for f in files if f not in shares]).items():
            shares[fid] = rows

    def activity(f: File) -> str:
        return max(filter(None, [_iso(f.modified_at)] + [x["shared_at"] for x in shares.get(f.id, [])]), default="")

    blocked = _blocked_files(s, p, client_id)
    rows = sorted((f for fid, f in files.items() if fid not in blocked), key=activity, reverse=True)[:limit]
    return [file_out(f, shares.get(f.id)) for f in rows]


def task_out(t: Task, names) -> dict:
    return {
        "id": t.id,
        "source": t.source,
        "title": t.title,
        "container": t.container,
        "flagged_email": t.flagged_email,
        "notes": t.notes,
        "status": t.status,
        "percent_complete": t.percent_complete,
        "priority": t.priority,
        "due_at": _iso(t.due_at),
        "created_at": _iso(t.created_at),
        "completed_at": _iso(t.completed_at),
        "web_url": t.web_url,
        "project_id": t.project_id,
        "project": names.get(t.project_id) if t.project_id else None,
        "client_id": t.client_id,
        "client": getattr(names, "clients", {}).get(t.client_id) if t.client_id else None,
    }


def _open_tasks(s: Session, p: Project | None = None, client_id: int | None = None):
    q = s.query(Task).filter(Task.status != "completed")
    if client_id:
        topic_ids = [x for (x,) in s.query(Project.id).filter(Project.client_id == client_id)]
        q = q.filter(or_(Task.client_id == client_id, Task.project_id.in_(topic_ids or [-1])))
    elif p is not None:
        q = q.filter(Task.project_id == p.id)
    # Due first (soonest, overdue at the top), then the rest by priority and age.
    rows = q.all()
    rank = {"urgent": 0, "important": 1, "normal": 2, "low": 3}
    return sorted(rows, key=lambda t: (t.due_at is None, _aware_dt(t.due_at), rank.get(t.priority, 2),
                                       _aware_dt(t.created_at)))


def _aware_dt(dt):
    if dt is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _files_query(s: Session, project_id: int | None, days: int, include_folders: bool = False):
    q = s.query(File).filter(File.modified_at >= _now() - timedelta(days=days))
    if not include_folders:
        q = q.filter(File.is_folder.is_(False))
    if project_id is not None:
        q = q.filter(File.project_id == project_id) if project_id else q.filter(File.project_id.is_(None))
    return q.order_by(File.modified_at.desc())


def _local_day(d: datetime) -> tuple[datetime, datetime]:
    local = d.astimezone(TZ).date()
    start = datetime.combine(local, time.min, TZ)
    return start, start + timedelta(days=1)


def _open_threads(s: Session, project_id: int | None, days: int = 14, limit: int = 3) -> list[Thread]:
    q = s.query(Thread).filter(
        Thread.automated.is_(False), Thread.status.in_(OPEN), Thread.last_ts >= _now() - timedelta(days=days)
    )
    q = q.filter(Thread.project_id == project_id) if project_id else q.filter(Thread.project_id.is_(None))
    return q.order_by(Thread.importance.desc(), Thread.last_ts.desc()).limit(limit).all()


# ---------------------------------------------------------------- status / runs


@app.get("/api/status")
def status(s: Session = Depends(db)):
    me = get_state(s, "me") or {}
    last = s.query(Run).filter(Run.status.in_(("ok", "partial", "error"))).order_by(Run.finished_at.desc()).first()
    active = s.query(Run).filter(Run.status.in_(("requested", "running"))).order_by(Run.requested_at).first()
    first_item = s.query(Item.ts).order_by(Item.ts).first()
    last_item = s.query(Item.ts).order_by(Item.ts.desc()).first()
    return {
        "version": APP_VERSION,
        "me": {k: me.get(k) for k in ("name", "email", "title", "given")} if me else None,
        "proxy_configured": bool(settings.proxy_url),
        "direct_outlook": settings.direct_outlook,
        "llm": {"enabled": settings.llm_enabled, "model": settings.active_model or None},
        "interval_minutes": settings.collect_interval_minutes,
        "last_run": run_out(last) if last else None,
        "active_run": run_out(active) if active else None,
        "counts": {
            "items": s.query(Item).count(),
            "threads": s.query(Thread).count(),
            "events": s.query(Event).count(),
            "projects": s.query(Project).count(),
        },
        "earliest_item": _iso(first_item[0]) if first_item else None,
        "latest_item": _iso(last_item[0]) if last_item else None,
        "update": updates.summary(s),
        "ai_check": _ai_check(s),
        "backup_overdue": backup.status(s).get("overdue", False),
        "collection": connection_health.health(s, _now()),
    }


def _ai_check(s: Session) -> dict | None:
    """The daily AI model check, only when it's stuck on something the person has to do (sign in to Azure again), so the
    sidebar can say so: otherwise it's only in Settings → AI model."""
    k = get_state(s, setup_model.KEEPER) or {}
    if k.get("status") == "blocked" and k.get("reason") == "signin":
        return {"reason": "signin", "note": k.get("note")}
    return None


@app.post("/api/updates/check")
def check_updates(s: Session = Depends(db)):
    """Look for a newer release now, rather than waiting for the daily check."""
    if not settings.updates_repo:
        raise HTTPException(400, "Checking for updates is turned off (SAW_UPDATES_REPO is empty)")
    updates.refresh(s, force=True)
    s.commit()
    return updates.summary(s)


@app.get("/api/updates")
def updates_get(s: Session = Depends(db)):
    """The update check, and Update now's progress (polled while it downloads)."""
    return updates.summary(s)


@app.post("/api/updates/download")
def updates_download(s: Session = Depends(db)):
    """Try getting the latest version ready again, after an error."""
    updates.get_ready(s=s)
    return updates.summary(s)


@app.post("/api/updates/apply")
def updates_apply(s: Session = Depends(db)):
    """Update now: WorkStation stops, the launcher swaps the new version's files in, and it starts again on it."""
    try:
        return updates.apply(s)
    except updates.UpdateError as e:
        raise HTTPException(400, str(e)) from e


# ---------------------------------------------------------------- the anonymous daily usage summary (#155)


class UsageIn(BaseModel):
    path: str | None = Field(None, max_length=300)  # a page opened: only which page it is is kept
    minute: bool = False  # a minute with WorkStation in front of me


@app.post("/api/usage")
def usage(body: UsageIn, s: Session = Depends(db)):
    telemetry.record(s, page=telemetry.page_of(body.path) if body.path else None, minute=body.minute)
    return {}


@app.get("/api/telemetry")
def telemetry_get(s: Session = Depends(db)):
    return telemetry.view(s)


class TelemetryIn(BaseModel):
    enabled: bool


@app.put("/api/telemetry")
def telemetry_put(body: TelemetryIn, s: Session = Depends(db)):
    return telemetry.set_enabled(s, body.enabled)


def _save_counts() -> None:
    with SessionLocal() as s:
        try:
            telemetry.save(s)
        except Exception:  # noqa: BLE001 - counting must never break what was counted
            s.rollback()
            log.exception("couldn't save the usage counts")


@app.middleware("http")
async def _count_features(request: Request, call_next):
    """A feature used (telemetry.FEATURES), counted once it has worked. Only its name: nothing from the request.
    Counted in memory; saved at most once a minute."""
    response = await call_next(request)
    if request.method != "GET" and response.status_code < 400 and telemetry.enabled():
        name = telemetry.feature_of(request.method, request.url.path)
        if name and telemetry.count(feature=name) and telemetry.save_due():
            await run_in_threadpool(_save_counts)
    return response


class IntroSeen(BaseModel):
    path: str


@app.get("/api/intros")
def get_intros(s: Session = Depends(db)):
    """Which pages have had their intro (#111), at which version."""
    out = intros.current(s)
    s.commit()
    return out


@app.post("/api/intros")
def intro_seen(body: IntroSeen, s: Session = Depends(db)):
    out = intros.seen(s, body.path)
    s.commit()
    return out


@app.post("/api/intros/reset")
def intros_reset(s: Session = Depends(db)):
    out = intros.reset(s)
    s.commit()
    return out


@app.get("/api/whats-new")
def get_whats_new(s: Session = Depends(db)):
    """After an update: the highlights since the version this person had, a fact, and their pledges so far."""
    out = whats_new.pending(s)
    s.commit()  # the fact chosen for this version
    return {"pending": out}


@app.get("/api/whats-new/video")
def whats_new_video():
    """The newest feature video up to this version, to watch again from About (#204)."""
    return {"video": whats_new.latest_video()}


@app.get("/api/waiting-lines")
def waiting_lines():
    """Facts and tips to show while WorkStation works on something that takes a while."""
    return {"facts": whats_new.facts(), "tips": whats_new.tips()}


class OathIn(BaseModel):
    objected: bool = False


@app.post("/api/whats-new/oath")
def take_oath(body: OathIn, s: Session = Depends(db)):
    out = whats_new.acknowledge(s, body.objected)
    s.commit()
    return out


def run_out(r: Run) -> dict:
    return {
        "id": r.id,
        "trigger": r.trigger,
        "status": r.status,
        "requested_at": _iso(r.requested_at),
        "started_at": _iso(r.started_at),
        "finished_at": _iso(r.finished_at),
        "stats": r.stats or {},
        "error": r.error,
    }


def _repo_doc(name: str) -> dict:
    path = Path(__file__).resolve().parent.parent / name
    return {"markdown": path.read_text(encoding="utf-8") if path.exists() else ""}


@app.get("/api/roadmap")
def roadmap():
    """ROADMAP.md, as built into this version."""
    return _repo_doc("ROADMAP.md")


@app.get("/api/changelog")
def changelog():
    """CHANGELOG.md, as built into this version."""
    return _repo_doc("CHANGELOG.md")


@app.get("/api/runs")
def runs(s: Session = Depends(db)):
    return [run_out(r) for r in s.query(Run).order_by(Run.requested_at.desc()).limit(25).all()]


@app.post("/api/run")
def run_now(s: Session = Depends(db)):
    existing = s.query(Run).filter(Run.status.in_(("requested", "running"))).first()
    if existing:
        return run_out(existing)
    r = Run(trigger="manual", status="requested")
    s.add(r)
    s.commit()
    return run_out(r)


# ---------------------------------------------------------------- personal contacts


class PersonalIn(BaseModel):
    thread_key: str | None = None
    address: str | None = None


@app.get("/api/personal")
def personal_get(s: Session = Depends(db)):
    return {"addresses": personal_addresses(s)}


@app.post("/api/personal")
def personal_add(body: PersonalIn, s: Session = Depends(db)):
    """Mark people as personal: their conversations with me are deleted here and never collected again."""
    me = (get_state(s, "me") or {}).get("email") or ""
    if body.thread_key:
        if not s.get(Thread, body.thread_key):
            raise HTTPException(404, "Conversation not found")
        add = other_participants(s, body.thread_key, me)
    elif body.address and "@" in body.address:
        add = [body.address.strip().lower()]
    else:
        raise HTTPException(400, "Give a conversation or an email address")
    if not add:
        raise HTTPException(400, "No one else in this conversation has an email address")
    current = personal_addresses(s)
    set_state(s, PERSONAL_KEY, sorted(set(current) | set(add)))
    s.flush()
    removed = purge_excluded(s, load_exclusions_for(s), me)
    s.commit()
    return {"addresses": personal_addresses(s), "added": add, "removed": removed}


class InterestsIn(BaseModel):
    interests: list[str]


@app.get("/api/engage/interests")
def engage_interests_get(s: Session = Depends(db)):
    return {"interests": engage_interests(s)}


@app.put("/api/engage/interests")
def engage_interests_put(body: InterestsIn, s: Session = Depends(db)):
    """Subjects to follow on Viva Engage. The feeds are read again from the start next run."""
    clean = list(dict.fromkeys(x.strip() for x in body.interests if x and x.strip() and len(x.strip()) <= 60))[:40]
    set_state(s, ENGAGE_INTERESTS, clean)
    set_state(s, "engage.feeds", None)
    set_state(s, "engage.last_run", None)
    s.commit()
    return {"interests": clean}


@app.delete("/api/personal/{address}")
def personal_remove(address: str, s: Session = Depends(db)):
    set_state(s, PERSONAL_KEY, [a for a in personal_addresses(s) if a != address.lower()])
    s.commit()
    return {"addresses": personal_addresses(s)}


# ---------------------------------------------------------------- GitHub Copilot credits


@app.get("/api/copilot-usage")
def copilot_usage_get(s: Session = Depends(db)):
    return copilot_usage.summary(s)


@app.post("/api/copilot-usage/refresh")
def copilot_usage_refresh(s: Session = Depends(db)):
    copilot_usage.refresh(s)
    s.commit()
    return copilot_usage.summary(s)


class GitHubTokenIn(BaseModel):
    token: str


@app.post("/api/copilot-usage/token")
def copilot_usage_token(body: GitHubTokenIn, s: Session = Depends(db)):
    """Setup and Settings: check a GitHub token with GitHub, then save it and show its numbers. Not saved if it fails."""
    try:
        out = copilot_usage.connect(s, body.token)
    except copilot_usage.TokenError as e:
        raise HTTPException(400, str(e)) from e
    s.commit()
    return out


@app.get("/api/cowork-usage")
def cowork_usage_get(s: Session = Depends(db)):
    return cowork_usage.summary(s)


@app.post("/api/cowork-usage")
def cowork_usage_post(body: dict, s: Session = Depends(db)):
    """Called by the WorkStation Edge extension with the numbers Cowork caches in your browser."""
    try:
        cowork_usage.ingest(s, body)
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(400, f"Not a Cowork allowance: {e}")
    s.commit()
    return cowork_usage.summary(s)


@app.post("/api/copilot-sessions")
def copilot_sessions_post(body: dict, s: Session = Depends(db)):
    """Called by the WorkStation Edge extension with the Copilot Chat list or Cowork tasks (titles and times, no prompts)."""
    from sqlalchemy.exc import IntegrityError

    from saw import copilot_sessions

    for attempt in range(2):
        try:
            r = copilot_sessions.ingest(s, body)
            s.commit()
            return r
        except (KeyError, TypeError, ValueError) as e:
            raise HTTPException(400, f"Not a Copilot session list: {e}")
        except IntegrityError:
            # Two lists arrived at once (the page and its first refresh) and both added the same session: try again.
            s.rollback()
            if attempt:
                raise


@app.get("/api/copilot-sessions")
def copilot_sessions_get(days: int = 90, kind: str | None = None, q: str | None = None, project_id: int | None = None,
                         client_id: int | None = None, s: Session = Depends(db)):
    from saw import copilot_sessions

    return copilot_sessions.listing(s, _project_names(s), days=max(1, min(days, 3650)), kind=kind, q=q,
                                    project_id=project_id, client_id=client_id)


@app.patch("/api/copilot-sessions/{sid:path}")
def copilot_session_patch(sid: str, body: dict, s: Session = Depends(db)):
    """Set (or clear) a session's client and topic by hand, as for conversations; unlock_project lets WorkStation decide again."""
    from saw import copilot_sessions
    from saw.models import CopilotSession

    r = s.get(CopilotSession, sid)
    if not r:
        raise HTTPException(404, "Session not found")
    if body.get("add_theme_id") or body.get("remove_theme_id"):
        _toggle_theme(s, r, body.get("add_theme_id"), body.get("remove_theme_id"))
    elif body.get("unlock_project"):
        r.topic_locked = False
        copilot_sessions.tag(s, [r])
    else:
        if body.get("project_id"):
            p = s.get(Project, int(body["project_id"]))
            if not p:
                raise HTTPException(404, "Topic not found")
            r.project_id, r.client_id = p.id, p.client_id
        elif body.get("clear_project"):
            r.project_id = None
            r.client_id = None if body.get("clear_client") else body.get("client_id", r.client_id)
        if body.get("clear_themes"):
            _clear_themes(r)
        r.topic_locked = True
    s.commit()
    return copilot_sessions.out(r, _project_names(s))

@app.post("/api/extension/hello")
def extension_hello(body: dict, s: Session = Depends(db)):
    """Called by the WorkStation Edge extension (1.7.0 on) when it's loaded and when Edge starts."""
    out = cowork_usage.hello(s, body)
    s.commit()
    return out


@app.get("/api/extension")
def extension_get(s: Session = Depends(db)):
    return cowork_usage.extension_status(s)


@app.post("/api/extension/set-up")
def extension_set_up(s: Session = Depends(db)):
    """Desktop app: opens Edge's Extensions page in the work profile, with the extension's folder on the clipboard."""
    if cowork_usage.SET_UP is None:
        raise HTTPException(409, "Only the desktop app can open Edge for you.")
    cowork_usage.SET_UP()
    return cowork_usage.extension_status(s)


@app.get("/api/extension.zip")
def extension_download():
    """The WorkStation Edge extension, so people without the repo can load it (Token burn → Copilot Cowork credits)."""
    version = cowork_usage.extension_version()
    if not version:
        raise HTTPException(404, "The extension isn't included in this build")
    return Response(cowork_usage.extension_zip(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="workstation-edge-extension-{version}.zip"'})


# ---------------------------------------------------------------- today


@app.get("/api/today")
def today(s: Session = Depends(db)):
    names = _project_names(s)
    now = _now()
    # In UTC: SQLite (tests) keeps naive UTC and would compare a Sydney midnight as if it were UTC.
    start, end = (d.astimezone(timezone.utc) for d in _local_day(now))
    events = (
        s.query(Event)
        .filter(Event.start < end, Event.end > start, Event.cancelled.is_(False))
        .order_by(Event.start)
        .all()
    )
    t_start, t_end = end, end + timedelta(days=1)
    tomorrow = (
        s.query(Event)
        .filter(Event.start < t_end, Event.end > t_start, Event.cancelled.is_(False), Event.personal.is_(False))
        .order_by(Event.start)
        .all()
    )
    agenda = []
    for e in events:
        out = event_out(e, names)
        out["context"] = (
            threads_out(s, _open_threads(s, e.project_id), names) if (e.project_id and not e.personal) else []
        )
        agenda.append(out)

    from saw.schedule import parked

    base = s.query(Thread).filter(Thread.automated.is_(False))
    if aside := parked(s, now):  # put aside until a reminder (Schedule, #11): back when it's due or someone writes
        base = base.filter(Thread.key.notin_(list(aside)))
    needs_me = (
        base.filter(Thread.status == "waiting_on_me", Thread.last_ts >= now - timedelta(days=14))
        .order_by(Thread.importance.desc(), Thread.last_ts.desc())
        .limit(30)
        .all()
    )
    waiting = (
        base.filter(Thread.status == "waiting_on_others", Thread.last_ts >= now - timedelta(days=14))
        .order_by(Thread.importance.desc(), Thread.last_ts.desc())
        .limit(20)
        .all()
    )
    recent = (
        base.filter(Thread.last_ts >= now - timedelta(hours=24), Thread.status.notin_(CLOSED))
        .order_by(Thread.last_ts.desc())
        .limit(40)
        .all()
    )
    # Headline numbers: true counts, not the length of the (capped) lists.
    fortnight = base.filter(Thread.last_ts >= now - timedelta(days=14))
    asks_of_me = mine = 0
    listed = (base.filter(Thread.status.notin_(CLOSED), Thread.last_ts >= now - timedelta(days=30))
              .with_entities(Thread.key, Thread.asks, Thread.my_commitments).all())
    hidden = hidden_items(s, [k for k, _, _ in listed])  # items I've marked done, not needed or on hold
    for k, a, m in listed:
        asks_of_me += sum(1 for x in (a or []) if isinstance(x, dict) and x.get("text") and not is_hidden(hidden, k, "asks", x))
        mine += sum(1 for x in (m or []) if isinstance(x, dict) and x.get("text") and not is_hidden(hidden, k, "mine", x))
    open_tasks = s.query(Task).filter(Task.status != "completed").all()
    meetings = [o for o in agenda if not o["personal"] and not o["solo"] and not o["all_day"] and not o["background"]]
    left = [o for o in meetings if datetime.fromisoformat(o["end"]) > now]
    counts = {
        "needs_me": fortnight.filter(Thread.status == "waiting_on_me").count(),
        "waiting_on_others": fortnight.filter(Thread.status == "waiting_on_others").count(),
        "asks_of_me": asks_of_me,
        "my_commitments": mine,
        "meetings": len(meetings),
        "meetings_left": len(left),
        "meeting_minutes_left": round(sum(
            (datetime.fromisoformat(o["end"]) - max(now, datetime.fromisoformat(o["start"]))).total_seconds()
            for o in left) / 60),
        "recent": len(recent),
        # A booking that runs for days is listed under tomorrow but isn't counted.
        "tomorrow": sum(1 for e in tomorrow if not is_background(e)),
        "tasks": len(open_tasks),
        "tasks_due": sum(1 for x in open_tasks if x.due_at and _aware_dt(x.due_at) <= now + timedelta(days=7)),
        "tasks_overdue": sum(1 for x in open_tasks if x.due_at and _aware_dt(x.due_at) < now),
    }
    return {
        "date": start.date().isoformat(),
        "counts": counts,
        "agenda": agenda,
        "tomorrow": [event_out(e, names) for e in tomorrow],
        "needs_me": threads_out(s, needs_me, names),
        "waiting_on_others": threads_out(s, waiting, names),
        "recent": threads_out(s, recent, names),
    }


# ---------------------------------------------------------------- topics and clients
# A "project" in the database and API is a topic: kind engagement | opportunity | theme | event | internal.


def _thread_scope(q, p: Project | None, client_id: int | None = None):
    """Filter a Thread query to a topic, a client or 'unassigned'. Themes are tags, so they filter in Python."""
    if client_id:
        return q.filter(Thread.client_id == client_id), None
    if p is None:
        return q.filter(Thread.project_id.is_(None), Thread.client_id.is_(None)), None
    q = allowed(q, Thread.key, p.id, "thread")
    if p.kind == "theme":
        return q, (lambda t: p.id in (t.theme_ids or []))
    return q.filter(Thread.project_id == p.id), None


def _scoped_threads(q, p: Project | None, client_id: int | None = None, limit: int | None = None) -> list[Thread]:
    q, keep = _thread_scope(q, p, client_id)
    if keep is None:
        return (q.limit(limit) if limit else q).all()
    # A theme's conversations are a few among all of them, so read only the tags, then load the ones that match.
    tagged = q.filter(cast(Thread.theme_ids, String) != "[]").with_entities(Thread.key, Thread.theme_ids)
    keys = [t.key for t in tagged if keep(t)][:limit]
    found = {t.key: t for i in range(0, len(keys), 500)
             for t in q.session.query(Thread).filter(Thread.key.in_(keys[i:i + 500]))}
    return [found[k] for k in keys if k in found]


def _scoped_events(s: Session, eq, p: Project | None, client_id: int | None = None) -> list[Event]:
    if client_id:
        return eq.filter(Event.client_id == client_id).all()
    if p is None:
        return eq.filter(Event.project_id.is_(None), Event.client_id.is_(None)).all()
    if p.kind == "theme":
        terms = list(p.keywords or []) or [p.name]
        return [e for e in eq.all() if _keyword_hits(terms, f"{e.subject or ''} {e.body_preview or ''}".lower())]
    return eq.filter(Event.project_id == p.id).all()


def _summary(s: Session, p: Project | None, now: datetime, client: Client | None = None) -> dict:
    cid = client.id if client else None
    base = s.query(Thread).filter(Thread.automated.is_(False))
    recent = _scoped_threads(
        base.filter(Thread.last_ts >= now - timedelta(days=14), Thread.status.notin_(CLOSED)), p, cid)
    last = next(iter(_scoped_threads(base.order_by(Thread.last_ts.desc()), p, cid, limit=1)), None)
    eq = s.query(Event).filter(Event.start >= now, Event.cancelled.is_(False), Event.personal.is_(False)).order_by(Event.start)
    nxt = next((e for e in _scoped_events(s, eq, p, cid) if not is_background(e)), None)
    people = Counter()
    me = ((get_state(s, "me") or {}).get("email") or "").lower()
    for t in recent:
        for part in t.participants or []:
            if part.get("email") and part.get("name") and part["email"].lower() != me:
                people[part["name"]] += 1
    return {
        "id": (client.id if client else p.id if p else 0),
        "name": client.name if client else p.name if p else "Unassigned",
        "kind": "client" if client else (p.kind if p else None),
        "client_id": cid or (p.client_id if p else None),
        "description": p.description if p else None,
        "active_threads": len(recent),
        "waiting_on_me": sum(1 for t in recent if t.status == "waiting_on_me"),
        "waiting_on_others": sum(1 for t in recent if t.status == "waiting_on_others"),
        "last_activity": _iso(last.last_ts) if last else None,
        "last_title": last.title if last else None,
        "next_meeting": {"subject": nxt.subject, "start": _iso(nxt.start)} if nxt else None,
        "top_people": [n for n, _ in people.most_common(5)],
        "sources": dict(Counter(t.source for t in recent)),
        "docs": _related_count(s, p, cid),
        "tasks": len(_open_tasks(s, p, cid)) if (p or cid) else 0,
        "pin_menu": bool(p and p.pin_menu),
        "pin_home": bool(p and p.pin_home),
    }


def _project_summary(s: Session, pid: int | None, name: str, now: datetime) -> dict:
    """Kept for callers outside this section (and Ask)."""
    return _summary(s, s.get(Project, pid) if pid else None, now)


@app.get("/api/projects")
def projects(s: Session = Depends(db)):
    """The Topics page: topics (grouped by client in the UI), clients, suggestions and what's unassigned."""
    now = _now()
    topics = s.query(Project).filter(Project.active.is_(True), Project.suggested.is_(False)).all()
    names = _project_names(s)
    rows = [{**_summary(s, p, now), "client": names.clients.get(p.client_id)} for p in topics]
    rows.sort(key=lambda r: r["last_activity"] or "", reverse=True)
    clients = []
    for c in s.query(Client).filter(Client.active.is_(True)).order_by(Client.name).all():
        clients.append({**_summary(s, None, now, client=c), "domains": c.domains or [],
                        "topic_ids": [p.id for p in topics if p.client_id == c.id]})
    suggested = s.query(Project).filter(Project.suggested.is_(True)).order_by(Project.created_at.desc()).all()
    keys = {k for p in suggested for k in (p.suggestion or {}).get("examples") or []}
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_(keys))} if keys else {}
    suggestions = [_suggestion_out(p, names, threads) for p in suggested]
    return {"projects": rows, "clients": clients, "suggestions": suggestions, "unassigned": _summary(s, None, now),
            "max_pending": topic_suggestions.MAX_PENDING}


@app.get("/api/topics/find")
def find_topics_status():
    """Find topics now (#190): whether it's running, and what the last run found."""
    return topic_suggestions.status()


@app.post("/api/topics/find")
def find_topics():
    """Find topics now (#190): suggest topics in the background, looking back further than the daily run."""
    try:
        return topic_suggestions.find()
    except topic_suggestions.Busy as e:
        raise HTTPException(429, str(e)) from e


def _detail(s: Session, p: Project | None, client: Client | None, days: int) -> dict:
    names = _project_names(s)
    now = _now()
    cid = client.id if client else None
    tq = s.query(Thread).filter(Thread.automated.is_(False), Thread.last_ts >= now - timedelta(days=days))
    threads = _scoped_threads(tq.order_by(Thread.last_ts.desc()), p, cid, limit=150)
    eq = s.query(Event).filter(
        Event.start >= now - timedelta(days=7), Event.cancelled.is_(False), Event.personal.is_(False)
    ).order_by(Event.start)
    events = _scoped_events(s, eq, p, cid)

    me_email = ((get_state(s, "me") or {}).get("email") or "").lower()
    people: dict[str, dict] = {}
    for t in threads:
        for part in t.participants or []:
            e = (part.get("email") or "").lower()
            if not e or e == me_email:
                continue
            row = people.setdefault(e, {"email": e, "name": part.get("name") or e, "threads": 0, "sources": Counter()})
            row["threads"] += 1
            row["sources"][t.source] += 1
    people_out = sorted(people.values(), key=lambda r: -r["threads"])[:25]
    for r in people_out:
        r["sources"] = dict(r["sources"])

    loops = {"asks": [], "mine": [], "theirs": [], "decisions": []}
    hidden = hidden_items(s, [t.key for t in threads if t.status in OPEN])
    for t in threads:
        ref = {"thread": t.key, "title": t.title, "ts": _iso(t.last_ts)}
        if t.status in OPEN:
            for lst, field in (("asks", t.asks), ("mine", t.my_commitments), ("theirs", t.their_commitments)):
                loops[lst] += [{**a, **ref} for a in (field or []) if isinstance(a, dict) and not is_hidden(hidden, t.key, lst, a)]
        loops["decisions"] += [{"text": d, **ref} for d in (t.decisions or []) if isinstance(d, str)]
    summary = _summary(s, p, now, client=client)
    out = {
        "id": summary["id"],
        "name": summary["name"],
        "kind": summary["kind"],
        "description": summary["description"],
        "client_id": summary["client_id"],
        "client": names.clients.get(summary["client_id"]) if summary["client_id"] else None,
        "summary": summary,
        "threads": threads_out(s, threads, names),
        "events": [event_out(e, names) for e in events],
        "people": people_out,
        "loops": loops,
        "files": _related_files(s, p, cid),
        "copilot": _copilot_for(s, p, cid, names),
        "tasks": [task_out(t, names) for t in _open_tasks(s, p, cid)] if (p or cid) else [],
    }
    if client:
        topics = s.query(Project).filter(Project.client_id == client.id, Project.suggested.is_(False)).order_by(Project.name)
        out["topics"] = [{"id": t.id, "name": t.name, "kind": t.kind, "active": t.active} for t in topics]
    return out


class TopicItemIn(BaseModel):
    kind: str = "note"  # note | link
    title: str | None = None
    url: str | None = None
    text: str | None = None


def _topic_item_out(t: TopicItem) -> dict:
    return {"id": t.id, "kind": t.kind, "title": t.title, "url": t.url, "text": t.text,
            "created_at": _iso(t.created_at), "updated_at": _iso(t.updated_at)}


def _clean_item(body: TopicItemIn) -> dict:
    kind = "link" if body.kind == "link" else "note"
    url = (body.url or "").strip() or None
    if kind == "link" and not (url and url.lower().startswith(("http://", "https://"))):
        raise HTTPException(400, "A link needs an http(s) address")
    text, title = (body.text or "").strip() or None, (body.title or "").strip()[:300] or None
    if kind == "note" and not (text or title):
        raise HTTPException(400, "A note needs some text")
    return {"kind": kind, "url": url if kind == "link" else None, "title": title, "text": text}


# A topic's or a client's own notes and links: /api/projects/{id}/items and /api/clients/{id}/items (#113).
def _item_routes(scope: str, col: str, model, what: str) -> None:
    def list_items(oid: int, s: Session = Depends(db)):
        rows = s.query(TopicItem).filter(getattr(TopicItem, col) == oid).order_by(TopicItem.created_at.desc(), TopicItem.id.desc())
        return [_topic_item_out(t) for t in rows]

    def add_item(oid: int, body: TopicItemIn, s: Session = Depends(db)):
        if not s.get(model, oid):
            raise HTTPException(404, f"{what} not found")
        t = TopicItem(**{col: oid}, **_clean_item(body))
        s.add(t)
        s.commit()
        return _topic_item_out(t)

    def edit_item(oid: int, iid: int, body: TopicItemIn, s: Session = Depends(db)):
        t = s.get(TopicItem, iid)
        if not t or getattr(t, col) != oid:
            raise HTTPException(404, "Not found")
        for k, v in _clean_item(body).items():
            setattr(t, k, v)
        t.updated_at = _now()
        s.commit()
        return _topic_item_out(t)

    def delete_item(oid: int, iid: int, s: Session = Depends(db)):
        t = s.get(TopicItem, iid)
        if t and getattr(t, col) == oid:
            s.delete(t)
            s.commit()
        return {"ok": True}

    base = f"/api/{scope}/{{oid}}/items"
    app.add_api_route(base, list_items, methods=["GET"], name=f"{scope}_items")
    app.add_api_route(base, add_item, methods=["POST"], name=f"{scope}_item_add")
    app.add_api_route(base + "/{iid}", edit_item, methods=["PUT"], name=f"{scope}_item_edit")
    app.add_api_route(base + "/{iid}", delete_item, methods=["DELETE"], name=f"{scope}_item_delete")


_item_routes("projects", "project_id", Project, "Topic")
_item_routes("clients", "client_id", Client, "Client")


def _copilot_for(s: Session, p, cid, names) -> list[dict]:
    """My Copilot Chat conversations and Cowork tasks for a topic, theme or client (latest 30)."""
    from saw import copilot_sessions
    from saw.models import CopilotSession

    q = s.query(CopilotSession)
    if p is not None and p.kind == "theme":
        pass  # themes are tags (a JSON list): filtered below
    elif p is not None:
        q = q.filter(CopilotSession.project_id == p.id)
    elif cid:
        q = q.filter(CopilotSession.client_id == cid)
    else:
        q = q.filter(CopilotSession.project_id.is_(None), CopilotSession.client_id.is_(None))
    rows = q.order_by(CopilotSession.updated_at.desc().nullslast()).limit(1000 if p is not None and p.kind == "theme" else 30).all()
    if p is not None and p.kind == "theme":
        rows = [r for r in rows if p.id in (r.theme_ids or [])]
    return [copilot_sessions.out(r, names) for r in rows[:30]]

@app.get("/api/projects/{pid}")
def project_detail(pid: int, days: int = 30, s: Session = Depends(db)):
    p = None
    if pid:
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "Topic not found")
    return _detail(s, p, None, days)


@app.get("/api/clients/{cid}")
def client_detail(cid: int, days: int = 30, s: Session = Depends(db)):
    c = s.get(Client, cid)
    if not c:
        raise HTTPException(404, "Client not found")
    return _detail(s, None, c, days)


def _due_key(r: dict) -> tuple:
    due = r.get("due")
    has = isinstance(due, str) and due.strip() and due.strip().lower() not in ("null", "none")
    return (0 if has else 1, str(due) if has else "")


@app.get("/api/asks")
def asks(project_id: int | None = None, client_id: int | None = None, days: int = 30, s: Session = Depends(db)):
    """The three lists, one row per item (saw/followup.py). Items I've marked done, no longer needed or on hold are
    left out and counted in `hidden`; closing a conversation still takes all its items off."""
    names = _project_names(s)
    q = s.query(Thread).filter(
        Thread.automated.is_(False),
        Thread.status.notin_(CLOSED),
        Thread.last_ts >= _now() - timedelta(days=days),
    ).order_by(Thread.last_ts.desc())
    if client_id:
        rows = _scoped_threads(q, None, client_id, limit=500)
    elif project_id is not None:
        rows = _scoped_threads(q, s.get(Project, project_id) if project_id else None, limit=500)
    else:
        rows = q.limit(500).all()
    items: dict[str, list[Followup]] = defaultdict(list)
    keys = [t.key for t in rows]
    for i in range(0, len(keys), 500):
        for f in (s.query(Followup).filter(Followup.thread_key.in_(keys[i:i + 500]), Followup.gone_at.is_(None))
                  .order_by(Followup.position, Followup.id)):
            items[f.thread_key].append(f)
    out: dict[str, list] = {"asks": [], "mine": [], "theirs": []}
    hidden = {lst: {st: 0 for st in FOLLOWUP_HIDDEN} for lst in out}
    tidied: dict[str, list] = {lst: [] for lst in out}
    shown: dict[int, dict] = {}
    for t in rows:
        ref = {
            "thread": t.key,
            "title": t.title,
            "source": t.source,
            "status": t.status,
            "project_id": t.project_id,
            "project": names.get(t.project_id) if t.project_id else None,
            "client_id": t.client_id,
            "client": names.clients.get(t.client_id) if t.client_id else None,
            "ts": _iso(t.last_ts),
        }
        for f in items.get(t.key, []):
            if f.state in FOLLOWUP_SHOWN:
                row = {**followup_out(f), **ref}
                if f.state == "proposed" and f.proposal:
                    row["proposal"] = {k: f.proposal.get(k) for k in PROPOSAL_FIELDS if k in f.proposal}
                out[f.list].append(row)
                shown[f.id] = row
            elif f.state in FOLLOWUP_TIDIED:
                tidied[f.list].append((f, ref))
            elif f.state in hidden[f.list]:
                hidden[f.list][f.state] += 1
    _tidied_and_similar(s, tidied, shown)
    for rows_ in out.values():
        rows_.sort(key=_due_key)  # stable: keeps most-recent-first within the same due date
    lv = followup_check.level()
    return {**out, "hidden": hidden, "tidied": tidied,
            "done_check": {"level": lv, "confirm_all": list(followup_check.LEVELS[lv]["confirm_all"])}}


def _tidied_and_similar(s: Session, tidied: dict[str, list], shown: dict[int, dict]) -> None:
    """Fill in "Tidied for you" (with what to undo and why) and, on items others were merged into, "+N similar"."""
    ids = [f.id for rows in tidied.values() for f, _ in rows]
    last: dict[int, ActionLog] = {}
    for i in range(0, len(ids), 500):
        for e in (s.query(ActionLog).filter(ActionLog.followup_id.in_(ids[i:i + 500]),
                                            ActionLog.action.in_(("tidied", "merged")))
                  .order_by(ActionLog.id.desc())):
            last.setdefault(e.followup_id, e)
    into = {f.merged_into for rows in tidied.values() for f, _ in rows if f.merged_into}
    kept = {f.id: f for f in s.query(Followup).filter(Followup.id.in_(into))} if into else {}
    for lst, rows in tidied.items():
        out = []
        for f, ref in rows:
            e = last.get(f.id)
            row = {**followup_out(f), **ref, "reason": e.reason if e else None,
                   "action_id": e.id if e and e.to_state == f.state else None, "at": _iso(_aware_dt(f.decided_at))}
            if f.merged_into and f.merged_into in kept:
                k = kept[f.merged_into]
                row["merged_into"] = {"id": k.id, "text": k.text, "thread": k.thread_key}
                if k.id in shown:
                    shown[k.id].setdefault("similar", []).append(
                        {"id": f.id, "text": f.text, "thread": f.thread_key, "title": ref["title"]})
            out.append(row)
        out.sort(key=lambda r: r["at"] or "", reverse=True)
        tidied[lst] = out


def followup_out(f: Followup) -> dict:
    out = {"id": f.id, "state": f.state, "text": f.text, "due": f.due}
    if f.list != "theirs":
        out["copilot"] = f.copilot
        out["minutes"], out["focus"] = f.minutes, f.focus  # the analysis's rough estimate (Schedule, #11)
    if f.person:
        out["who" if f.list == "theirs" else "from"] = f.person
    return out


class FollowupPatch(BaseModel):
    state: str


PROPOSAL_FIELDS = ("verdict", "reason", "evidence", "confidence", "condition", "duplicate_of", "duplicate_text")


def _followup_done(f: Followup, entry) -> dict:
    return {**followup_out(f), "action_id": entry.id if entry else None, "list": f.list, "thread": f.thread_key, "decided_by": f.decided_by,
            "decided_at": _iso(_aware_dt(f.decided_at)), "first_seen": _iso(_aware_dt(f.first_seen)),
            "last_seen": _iso(_aware_dt(f.last_seen))}


@app.patch("/api/followups/{fid}")
def patch_followup(fid: int, body: FollowupPatch, s: Session = Depends(db)):
    """Done, no longer needed or on hold for one item (or open again, to undo). Sticks across re-analysis.
    On an item WorkStation is asking about, this answers the question (open is "Not yet")."""
    if body.state not in FOLLOWUP_STATES:
        raise HTTPException(422, f"Unknown state: {body.state}")
    f = s.get(Followup, fid)
    if not f:
        raise HTTPException(404, "Item not found")
    if f.state == "proposed":
        try:
            entry = review_followup(s, f, "not_yet" if body.state == "open" else body.state)
        except ActionError as err:
            raise HTTPException(err.status, str(err))
    else:
        entry = decide(s, f, body.state)
    s.commit()
    return _followup_done(f, entry)


class ReviewIn(BaseModel):
    answer: str


@app.post("/api/followups/{fid}/review")
def review_item(fid: int, body: ReviewIn, s: Session = Depends(db)):
    """My answer to what WorkStation suggests about an item: done, not_needed, on_hold, not_yet, or for a possible
    duplicate same / different. Logged in Done for you, with Undo."""
    f = s.get(Followup, fid)
    if not f:
        raise HTTPException(404, "Item not found")
    try:
        entry = review_followup(s, f, body.answer)
    except ActionError as err:
        raise HTTPException(err.status, str(err))
    s.commit()
    return _followup_done(f, entry)


class DoneAllIn(BaseModel):
    ids: list[int]


@app.post("/api/followups/done-all")
def done_all_items(body: DoneAllIn, s: Session = Depends(db)):
    """Confirm every one of these items that looks done clearly enough (high confidence, or medium as well on Keen)."""
    entries = followup_done_all(s, body.ids)
    s.commit()
    return {"count": len(entries), "action_ids": [e.id for e in entries],
            "ids": [e.followup_id for e in entries]}


@app.get("/api/followups/check")
def check_followups_status():
    """Check what I've done (#191): whether it's running, how far it's got, and what the last run found."""
    return followup_check.status()


@app.post("/api/followups/check")
def check_followups():
    """Check what I've done (#191): run the rules and the AI check now, in the background. Nothing is closed."""
    try:
        return followup_check.check_now()
    except followup_check.Busy as e:
        raise HTTPException(429, str(e)) from e


class CopilotPromptIn(BaseModel):
    thread: str | None = None
    text: str
    kind: str = "asks"
    due: str | None = None
    from_: str | None = Field(None, alias="from")


@app.post("/api/copilot/prompt")
def copilot_prompt(body: CopilotPromptIn, s: Session = Depends(db)):
    """A ready-to-paste Copilot Chat or Cowork prompt for one ask or promise, with its links."""
    from saw.copilot_prompt import draft

    return draft(s, {"thread": body.thread, "text": body.text, "kind": body.kind, "due": body.due, "from": body.from_})


class DraftIn(BaseModel):
    thread: str
    mode: str = "reply"
    ask: str = ""
    about: str = ""  # the item on Asked of me it answers


class DraftSave(BaseModel):
    thread: str | None = None
    mode: str
    subject: str = ""
    body: str
    to: list[str] = []
    cc: list[str] = []
    reply_to: str | None = None


@app.post("/api/drafts/write")
def write_draft(body: DraftIn, s: Session = Depends(db)):
    """An email or Teams reply for one conversation, written by the AI model for me to edit. Writes nothing anywhere."""
    from saw import drafts

    try:
        out = drafts.write(s, body.thread, body.mode, body.ask, about=body.about)
    except drafts.DraftError as e:
        raise HTTPException(e.status, str(e)) from e
    return {**out, "can_save": settings.email_drafts, "can_post": settings.teams_post}


@app.post("/api/drafts/save")
def save_draft(body: DraftSave, s: Session = Depends(db)):
    """Put a draft in my Outlook Drafts (#194), if Settings → Email drafts is on. Never sends."""
    from saw import drafts

    if not settings.email_drafts:
        raise HTTPException(403, "Saving drafts in Outlook is off. Turn it on in Settings → Email drafts, or copy the text.")
    try:
        client = m365_client(timeout=60)
    except Exception as e:  # noqa: BLE001 - no proxy set up
        raise HTTPException(400, str(e)) from e
    try:
        out = drafts.save(s, client, body.model_dump())
    except drafts.DraftError as e:
        raise HTTPException(e.status, str(e)) from e
    except Exception as e:  # noqa: BLE001 - the connector's own error, said in the drawer
        log.warning("saving an email draft failed: %s", str(e)[:300])
        raise HTTPException(502, f"Outlook didn't take the draft: {str(e)[:200]}") from e
    finally:
        client.close()
    s.commit()
    return out


class TeamsPostIn(BaseModel):
    thread: str
    body: str
    about: str = ""


def _teams_client() -> McpClient:
    try:
        return m365_client(timeout=60)
    except Exception as e:  # noqa: BLE001 - no proxy set up
        raise HTTPException(400, str(e)) from e


@app.post("/api/teams/post")
def post_teams_reply(body: TeamsPostIn, s: Session = Depends(db)):
    """Post my reply, as I left it, in the Teams chat it answers, if Settings → Teams replies is on."""
    from saw import drafts

    if not settings.teams_post:
        raise HTTPException(403, "Posting in Teams is off. Turn it on in Settings → Teams replies, or copy the text.")
    client = _teams_client()
    try:
        out = drafts.post(s, client, body.thread, body.body, body.about)
    except drafts.DraftError as e:
        raise HTTPException(e.status, str(e)) from e
    except Exception as e:  # noqa: BLE001 - the connector's own error, said in the dialog
        log.warning("posting a Teams reply failed: %s", str(e)[:300])
        raise HTTPException(502, f"Teams didn't take the message: {str(e)[:200]}") from e
    finally:
        client.close()
    s.commit()
    return out


@app.post("/api/teams/post/{action_id}/undo")
def undo_teams_reply(action_id: int, s: Session = Depends(db)):
    """Take back a Teams reply WorkStation posted, within a few minutes."""
    from saw import drafts

    client = _teams_client()
    try:
        entry = drafts.unpost(s, client, action_id)
    except drafts.DraftError as e:
        raise HTTPException(e.status, str(e)) from e
    except Exception as e:  # noqa: BLE001 - the connector's own error
        log.warning("taking back a Teams reply failed: %s", str(e)[:300])
        raise HTTPException(502, f"Teams didn't delete it: {str(e)[:200]}. Delete it in Teams.") from e
    finally:
        client.close()
    s.commit()
    return {"undone": True, "action_id": entry.id}


# ---------------------------------------------------------------- topic and client settings


class ProjectIn(BaseModel):
    name: str
    domains: list[str] = []
    keywords: list[str] = []
    active: bool = True
    kind: str = "engagement"
    client_id: int | None = None
    description: str | None = None


class ClientIn(BaseModel):
    name: str
    domains: list[str] = []
    keywords: list[str] = []
    active: bool = True


def _clean(v: list[str]) -> list[str]:
    return sorted({x.strip().lower() for x in v if x and x.strip()})


def _topic_config(p: Project) -> dict:
    return {"id": p.id, "name": p.name, "domains": p.domains or [], "keywords": p.keywords or [], "active": p.active,
            "kind": p.kind, "client_id": p.client_id, "description": p.description, "suggested": p.suggested,
            "pin_menu": bool(p.pin_menu), "pin_home": bool(p.pin_home)}


def _suggestion_out(p: Project, names, threads: dict | None = None) -> dict:
    """With each example conversation's title and source, so the card can name them (#121), not "Example 1"."""
    sug = dict(p.suggestion or {})
    sug["example_threads"] = [{"key": k, "title": (t.title if t else None), "source": (t.source if t else None)}
                              for k in sug.get("examples") or [] for t in [(threads or {}).get(k)]]
    return {**_topic_config(p), "client": names.clients.get(p.client_id) if p.client_id else None, "suggestion": sug}


def _check_topic(body: ProjectIn, s: Session) -> None:
    if body.kind not in KINDS:
        raise HTTPException(422, f"Unknown kind: {body.kind}")
    if body.client_id is not None and not s.get(Client, body.client_id):
        raise HTTPException(404, "Client not found")


@app.get("/api/config/projects")
def list_project_config(include_suggested: bool = False, s: Session = Depends(db)):
    q = s.query(Project)
    if not include_suggested:
        q = q.filter(Project.suggested.is_(False))
    return [_topic_config(p) for p in q.order_by(Project.name).all()]


@app.post("/api/config/projects")
def create_project(body: ProjectIn, s: Session = Depends(db)):
    _check_topic(body, s)
    p = Project(name=body.name.strip(), domains=_clean(body.domains), keywords=_clean(body.keywords), active=body.active,
                kind=body.kind, client_id=body.client_id, description=(body.description or "").strip() or None)
    s.add(p)
    s.commit()
    rematch.request()  # in the background: saving doesn't wait for it (#142)
    return {"id": p.id}


@app.put("/api/config/projects/{pid}")
def update_project(pid: int, body: ProjectIn, s: Session = Depends(db)):
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Topic not found")
    _check_topic(body, s)
    p.name, p.domains, p.keywords, p.active = body.name.strip(), _clean(body.domains), _clean(body.keywords), body.active
    p.kind, p.client_id, p.description = body.kind, body.client_id, (body.description or "").strip() or None
    if p.suggested:  # editing a suggestion and saving it is a yes
        p.suggested = False
    s.commit()
    rematch.request()  # in the background: saving doesn't wait for it (#142)
    return {"id": p.id}


@app.delete("/api/config/projects/{pid}")
def delete_project(pid: int, s: Session = Depends(db)):
    p = s.get(Project, pid)
    if p:
        suggested = p.suggested
        if suggested:
            remember_rejected(s, p.name)
        s.delete(p)
        s.commit()
        if not suggested:  # a suggestion was never matched to anything, so there's nothing to redo
            rematch.request()
    return {"ok": True}


class PinIn(BaseModel):
    menu: bool | None = None
    home: bool | None = None


@app.put("/api/config/projects/{pid}/pin")
def pin_project(pid: int, body: PinIn, s: Session = Depends(db)):
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Topic not found")
    if body.menu is not None:
        p.pin_menu = body.menu
    if body.home is not None:
        p.pin_home = body.home
    s.commit()
    return _topic_config(p)


@app.get("/api/pinned")
def pinned(s: Session = Depends(db)):
    """Pinned topics: for the sidebar (names) and Today (each topic's summary)."""
    rows = s.query(Project).filter(Project.active.is_(True), Project.suggested.is_(False),
                                   or_(Project.pin_menu.is_(True), Project.pin_home.is_(True))).order_by(Project.name).all()
    now = _now()
    return {"menu": [{"id": p.id, "name": p.name, "kind": p.kind} for p in rows if p.pin_menu],
            "home": [_summary(s, p, now) for p in rows if p.pin_home]}


class AcceptIn(BaseModel):
    name: str | None = None
    kind: str | None = None


@app.post("/api/config/projects/{pid}/accept")
def accept_suggestion(pid: int, body: AcceptIn | None = None, s: Session = Depends(db)):
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Topic not found")
    if body and body.kind:
        if body.kind not in KINDS:
            raise HTTPException(422, f"Unknown kind: {body.kind}")
        p.kind = body.kind
    if body and body.name and body.name.strip():
        p.name = body.name.strip()[:200]
    p.suggested, p.active = False, True
    new_client = (p.suggestion or {}).get("new_client")
    if new_client and not p.client_id and new_client.get("name"):
        c = s.query(Client).filter(Client.name.ilike(new_client["name"])).first()
        if not c:
            c = Client(name=new_client["name"], domains=_clean(new_client.get("domains") or []), keywords=[])
            s.add(c)
            s.flush()
        p.client_id = c.id
    s.commit()
    rematch.request()  # in the background: saving doesn't wait for it (#142)
    return _topic_config(p)


@app.get("/api/config/rematch")
def rematch_status():
    """Whether conversations are still being matched again after a client or topic change."""
    return rematch.status()


class ActiveIn(BaseModel):
    active: list[int] = []
    inactive: list[int] = []


def _set_active(s: Session, model, body: ActiveIn, what: str) -> dict:
    """Make several topics (or clients) active or inactive at once, then match conversations again once (#9)."""
    if set(body.active) & set(body.inactive):
        raise HTTPException(422, f"A {what} can't be both active and inactive")
    ids = set(body.active) | set(body.inactive)
    rows = {r.id: r for r in s.query(model).filter(model.id.in_(ids)).all()} if ids else {}
    if missing := sorted(ids - set(rows)):
        raise HTTPException(404, f"{what.capitalize()} not found: {', '.join(map(str, missing))}")
    changed = 0
    for i, on in [*((i, True) for i in body.active), *((i, False) for i in body.inactive)]:
        if rows[i].active != on:
            rows[i].active = on
            changed += 1
    s.commit()
    if changed:
        rematch.request()  # once for all of them, in the background (#142)
    return {"changed": changed}


@app.post("/api/config/projects/active")
def set_projects_active(body: ActiveIn, s: Session = Depends(db)):
    return _set_active(s, Project, body, "topic")


@app.post("/api/config/clients/active")
def set_clients_active(body: ActiveIn, s: Session = Depends(db)):
    return _set_active(s, Client, body, "client")


@app.get("/api/config/clients")
def list_clients(s: Session = Depends(db)):
    return [{"id": c.id, "name": c.name, "domains": c.domains or [], "keywords": c.keywords or [], "active": c.active}
            for c in s.query(Client).order_by(Client.name).all()]


@app.post("/api/config/clients")
def create_client(body: ClientIn, s: Session = Depends(db)):
    if not body.name.strip():
        raise HTTPException(422, "Name is required")
    c = Client(name=body.name.strip(), domains=_clean(body.domains), keywords=_clean(body.keywords), active=body.active)
    s.add(c)
    s.commit()
    rematch.request()  # in the background: saving doesn't wait for it (#142)
    return {"id": c.id}


@app.put("/api/config/clients/{cid}")
def update_client(cid: int, body: ClientIn, s: Session = Depends(db)):
    c = s.get(Client, cid)
    if not c:
        raise HTTPException(404, "Client not found")
    c.name, c.domains, c.keywords, c.active = body.name.strip(), _clean(body.domains), _clean(body.keywords), body.active
    s.commit()
    rematch.request()  # in the background: saving doesn't wait for it (#142)
    return {"id": c.id}


@app.delete("/api/config/clients/{cid}")
def delete_client(cid: int, s: Session = Depends(db)):
    c = s.get(Client, cid)
    if c:
        s.delete(c)
        s.commit()
        rematch.request()  # in the background: saving doesn't wait for it (#142)
    return {"ok": True}


# ---------------------------------------------------------------- threads


@app.get("/api/threads")
def threads(
    project_id: int | None = None,
    client_id: int | None = None,
    status: str | None = None,
    source: str | None = None,
    q: str | None = None,
    days: int = 14,
    include_automated: bool = False,
    include_dismissed: bool = False,
    limit: int = 300,
    s: Session = Depends(db),
):
    limit = max(1, min(limit, 3000))
    names = _project_names(s)
    query = s.query(Thread).filter(Thread.last_ts >= _now() - timedelta(days=days))
    if not include_automated:
        query = query.filter(Thread.automated.is_(False))
    if status:
        query = query.filter(Thread.status == status)
    elif not include_dismissed:
        query = query.filter(Thread.status != "dismissed")
    if source:
        query = query.filter(Thread.source == source)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Thread.title.ilike(like), Thread.summary.ilike(like), Thread.last_sender.ilike(like)))
    query = query.order_by(Thread.last_ts.desc())
    if client_id:
        rows = _scoped_threads(query, None, client_id, limit=limit)
    elif project_id is not None:
        topic = s.get(Project, project_id) if project_id else None
        if project_id == 0:  # "Unassigned" here means no topic, whatever the client
            rows = query.filter(Thread.project_id.is_(None)).limit(limit).all()
        else:
            rows = _scoped_threads(query, topic, limit=limit) if topic else []
    else:
        rows = query.limit(limit).all()
    return threads_out(s, rows, names)


@app.get("/api/threads/{key:path}/items")
def thread_items(key: str, s: Session = Depends(db)):
    names = _project_names(s)
    t = s.get(Thread, key)
    if not t:
        raise HTTPException(404, "Conversation not found")
    items = s.query(Item).filter(Item.thread_key == key).order_by(Item.ts).all()
    return {
        "thread": threads_out(s, [t], names)[0],
        "items": [
            {
                "id": i.id,
                "source": i.source,
                "ts": _iso(i.ts),
                "sender_name": i.sender_name,
                "sender_email": i.sender_email,
                "from_me": i.from_me,
                "title": i.title,
                "body": tidy_links(i.body) if i.body else i.body,
                "web_url": fix_teams_link(i.web_url),
                "automated": i.automated,
            }
            for i in items
        ],
        "files": [file_out(f, rows) for f, rows in _thread_files(s, key)],
    }


def _thread_files(s: Session, key: str) -> list[tuple[File, list[dict]]]:
    shares = _shares(s, thread_keys=[key])
    files = {f.id: f for f in s.query(File).filter(File.id.in_(list(shares)))} if shares else {}
    return sorted(((files[fid], rows) for fid, rows in shares.items() if fid in files),
                  key=lambda x: x[1][0]["shared_at"] or "", reverse=True)


@app.get("/api/tasks")
def tasks(include_completed: bool = False, project_id: int | None = None, client_id: int | None = None,
          s: Session = Depends(db)):
    names = _project_names(s)
    if include_completed:
        q = s.query(Task)
        if project_id is not None:
            q = q.filter(Task.project_id == project_id) if project_id else q.filter(Task.project_id.is_(None))
        if client_id:
            q = q.filter(Task.client_id == client_id)
        rows = q.order_by(Task.completed_at.desc().nullsfirst()).all()
    else:
        p = s.get(Project, project_id) if project_id else None
        rows = _open_tasks(s, p, client_id)
        if project_id == 0:
            rows = [t for t in rows if t.project_id is None]
    return [task_out(t, names) for t in rows]


class ThreadPatch(BaseModel):
    project_id: int | None = None
    clear_project: bool = False
    unlock_project: bool = False
    client_id: int | None = None
    clear_client: bool = False
    unlock_client: bool = False
    status: str | None = None
    unlock_status: bool = False
    add_theme_id: int | None = None
    remove_theme_id: int | None = None
    clear_themes: bool = False


def _clear_themes(row) -> None:
    """No client or topic takes every theme off too, and keeps them off when WorkStation matches again (#6)."""
    ids = set(row.theme_ids or [])
    if not ids:
        return
    meta = dict(row.meta or {})
    mine = {k: list(v) for k, v in (meta.get("themes") or {}).items()}
    mine["remove"] = sorted(set(mine.get("remove") or []) | ids)
    mine["add"] = [x for x in mine.get("add") or [] if x not in ids]
    meta["themes"] = mine
    row.meta = meta
    row.theme_ids = []


def _toggle_theme(s: Session, row, add: int | None, remove: int | None) -> None:
    """Tag or untag a theme by hand. Remembered in meta["themes"] so WorkStation's own matching keeps it (see assign.py)."""
    if add and isinstance(row, Thread):
        clear_exclusion(s, "thread", row.key, add)
    tid = add or remove
    p = s.get(Project, tid) if tid else None
    if not p or p.kind != "theme":
        raise HTTPException(404, "Theme not found")
    meta = dict(row.meta or {})
    mine = {k: list(v) for k, v in (meta.get("themes") or {}).items()}
    keep, drop = ("add", "remove") if add else ("remove", "add")
    mine[keep] = sorted(set(mine.get(keep) or []) | {tid})
    mine[drop] = [x for x in mine.get(drop) or [] if x != tid]
    meta["themes"] = mine
    row.meta = meta
    ids = set(row.theme_ids or [])
    row.theme_ids = sorted(ids | {tid} if add else ids - {tid})


class BulkPatch(BaseModel):
    keys: list[str]
    status: str | None = None
    project_id: int | None = None
    clear_project: bool = False
    client_id: int | None = None
    clear_client: bool = False


def _set_topic(s: Session, t: Thread, project_id: int | None) -> None:
    """Choosing a topic pins it; a topic that belongs to a client brings the client too (unless you pinned one)."""
    clear_owned_client_lock(t)
    if project_id:
        clear_exclusion(s, "thread", t.key, project_id)
    t.project_id, t.project_locked = project_id, True
    p = s.get(Project, project_id) if project_id else None
    if p and p.client_id and not t.client_locked:
        t.client_id = p.client_id


def _set_client(t: Thread, client_id: int | None) -> None:
    clear_owned_client_lock(t)
    t.client_id, t.client_locked = client_id, True


def _feedback(s: Session, t: Thread, before: tuple, names) -> None:
    """What I change by hand teaches WorkStation what matters (see saw/knowledge.py)."""
    status, project_id, client_id = before
    record_feedback(s, t, "status", status, t.status)
    record_feedback(s, t, "topic", project_id, t.project_id, names)
    record_feedback(s, t, "client", client_id, t.client_id, getattr(names, "clients", {}))


def _check_status(status: str | None) -> None:
    if status is not None and status not in STATUSES - {"unknown"}:
        raise HTTPException(422, f"Unknown status: {status}")


def _set_status(t: Thread, status: str) -> None:
    """A status you choose sticks until someone else writes in the conversation."""
    t.status, t.status_locked, t.status_locked_at = status, True, _now()


@app.post("/api/threads/bulk")
def bulk_threads(body: BulkPatch, s: Session = Depends(db)):
    _check_status(body.status)
    if body.project_id is not None and not s.get(Project, body.project_id):
        raise HTTPException(404, "Topic not found")
    if body.client_id is not None and not s.get(Client, body.client_id):
        raise HTTPException(404, "Client not found")
    rows = s.query(Thread).filter(Thread.key.in_(set(body.keys))).all() if body.keys else []
    names = _project_names(s)
    for t in rows:
        before = (t.status, t.project_id, t.client_id)
        if body.status:
            _set_status(t, body.status)
        if body.clear_client:
            _set_client(t, None)
        elif body.client_id is not None:
            _set_client(t, body.client_id)
        if body.clear_project:
            t.project_id, t.project_locked = None, True
        elif body.project_id is not None:
            _set_topic(s, t, body.project_id)
        _feedback(s, t, before, names)
    s.commit()
    return {"updated": len(rows)}


@app.patch("/api/threads/{key:path}")
def patch_thread(key: str, body: ThreadPatch, s: Session = Depends(db)):
    _check_status(body.status)
    t = s.get(Thread, key)
    if not t:
        raise HTTPException(404, "Conversation not found")
    if body.client_id is not None and not s.get(Client, body.client_id):
        raise HTTPException(404, "Client not found")
    before = (t.status, t.project_id, t.client_id)
    if body.add_theme_id or body.remove_theme_id:
        _toggle_theme(s, t, body.add_theme_id, body.remove_theme_id)
        s.commit()
        return threads_out(s, [t], _project_names(s))[0]
    if body.unlock_client:
        clear_owned_client_lock(t)
        t.client_locked = False
    elif body.clear_client:
        _set_client(t, None)
    elif body.client_id is not None:
        _set_client(t, body.client_id)
    if body.unlock_project:
        t.project_locked = False
    elif body.clear_project:
        t.project_id, t.project_locked = None, True
    elif body.project_id is not None:
        _set_topic(s, t, body.project_id)
    if body.clear_themes:
        _clear_themes(t)
    if body.unlock_project or body.unlock_client:
        s.flush()
        rebuild_threads(s, {t.key})
    if body.unlock_status:
        t.status_locked, t.status_locked_at = False, None
    elif body.status:
        _set_status(t, body.status)
    if not (body.unlock_project or body.unlock_client or body.unlock_status):
        _feedback(s, t, before, _project_names(s))
    s.commit()
    return threads_out(s, [t], _project_names(s))[0]


# ---------------------------------------------------------------- files


@app.get("/api/files")
def files(project_id: int | None = None, days: int = 30, include_folders: bool = False, s: Session = Depends(db)):
    return [file_out(f) for f in _files_query(s, project_id, days, include_folders).limit(200).all()]


# ---------------------------------------------------------------- people


def _search_files(files: list[File], opened: list, names) -> list[dict]:
    """Stored files and documents I've opened in my browser, as one list: an opened document that's also a
    stored file shows once, with when I last had it open. Most recent activity first."""
    def norm(name: str | None) -> str:  # "Plan.docx" and "Plan" (a browser tab title) are the same document
        return re.sub(r"\.(docx?|xlsx?|xlsm|pptx?|pdf|loop)$", "", " ".join((name or "").lower().split()))

    out = [{**file_out(f), "project": names.get(f.project_id) if f.project_id else None, "opened_at": None,
            "opened_visits": 0} for f in files]
    by_name = {norm(r["name"]): r for r in out}
    for b in opened:
        name = b.name or b.title or b.url
        row = by_name.get(norm(name))
        if row is None:
            row = {"id": f"web:{b.id}", "source": "browser", "name": name, "web_url": b.url, "modified_at": None,
                   "modified_by": None, "is_folder": False, "project_id": b.project_id, "client_id": b.client_id,
                   "origin": "opened", "folder_path": None, "location": None, "tag_reason": None, "size": None, "shares": [],
                   "project": names.get(b.project_id) if b.project_id else None, "opened_at": None, "opened_visits": 0}
            by_name[norm(name)] = row
            out.append(row)
        row["opened_at"] = max(filter(None, [row["opened_at"], _iso(b.last_seen)]), default=None)
        row["opened_visits"] += b.visits or 0
    out.sort(key=lambda r: max(filter(None, [r["modified_at"], r["opened_at"]]), default=""), reverse=True)
    return out


@app.get("/api/search")
def search_endpoint(
    q: str = "",
    source: str | None = None,
    days: int | None = None,
    project_id: int | None = None,
    client_id: int | None = None,
    person: str | None = None,
    sort: str = "relevance",
    include_automated: bool = False,
    limit: int = 30,
    s: Session = Depends(db),
):
    started = time_mod.monotonic()
    topic = s.get(Project, project_id) if project_id else None
    theme_id = topic.id if topic and topic.kind == "theme" else None
    res = search_all(s, q[:300], source=source or None, days=days or None,
                     project_id=None if theme_id else project_id, theme_id=theme_id, client_id=client_id or None,
                     person=person or None, sort="recent" if sort == "recent" else "relevance",
                     include_automated=include_automated, limit=max(1, min(limit, 100)))
    names = _project_names(s)
    threads = res.get("threads", {})
    aside = hidden_items(s, [c["key"] for c in res["conversations"]])
    return {
        "query": q,
        "took_ms": round((time_mod.monotonic() - started) * 1000),
        "total_conversations": res["total_conversations"],
        "conversations": [{**c, "snippet": " ".join((c["snippet"] or "").split()), "thread": thread_out(threads[c["key"]], names, aside)}
                          for c in res["conversations"]],
        "meetings": [{"snippet": " ".join((m["snippet"] or "").split()), "event": event_out(m["event"], names)}
                     for m in res["meetings"]],
        "files": _search_files(res["files"], res["opened"], names),
        "notes": [{"id": n["note"].id, "title": n["note"].title, "web_url": n["note"].web_url,
                   "where": " › ".join(x for x in (n["note"].notebook, n["note"].section) if x),
                   "modified_at": _iso(n["note"].modified_at), "snippet": " ".join((n["snippet"] or "").split()),
                   "project": names.get(n["note"].project_id) if n["note"].project_id else None}
                  for n in res["notes"]],
        "people": res["people"],
        "copilot": res.get("copilot", []),
    }


PHOTO_RETRY_DAYS = 14


@app.get("/api/people/photo")
def person_photo(email: str, s: Session = Depends(db)):
    """A person's directory photo (fetched once through the proxy, then served from the local cache)."""
    from fastapi.responses import Response

    email = email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "Give an email address")
    row = s.get(PersonPhoto, email)
    stale = row and row.data is None and (_now() - _aware_dt(row.fetched_at)).days >= PHOTO_RETRY_DAYS
    if (row is None or stale) and settings.proxy_url and not settings.direct_outlook:
        data, mime = None, None
        client = m365_client(timeout=30)
        try:
            data, mime = client.rest_bytes("users", f"/codeless/v1.0/users/{email}/photo/$value")
        except Exception:
            pass  # unknown or external person: remember there's nothing
        finally:
            client.close()
        row = s.merge(PersonPhoto(email=email, mime=mime, data=data, fetched_at=_now()))
        s.commit()
    if not row or not row.data:
        raise HTTPException(404, "No photo")
    return Response(row.data, media_type=row.mime or "image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@app.get("/api/orgs/icon")
def org_icon(domain: str, s: Session = Depends(db)):
    """An organisation's icon, from its own website (saw/org_icons.py), for people without a directory photo."""
    from fastapi.responses import Response

    from saw import org_icons

    try:
        row = org_icons.icon(s, domain)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not row or not row.data:
        raise HTTPException(404, "No icon")
    # An SVG is only ever shown as an image; if it's opened on its own, it can't run anything.
    headers = {"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff",
               "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"}
    return Response(row.data, media_type=row.mime or "image/png", headers=headers)


@app.get("/api/people")
def people(days: int = 30, s: Session = Depends(db)):
    names = _project_names(s)
    me_email = ((get_state(s, "me") or {}).get("email") or "").lower()
    since = _now() - timedelta(days=days)
    rows: dict[str, dict] = {}
    inbound = s.query(Item).filter(Item.ts >= since, Item.automated.is_(False), Item.from_me.is_(False)).all()
    for i in inbound:
        e = (i.sender_email or "").lower()
        if not e or e == me_email or i.source == "recap" or bystander(i.source, i.meta):
            continue
        r = rows.setdefault(
            e,
            {"email": e, "name": i.sender_name or e, "inbound": Counter(), "outbound": Counter(), "projects": Counter(), "last_ts": i.ts, "threads": set()},
        )
        r["inbound"][i.source] += 1
        r["threads"].add(i.thread_key)
        if i.project_id:
            r["projects"][names.get(i.project_id)] += 1
        if i.ts > r["last_ts"]:
            r["last_ts"] = i.ts
    for i in s.query(Item).filter(Item.ts >= since, Item.from_me.is_(True), Item.source != "engage").all():
        for p in i.participants or []:
            e = (p.get("email") or "").lower()
            if e in rows:
                rows[e]["outbound"][i.source] += 1
    from saw.collect.people import profiles

    directory = profiles(s)
    org_values = org.effective(s, suggest=False)
    out = []
    for r in rows.values():
        total = r["inbound"] + r["outbound"]
        prof = directory.get(r["email"]) or {}
        kind, org_name = org.classify(r["email"], org_values)
        domain = r["email"].split("@")[-1]
        out.append(
            {
                "email": r["email"],
                "name": r["name"],
                "title": prof.get("jobTitle"),
                "department": prof.get("department"),
                "company": prof.get("companyName"),
                "office": prof.get("officeLocation") or prof.get("city"),
                "city": prof.get("city"),
                "country": prof.get("country"),
                # Settings → Your organisation: internal, partner or external (anyone else, clients included).
                "org": kind,
                "org_name": org_name if kind != "external" else _org(domain, names.orgs),
                "internal": kind == "internal",
                "manager": prof.get("manager"),
                "external": bool(prof.get("external")),
                "domain": domain,
                "inbound": dict(r["inbound"]),
                "outbound": dict(r["outbound"]),
                "messages": sum(r["inbound"].values()),
                "threads": len(r["threads"]),
                "preferred_channel": total.most_common(1)[0][0] if total else None,
                "projects": [n for n, _ in r["projects"].most_common(3) if n],
                "last_ts": _iso(r["last_ts"]),
            }
        )
    out.sort(key=lambda r: (-r["messages"], r["name"]))
    return out


# ---------------------------------------------------------------- work patterns


@app.get("/api/patterns")
def work_patterns(weeks: int = 4, s: Session = Depends(db)):
    from saw import patterns

    weeks = max(1, min(weeks, 26))
    out = patterns.analyse(s, weeks)
    out["previous"] = patterns.analyse(s, weeks, light=True, before=1)["kpis"]
    return out


@app.get("/api/patterns/plate")
def work_patterns_plate(weeks: int = 4, lists: str = "me", s: Session = Depends(db)):
    """Things on your plate: added, cleared and still open, day by day (saw/plate.py). lists: me | theirs | all."""
    from saw import plate

    return plate.plate(s, max(1, min(weeks, 26)), lists)


# ---------------------------------------------------------------- SPA

DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        # Always re-check the page so a rebuild shows up without a hard refresh; the hashed
        # files under /assets can still be cached.
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
