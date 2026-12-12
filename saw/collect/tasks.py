"""Tasks: Planner tasks assigned to me and Microsoft To Do tasks (including flagged emails).

Read through the proxy's read-only Planner and To Do (Business) connectors, every
tasks_every_minutes. Each task is matched to a client and topic like any message, on its title,
notes and plan or list name.
"""

import logging
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

from ..assign import active_clients, active_projects
from ..config import settings
from ..mcp import McpError
from ..models import Task
from ..rules import match
from ..state import get_state, set_state
from ..text import aware, html_to_text, iso_z, parse_dt
from .base import Ctx

log = logging.getLogger(__name__)

KEEP_COMPLETED = timedelta(days=30)
MAX_PAGES = 100  # per list, including the first page


def _planner_priority(p) -> str:
    try:
        p = int(p)
    except (TypeError, ValueError):
        return "normal"
    return "urgent" if p <= 1 else "important" if p <= 4 else "normal" if p <= 7 else "low"


def _todo_due(d) -> datetime | None:
    if not isinstance(d, dict) or not d.get("dateTime"):
        return None
    dt = parse_dt(d["dateTime"][:19] + "Z")  # To Do sends UTC date-times without an offset
    return aware(dt) if dt else None


def collect_tasks(ctx: Ctx) -> None:
    last = parse_dt(get_state(ctx.s, "tasks.last_run"))
    if last and ctx.now - aware(last) < timedelta(minutes=settings.tasks_every_minutes):
        ctx.stats["tasks_skipped"] = 1
        return
    topics, clients = active_projects(ctx.s), active_clients(ctx.s)
    domain = (ctx.me.email.split("@")[-1] if "@" in ctx.me.email else "")
    complete = True
    for name, label, fn in (("planner", "Planner", _planner), ("todo", "To Do", _todo)):
        try:
            # A malformed row or failed description can arrive after earlier tasks were written.
            # Roll back just this connector and still collect the other one.
            with ctx.s.begin_nested():
                fn(ctx, topics, clients, domain)
        except Exception as e:
            complete = False
            ctx.failures[label] = str(e)[:300] or "Task list unavailable"
            log.exception("%s tasks failed", name)
            ctx.bump(f"tasks_{name}_failed")
    if complete:  # retry missed sources next run without expiring any cached tasks
        ctx.s.query(Task).filter(Task.status == "completed", Task.completed_at < ctx.now - KEEP_COMPLETED).delete(
            synchronize_session=False)
        set_state(ctx.s, "tasks.last_run", iso_z(ctx.now))


def _assign(t: Task, topics, clients) -> None:
    m = match(topics, clients, f"{t.title}\n{t.container or ''}\n{(t.notes or '')[:2000]}", [])
    t.project_id, t.client_id = m.topic_id, m.client_id


def _pages(ctx: Ctx, server: str, path: str, queries: dict | None = None) -> list[dict]:
    """Collect a whole list before treating an absent task as completed or unassigned."""
    rows = []
    seen = set()
    for _ in range(MAX_PAGES):
        # Compare the actual query sent to this fixed path. Fragments and parameter order don't change it.
        query = tuple(sorted((queries or {}).items()))
        if query in seen:
            raise McpError("The connector repeated a page.")
        seen.add(query)
        body = ctx.client.rest(server, path, queries) if queries else ctx.client.rest(server, path)
        page = body.get("value") if isinstance(body, dict) and body.get("error") is None else body
        if not isinstance(page, list) or not all(isinstance(row, dict) and row.get("id") for row in page):
            raise McpError("The connector did not return a readable list.")
        rows.extend(page)
        link = body.get("@odata.nextLink") if isinstance(body, dict) else None
        if link is None:
            return rows
        # The connector takes a fixed relative path and a separate query. Keep the continuation's query intact.
        if not isinstance(link, str):
            raise McpError("The connector returned an invalid next page.")
        try:
            queries = dict(parse_qsl(urlsplit(link).query, keep_blank_values=True, strict_parsing=True))
        except ValueError as exc:
            raise McpError("The next page could not be read.") from exc
        if not queries:
            raise McpError("The next page has no query.")
    raise McpError(f"The list was still incomplete after {MAX_PAGES} pages.")


def _planner(ctx: Ctx, topics, clients, domain: str) -> None:
    tasks = _pages(ctx, "planner", "/v1.0/me/planner/tasks")
    plans = {p["id"]: p.get("title") or "Planner" for p in _pages(ctx, "planner", "/v1.0/me/planner/plans")}
    seen = set()
    for p in tasks:
        tid = f"planner:{p['id']}"
        seen.add(tid)
        t = ctx.s.get(Task, tid) or Task(id=tid, source="planner")
        pct = int(p.get("percentComplete") or 0)
        was_open = t.status != "completed"
        t.title = (p.get("title") or "(untitled)")[:1000]
        t.container_id = p.get("planId")
        t.container = plans.get(p.get("planId")) or t.container or "Planner"
        t.percent_complete = pct
        t.status = "completed" if pct >= 100 else "in_progress" if pct > 0 else "open"
        t.priority = _planner_priority(p.get("priority"))
        t.due_at = aware(parse_dt(p.get("dueDateTime")))
        t.created_at = aware(parse_dt(p.get("createdDateTime")))
        t.completed_at = aware(parse_dt(p.get("completedDateTime")))
        t.web_url = f"https://tasks.office.com/{domain}/Home/Task/{p['id']}" if domain else None
        # Descriptions only for open tasks, and only once (or when the task reopens).
        if t.status != "completed" and p.get("hasDescription") and (t.notes is None or not was_open):
            d = ctx.client.rest("planner", f"/v1.0/planner/tasks/{p['id']}/details")
            if not isinstance(d, dict) or d.get("error") is not None or not isinstance(d.get("description"), str):
                raise McpError("The task description could not be read.")
            t.notes = d["description"][:4000]
        t.seen_at = ctx.now
        _assign(t, topics, clients)
        ctx.s.merge(t)
    ctx.stats["tasks_planner"] = len(seen)
    # No longer assigned to me.
    q = ctx.s.query(Task).filter(Task.source == "planner")
    if seen:
        q = q.filter(Task.id.notin_(seen))
    for t in q:
        ctx.s.delete(t)


def _todo(ctx: Ctx, topics, clients, domain: str) -> None:
    lists = _pages(ctx, "todo", "/lists")
    query = {"$filter": "status ne 'completed'", "$top": "200"}
    # Stage all lists first. A failure in the final list must also leave earlier lists unchanged.
    batches = [(lst, _pages(ctx, "todo", f"/lists/{lst['id']}/tasks", query)) for lst in lists]
    seen = set()
    for lst, rows in batches:
        flagged = lst.get("wellknownListName") == "flaggedEmails"
        for r in rows:
            tid = f"todo:{r['id']}"
            seen.add(tid)
            t = ctx.s.get(Task, tid) or Task(id=tid, source="todo")
            body = r.get("body") or {}
            notes = body.get("content") or ""
            if (body.get("contentType") or "").lower() == "html":
                notes = html_to_text(notes)
            t.title = (r.get("title") or "(untitled)")[:1000]
            t.container_id = lst["id"]
            t.container = "Flagged email" if flagged else (lst.get("displayName") or "To Do")
            t.flagged_email = flagged
            t.notes = notes.strip()[:4000] or None
            t.status = "in_progress" if r.get("status") == "inProgress" else "open"
            t.percent_complete = 50 if t.status == "in_progress" else 0
            imp = (r.get("importance") or "normal").lower()
            t.priority = "important" if imp == "high" else "low" if imp == "low" else "normal"
            t.due_at = _todo_due(r.get("dueDateTime"))
            t.created_at = aware(parse_dt(r.get("createdDateTime")))
            t.completed_at = None
            t.web_url = f"https://to-do.office.com/tasks/id/{r['id']}/details"
            t.seen_at = ctx.now
            _assign(t, topics, clients)
            ctx.s.merge(t)
    ctx.stats["tasks_todo"] = len(seen)
    # Only open To Do tasks are fetched, so anything missing was completed (or deleted).
    gone = ctx.s.query(Task).filter(Task.source == "todo", Task.status != "completed")
    if seen:
        gone = gone.filter(Task.id.notin_(seen))
    for t in gone:
        t.status, t.completed_at, t.percent_complete = "completed", ctx.now, 100
