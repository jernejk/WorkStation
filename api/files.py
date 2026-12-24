"""Files (everything in one place), meeting prep, and Start my day / Wrap up my day."""

import re
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saw import daybrief
from saw import prep as prep_mod
from saw.calendar_kind import is_background
from saw.config import settings
from saw.db import SessionLocal
from saw.filetags import set_manual, tag_files
from saw.topic_exclusions import allowed, clear as clear_exclusion, excluded_urls
from saw.mcp import m365_client
from saw.models import BrowsePage, Client, Event, File, FileShare, Note, Project, Thread

router = APIRouter(prefix="/api")
_prep_lock = threading.Lock()

TYPES = {
    "word": ("doc", "docx", "dotx", "rtf"),
    "excel": ("xls", "xlsx", "xlsm", "csv"),
    "powerpoint": ("ppt", "pptx", "potx"),
    "pdf": ("pdf",),
    "image": ("png", "jpg", "jpeg", "gif", "bmp", "svg"),
    "video": ("mp4", "mov", "webm"),
}
EXT_TYPE = {ext: k for k, exts in TYPES.items() for ext in exts}


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _iso(dt):
    if not dt:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def file_type(name: str | None, url: str | None = None) -> str:
    n = (name or "").lower().strip()
    m = re.search(r"\.([a-z0-9]{2,5})$", n)
    if m and m.group(1) in EXT_TYPE:
        return EXT_TYPE[m.group(1)]
    u = (url or "").lower()
    for code, kind in ((":w:", "word"), (":x:", "excel"), (":p:", "powerpoint"), (":b:", "pdf")):
        if f"/{code}/" in u:
            return kind
    if "loop.cloud.microsoft" in u or n.endswith(".loop"):
        return "loop"
    return "other"


def _norm(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").lower()).strip()


# ---------------------------------------------------------------- files


@router.get("/files")
def files(q: str = "", client_id: int | None = None, project_id: int | None = None, origin: str | None = None,
          kind: str | None = None, days: int = 365, limit: int = 300, s: Session = Depends(db)):
    """Every file WorkStation knows about, newest activity first: filed in my client folders, shared in
    conversations, found for a topic, opened in my browser, and my OneNote pages."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    topics = {p.id: p.name for p in s.query(Project.id, Project.name)}
    clients = {c.id: c.name for c in s.query(Client.id, Client.name)}
    topic_client = dict(s.query(Project.id, Project.client_id))

    shares: dict[str, list] = defaultdict(list)
    for sh, title in s.query(FileShare, Thread.title).outerjoin(Thread, Thread.key == FileShare.thread_key):
        shares[sh.file_id].append((sh, title))

    rows: dict[str, dict] = {}
    by_name: dict[str, str] = {}
    fq = s.query(File).filter(File.is_folder.is_(False))
    if project_id:
        fq = allowed(fq, File.id, project_id, "file")
    for f in fq:
        sh = sorted(shares.get(f.id, []), key=lambda x: x[0].shared_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        last_share = sh[0][0] if sh else None
        rows[f.id] = {
            "id": f.id, "name": f.name, "url": f.web_url, "type": file_type(f.name, f.web_url),
            "origins": [f.origin], "source": f.source, "folder_path": f.folder_path,
            "client_id": f.client_id or topic_client.get(f.project_id), "project_id": f.project_id,
            "modified_at": f.modified_at, "modified_by": f.modified_by,
            "shared_count": len(sh), "shared_at": last_share.shared_at if last_share else None,
            "shared_by": ("You" if last_share.from_me else last_share.shared_by) if last_share else None,
            "shared_in": sh[0][1] if sh else None, "shared_thread": last_share.thread_key if last_share else None,
            "opened_at": None, "opened_visits": 0,
            "location": f.location, "tag_reason": f.tag_reason, "topic_locked": bool(f.topic_locked), "editable": True,
        }
        by_name.setdefault(_norm(f.name), f.id)

    blocked_urls = excluded_urls(s, project_id) if project_id else set()
    for b in s.query(BrowsePage).filter(BrowsePage.kind == "doc", BrowsePage.last_seen >= since):
        if b.url in blocked_urls:
            continue
        name = b.name or b.title or b.url
        fid = by_name.get(_norm(name))
        if fid:
            r = rows[fid]
            r["opened_at"] = max(filter(None, [r["opened_at"], b.last_seen]))
            r["opened_visits"] += b.visits or 0
            if "opened" not in r["origins"]:
                r["origins"].append("opened")
            continue
        rows[f"web:{b.id}"] = {
            "id": f"web:{b.id}", "name": name, "url": b.url, "type": file_type(name, b.url), "origins": ["opened"],
            "source": "browser", "folder_path": None, "client_id": b.client_id or topic_client.get(b.project_id),
            "project_id": b.project_id, "modified_at": None, "modified_by": None, "shared_count": 0, "shared_at": None,
            "shared_by": None, "shared_in": None, "shared_thread": None, "opened_at": b.last_seen, "opened_visits": b.visits or 0,
        }

    for n in s.query(Note).filter(Note.modified_at >= since):
        rows[f"note:{n.id}"] = {
            "id": f"note:{n.id}", "name": n.title, "url": n.web_url, "type": "note", "origins": ["note"], "source": "onenote",
            "folder_path": " › ".join(x for x in (n.notebook, n.section) if x), "client_id": n.client_id or topic_client.get(n.project_id),
            "project_id": n.project_id, "modified_at": n.modified_at, "modified_by": None, "shared_count": 0,
            "shared_at": None, "shared_by": None, "shared_in": None, "shared_thread": None, "opened_at": None, "opened_visits": 0,
            "excerpt": (n.text or "")[:240],
        }

    def activity(r):
        return max((_iso(x) or "" for x in (r["modified_at"], r["shared_at"], r["opened_at"])), default="")

    out = list(rows.values())
    out = [r for r in out if activity(r) >= since.isoformat()[:10]]
    facets = {"origin": Counter(o for r in out for o in r["origins"]), "type": Counter(r["type"] for r in out)}
    if q.strip():
        words = q.lower().split()
        out = [r for r in out if all(w in " ".join(str(x or "") for x in (r["name"], r["folder_path"], r["shared_in"],
                                                                        r.get("excerpt"), r.get("location"))).lower() for w in words)]
    if client_id:
        out = [r for r in out if r["client_id"] == client_id]
    if project_id:
        out = [r for r in out if r["project_id"] == project_id]
    if origin:
        out = [r for r in out if origin in r["origins"]]
    if kind:
        out = [r for r in out if r["type"] == kind]
    out.sort(key=activity, reverse=True)
    total = len(out)
    for r in out:
        r["last_activity"] = activity(r) or None
        for k in ("modified_at", "shared_at", "opened_at"):
            r[k] = _iso(r[k])
        r["client"] = clients.get(r["client_id"])
        r["project"] = topics.get(r["project_id"])
    return {"total": total, "files": out[:limit], "facets": {k: dict(v) for k, v in facets.items()}}


class FileTopic(BaseModel):
    project_id: int | None = None
    client_id: int | None = None
    auto: bool = False  # let WorkStation decide again


@router.put("/files/{file_id:path}/topic")
def file_topic(file_id: str, body: FileTopic, s: Session = Depends(db)):
    """Set (and lock) a file's client and topic, or hand it back to WorkStation."""
    f = s.get(File, file_id)
    if not f:
        raise HTTPException(404, "File not found")
    if body.auto:
        f.topic_locked = False
        tag_files(s, [f])
    else:
        topic = s.get(Project, body.project_id) if body.project_id else None
        if body.project_id and not topic:
            raise HTTPException(404, "Topic not found")
        if body.client_id and not s.get(Client, body.client_id):
            raise HTTPException(404, "Client not found")
        if topic:
            clear_exclusion(s, "file", f.id, topic.id)
        set_manual(f, topic.id if topic else None, body.client_id or (topic.client_id if topic else None))
    s.commit()
    return {"id": f.id, "project_id": f.project_id, "client_id": f.client_id, "tag_reason": f.tag_reason,
            "topic_locked": f.topic_locked}


# ---------------------------------------------------------------- meeting prep


@router.get("/prep")
def prep_index(s: Session = Depends(db)):
    """Meetings that already have a brief: {event_id: generated_at}."""
    from saw.models import SyncState

    out = {}
    for key, value in s.query(SyncState.key, SyncState.value).filter(SyncState.key.like("prep:%")):
        if isinstance(value, dict) and value.get("event_id"):
            out[value["event_id"]] = value.get("generated_at")
    return out


@router.get("/events/{event_id:path}/prep")
def prep_get(event_id: str, s: Session = Depends(db)):
    if not s.get(Event, event_id):
        raise HTTPException(404, "Meeting not found")
    return {"prep": prep_mod.get_prep(s, event_id), "enabled": settings.llm_enabled}


@router.post("/events/{event_id:path}/prep")
def prep_make(event_id: str, s: Session = Depends(db)):
    if not settings.llm_enabled:
        raise HTTPException(409, "Meeting prep needs a model configured (SAW_LLM_*)")
    e = s.get(Event, event_id)
    if not e:
        raise HTTPException(404, "Meeting not found")
    if is_background(e):
        raise HTTPException(409, "That's a booking that runs for days, not a meeting, so there's nothing to prep")
    client = m365_client() if settings.proxy_url and not settings.direct_outlook else None
    try:
        with _prep_lock:
            out = prep_mod.prepare(s, event_id, client)
        s.commit()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"The AI model didn't answer: {e}.") from e
    finally:
        if client:
            client.close()
    return {"prep": out, "enabled": True}


# ---------------------------------------------------------------- Start my day / Wrap up my day (#122)

_day_lock = threading.Lock()


@router.get("/day/{kind}")
def day_get(kind: str, s: Session = Depends(db)):
    """Today's summary of this kind, if it's been made today."""
    if kind not in daybrief.KINDS:
        raise HTTPException(404, "Not found")
    return {"summary": daybrief.latest(s, kind), "enabled": settings.llm_enabled, **_looks_done(s, kind)}


def _looks_done(s: Session, kind: str) -> dict:
    """For Wrap up my day: how many items look done, counted now rather than when the summary was made."""
    return {"looks_done": daybrief.looks_done(s)} if kind == "wrap" else {}


@router.post("/day/{kind}")
def day_make(kind: str, s: Session = Depends(db)):
    if kind not in daybrief.KINDS:
        raise HTTPException(404, "Not found")
    with _day_lock:
        out = daybrief.make(s, kind)
    s.commit()
    return {"summary": out, "enabled": settings.llm_enabled, **_looks_done(s, kind)}
