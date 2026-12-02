"""OneNote: my work notebooks' pages, as text, for search, meeting prep and learning about me.

Every notes_every_hours: list notebooks, then sections changed in the window, then their pages. Pages
new or changed since they were last read have their content fetched (up to notes_per_run a run), turned
into plain text, and matched to a client and topic by notebook, section, title and text. Read-only.
"""

import logging
from datetime import timedelta

from ..assign import active_clients, active_projects
from ..config import settings
from ..mcp import McpError
from ..models import Note
from ..rules import match
from ..state import get_state, set_state
from ..text import aware, html_to_text, iso_z, parse_dt, redact
from .base import Ctx

log = logging.getLogger(__name__)

TEXT_LIMIT = 6000


def _values(res) -> list[dict]:
    if isinstance(res, dict):
        return res.get("value") or []
    return res if isinstance(res, list) else []


def collect_notes(ctx: Ctx) -> None:
    last = parse_dt(get_state(ctx.s, "notes.last_run"))
    if last and ctx.now - aware(last) < timedelta(hours=settings.notes_every_hours):
        return
    floor = ctx.now - timedelta(days=settings.notes_window_days)
    topics, clients = active_projects(ctx.s), active_clients(ctx.s)
    budget = settings.notes_per_run
    seen: set[str] = set()
    notebooks = ctx.client.rest("onenote", "/notebooks", {})
    for nb in notebooks if isinstance(notebooks, list) else []:
        key, nb_name = nb.get("Key"), nb.get("FileName") or "Notebook"
        if not key:
            continue
        try:
            sections = _values(ctx.client.rest("onenote", "/notebooks/notebookKey/sections", {"notebookKey": key}))
        except McpError as e:
            log.info("notebook %s: %s", nb_name, str(e)[:150])
            ctx.bump("notes_notebooks_failed")
            continue
        for sec in sections:
            changed = aware(parse_dt(sec.get("lastModifiedTime")))
            if not sec.get("pagesUrl") or (changed and changed < floor):
                continue
            try:
                pages = _values(ctx.client.rest("onenote", "/sections/Dynamic/pages",
                                                {"notebookKey": key, "sectionId": sec["pagesUrl"]}))
            except McpError as e:
                log.info("section %s: %s", sec.get("name"), str(e)[:150])
                continue
            for pg in pages:
                modified = aware(parse_dt(pg.get("lastModifiedTime")))
                if not pg.get("id") or not modified or modified < floor:
                    continue
                nid = pg["id"][:512]
                seen.add(nid)
                row = ctx.s.get(Note, nid)
                if row is None:
                    row = Note(id=nid, notebook=nb_name[:300], title="")
                    ctx.s.add(row)
                links = pg.get("links") or {}
                row.notebook, row.section = nb_name[:300], (sec.get("name") or "")[:300] or None
                row.title = (pg.get("title") or "(untitled)")[:1000]
                row.web_url = (links.get("oneNoteWebUrl") or {}).get("href") or row.web_url
                row.created_at = aware(parse_dt(pg.get("createdTime"))) or row.created_at
                row.modified_at, row.seen_at = modified, ctx.now
                if budget > 0 and (row.content_at is None or aware(row.content_at) < modified) and pg.get("contentUrl"):
                    try:
                        html = ctx.client.rest("onenote", "/pages/Dynamic/content", {
                            "notebookKey": key, "sectionId": sec["pagesUrl"], "pageId": pg["contentUrl"],
                            "preAuthenticated": "true"})
                        row.text = redact(html_to_text(html if isinstance(html, str) else ""))[:TEXT_LIMIT]
                        row.content_at = modified
                        budget -= 1
                        ctx.bump("notes_read")
                    except McpError as e:
                        log.info("page %s: %s", row.title[:60], str(e)[:150])
                m = match(topics, clients, f"{nb_name}\n{row.section or ''}\n{row.title}\n{(row.text or '')[:1500]}", [])
                row.client_id, row.project_id = m.client_id, m.topic_id
    ctx.stats["notes_seen"] = len(seen)
    ctx.s.query(Note).filter(Note.modified_at < floor).delete(synchronize_session=False)
    if budget > 0:  # otherwise carry on with the rest next run
        set_state(ctx.s, "notes.last_run", iso_z(ctx.now))
