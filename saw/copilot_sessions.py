"""Copilot sessions: my Microsoft 365 Copilot Chat conversations and Cowork tasks, from the Edge extension.

The extension (1.5.0+) reads what the Copilot pages already load while a Copilot tab is open in the work Edge
profile: the Chat history list (title and times) and Cowork's task list (title, state, progress summary, project).
It never sends prompts or answers. Here they're stored (``CopilotSession``), kept after they drop off Copilot's
recent list, and matched to a client and topic on their title, summary and Cowork project, like files are.
"""

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .assign import active_clients, active_projects
from .models import CopilotSession
from .rules import match
from .text import aware, parse_dt, redact

log = logging.getLogger(__name__)

BASE = "https://copilot.cloud.microsoft"
CLASSIFIED = re.compile(r"\bSEC\s*=\s*(OFFICIAL|PROTECTED|SECRET|TOP[\s-]?SECRET)", re.I)  # as mail (config/exclusions)
AGENTS = {"researcher": "Researcher", "analyst": "Analyst"}


def _when(v) -> datetime | None:
    if v in (None, "", 0):
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, tz=timezone.utc)
    return aware(parse_dt(str(v)))


def _classified(*texts) -> bool:
    """Security-classified (SEC= markings), checked on the raw text before anything is stored."""
    return any(CLASSIFIED.search(str(t)) for t in texts if t)


def _clip(v, n: int) -> str | None:
    v = redact(str(v)).strip() if v else ""
    return v[:n] or None


def _chat(c: dict) -> dict | None:
    cid = c.get("conversationId")
    if not cid or c.get("isMessageless"):
        return None
    path = c.get("path") if isinstance(c.get("path"), str) and c["path"].startswith("/") else f"/chat/conversation/{cid}"
    agent = next((name for k, name in AGENTS.items() if f"/agents/{k}" in path), None)
    if not agent and "/chat/agent/" in path:
        agent = "Agent"
    if c.get("isScheduledPromptThread"):
        agent = "Scheduled prompt"
    return {"id": f"chat:{cid}", "kind": "chat", "title": _clip(c.get("chatName"), 300), "summary": None, "agent": agent,
            "state": None, "url": BASE + path.split("?")[0], "started_at": _when(c.get("createTimeUtc")),
            "updated_at": _when(c.get("updateTimeUtc")) or _when(c.get("createTimeUtc"))}


def _task(t: dict, projects: dict) -> dict | None:
    tid = t.get("taskId")
    if not tid:
        return None
    summary = " ".join(x for x in (_clip(t.get("progressSummary"), 1500), _clip(t.get("lastReplySummary"), 1500)) if x) or None
    project = t.get("parentName") or projects.get(t.get("parentConversationId") or "")
    return {"id": f"cowork:{tid}", "kind": "cowork", "title": _clip(t.get("title"), 300), "summary": summary,
            "agent": _clip(project, 128), "state": _clip(t.get("state") or t.get("sessionState"), 32),
            "url": f"{BASE}/cowork#/task/{tid}", "started_at": _when(t.get("createdAt")),
            "updated_at": _when(t.get("lastActivity")) or _when(t.get("createdAt"))}


def tag(s: Session, rows: list[CopilotSession]) -> None:
    """Client, topic and themes from the title, summary and Cowork project; a topic set by hand, and themes added or
    removed by hand (meta["themes"]), are kept."""
    topics, clients = active_projects(s), active_clients(s)
    for r in rows:
        m = match(topics, clients, " ".join(x for x in (r.title, r.summary, r.agent) if x), [])
        mine = (r.meta or {}).get("themes") or {}
        r.theme_ids = sorted((set(m.theme_ids) | set(mine.get("add") or [])) - set(mine.get("remove") or []))
        if not r.topic_locked:
            r.project_id, r.client_id = m.topic_id, m.client_id


def ingest(s: Session, body: dict, now: datetime | None = None) -> dict:
    """body: {"kind": "chat", "chats": [...]} or {"kind": "cowork", "tasks": [...], "projects": [...]}."""
    now = now or datetime.now(timezone.utc)
    if body.get("kind") == "chat":
        rows = [_chat(c) for c in body.get("chats") or [] if isinstance(c, dict) and not _classified(c.get("chatName"))]
    elif body.get("kind") == "cowork":
        projects = {p.get("projectId"): p.get("title") for p in body.get("projects") or [] if isinstance(p, dict)}
        rows = [_task(t, projects) for t in body.get("tasks") or [] if isinstance(t, dict)
                and not _classified(t.get("title"), t.get("progressSummary"), t.get("lastReplySummary"), t.get("parentName"))]
    else:
        raise ValueError("kind must be chat or cowork")
    rows = [r for r in rows if r]
    for r in rows:
        r["updated_at"] = r["updated_at"] or now
    have = {x.id: x for x in s.query(CopilotSession).filter(CopilotSession.id.in_([r["id"] for r in rows]))} if rows else {}
    changed, added = [], 0
    for r in rows:
        x = have.get(r["id"])
        if not x:
            x = CopilotSession(id=r["id"], meta={})
            s.add(x)
            added += 1
        before = (x.title, x.summary, x.agent)
        for k, v in r.items():
            if k != "id" and (v is not None or k in ("summary", "agent", "state")):
                setattr(x, k, v)
        x.seen_at = now
        if before != (x.title, x.summary, x.agent) or x.id not in have:
            changed.append(x)
    s.flush()
    tag(s, changed)
    return {"received": len(rows), "added": added}


def out(r: CopilotSession, names) -> dict:
    return {"id": r.id, "kind": r.kind, "title": r.title, "summary": r.summary, "agent": r.agent, "state": r.state, "url": r.url,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "project_id": r.project_id, "project": names.get(r.project_id) if r.project_id else None,
            "client_id": r.client_id, "client": names.clients.get(r.client_id) if r.client_id else None,
            "themes": [{"id": i, "name": names[i]} for i in (r.theme_ids or []) if i in names]}


def listing(s: Session, names, *, days: int = 90, kind: str | None = None, q: str | None = None,
            project_id: int | None = None, client_id: int | None = None, limit: int = 500) -> dict:
    now = datetime.now(timezone.utc)
    query = s.query(CopilotSession).filter(CopilotSession.updated_at >= now - timedelta(days=days))
    if kind:
        query = query.filter(CopilotSession.kind == kind)
    if project_id is not None:
        query = query.filter(CopilotSession.project_id == project_id if project_id else CopilotSession.project_id.is_(None))
    if client_id:
        query = query.filter(CopilotSession.client_id == client_id)
    for term in (q or "").split():
        like = f"%{term}%"
        query = query.filter(CopilotSession.title.ilike(like) | CopilotSession.summary.ilike(like) | CopilotSession.agent.ilike(like))
    rows = query.order_by(CopilotSession.updated_at.desc()).limit(limit).all()
    last = s.query(CopilotSession.seen_at).order_by(CopilotSession.seen_at.desc().nullslast()).first()
    return {"sessions": [out(r, names) for r in rows], "last_seen": last[0].isoformat() if last and last[0] else None,
            "total": s.query(CopilotSession).count()}
