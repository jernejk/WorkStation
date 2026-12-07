"""Which client and topic a file belongs to, checked against the file itself.

A topic search in SharePoint matches on content and loosely on words (a search for "Department of
Transport - Copilot" brings back any Copilot deck), so what a search found is only a lead. Each file is
tagged from, in order:

  manual        I set it on the Files page (kept until I let WorkStation decide again)
  folder        it's in one of my client folders ("<Client> - <Topic>")
  name          its name mentions a client or topic
  location      where it lives does ("ClientWork/.../Meridian/Q7 Transformation/03. Deliverables")
  conversation  the conversations it was shared in (most of them)
  name/location failing all of those, a theme its name or location mentions (e.g. Agent 365)

A search result with none of these is dropped and not stored again. Where a file lives is looked up once
(a few dozen a run) for SharePoint and OneDrive documents.
"""

import logging
from collections import Counter
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

from sqlalchemy.orm import Session

from .assign import active_clients, active_projects
from .mcp import McpError
from .models import File, FileShare, Thread
from .rules import match
from .state import get_state, set_state

log = logging.getLogger(__name__)

LOCATE_PER_RUN = 60
REJECTED_KEY = "files.rejected"
MAX_REJECTED = 3000


def location_of(meta: dict) -> str | None:
    """'ClientWork/Advisory/02_CLIENTS/Meridian/Q7 Transformation' from a driveItem."""
    parent = meta.get("parentReference") or {}
    path = parent.get("path") or ""
    if "root:" not in path:
        return None
    folders = unquote(path.split("root:", 1)[1]).strip("/")
    site_url = (parent.get("sharepointIds") or {}).get("siteUrl") or meta.get("webUrl") or ""
    parts = [p for p in urlsplit(site_url).path.split("/") if p]
    if len(parts) >= 2 and parts[0] in ("sites", "teams"):
        site = parts[1]
    elif len(parts) >= 2 and parts[0] == "personal":
        site = "OneDrive"
    else:
        site = parts[0] if parts else ""
    return "/".join(p for p in (site, folders) if p)


def _lines(text: str) -> str:
    return " \n".join(p.replace(" - ", " \n").replace("_", " ") for p in text.split("/") if p)


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name[-6:] else name


def rejected(s: Session) -> set[str]:
    return set(get_state(s, REJECTED_KEY) or [])


def locate(ctx, budget: int = LOCATE_PER_RUN) -> int:
    """Look up where SharePoint and OneDrive documents live (once each)."""
    todo = (ctx.s.query(File).filter(File.located_at.is_(None), File.source.in_(("sharepoint", "onedrive")),
                                     File.origin != "folder", File.is_folder.is_(False))
            .order_by(File.modified_at.desc()).limit(budget).all())
    for f in todo:
        drive, _, item = f.id.partition(":")
        meta = {}
        if drive and item:
            try:
                res = ctx.client.call("sharepoint", "getFileOrFolderMetadata", {"fileOrFolderId": item, "documentLibraryId": drive})
                meta = res.get("value", res) if isinstance(res, dict) else {}
            except McpError as e:
                log.info("locating %s failed: %s", f.name[:60], str(e)[:160])
                ctx.bump("files_locate_errors")
        f.location = location_of(meta) if isinstance(meta, dict) else None
        f.located_at = ctx.now
        ctx.bump("files_located")
    return len(todo)


def tag_file(f: File, topics, clients, votes: Counter | None, topic_client: dict) -> None:
    """Set f.project_id, f.client_id and f.tag_reason (see the module docstring)."""
    if f.topic_locked:
        f.tag_reason = "manual"
        return
    if f.origin == "folder":
        parts = (f.folder_path or "").split("/")[1:2] + [f.name]  # the top folder under the root, and the file
        m = match(topics, clients, " \n".join(p.replace(" - ", " \n") for p in parts), [])
        f.project_id, f.client_id, f.tag_reason = m.topic_id, m.client_id, "folder"
        return
    by_name = match(topics, clients, _lines(_stem(f.name or "")), [])
    m, reason = by_name, "name"
    if not (m.topic_id or m.client_id) and f.location:
        m, reason = match(topics, clients, _lines(f"{f.location}/{_stem(f.name or '')}"), []), "location"
        if not (m.topic_id or m.client_id) and by_name.theme_ids:
            m, reason = by_name, "name"
    conv = votes.most_common(1)[0][0] if votes else None
    if m.topic_id:
        f.project_id, f.client_id, f.tag_reason = m.topic_id, m.client_id or topic_client.get(m.topic_id), reason
    elif m.client_id:
        # The client from the file; the topic from its conversations if they're about that client.
        topic = conv[0] if conv and topic_client.get(conv[0]) == m.client_id else None
        f.project_id, f.client_id, f.tag_reason = topic, m.client_id, reason
    elif conv:
        f.project_id, f.client_id, f.tag_reason = conv[0], conv[1] or topic_client.get(conv[0]), "conversation"
    elif m.theme_ids:
        # Only a theme (e.g. Agent 365): file it there, preferring the theme whose search found it.
        theme = f.found_for if f.found_for in m.theme_ids else m.theme_ids[0]
        f.project_id, f.client_id, f.tag_reason = theme, None, reason
    else:
        f.project_id, f.client_id, f.tag_reason = None, None, None


def with_names(rows) -> list:
    """Clients and topics with their own name as a keyword too: a folder called "Department of Transport"
    or a file called "Meridian Q7 Transformation plan" counts even when the keywords don't say so."""
    out = []
    for r in rows:
        kws = list(r.keywords or [])
        if r.name and r.name.lower() not in {k.lower() for k in kws}:
            kws.append(r.name)
        out.append(SimpleNamespace(id=r.id, name=r.name, kind=getattr(r, "kind", None), client_id=getattr(r, "client_id", None),
                                   domains=list(r.domains or []), keywords=kws))
    return out


def share_votes(s: Session) -> dict[str, Counter]:
    """For each shared file: how often each (topic, client) came up in the conversations it was shared in."""
    out: dict[str, Counter] = {}
    q = (s.query(FileShare.file_id, Thread.project_id, Thread.client_id)
         .join(Thread, Thread.key == FileShare.thread_key))
    for fid, pid, cid in q:
        if pid or cid:
            out.setdefault(fid, Counter())[(pid, cid)] += 1
    return out


def tag_files(s: Session, files: list[File] | None = None, *, prune: bool = True) -> dict:
    """Re-tag files (all of them by default) and drop search results that turned out to be unrelated."""
    topics, clients = with_names(active_projects(s)), with_names(active_clients(s))
    topic_client = {t.id: t.client_id for t in topics}
    votes = share_votes(s)
    from .topic_exclusions import exclusions

    removed = exclusions(s, "file")
    rows = files if files is not None else s.query(File).filter(File.is_folder.is_(False)).all()
    dropped = []
    for f in rows:
        blocked = removed.get(f.id, set())
        previous_client = f.client_id
        eligible = [t for t in topics if t.id not in blocked and
                    (not previous_client or t.client_id in (None, previous_client))] if blocked else topics
        file_votes = votes.get(f.id)
        if blocked and file_votes:
            eligible_votes = Counter({pair: n for pair, n in file_votes.items() if pair[0] not in blocked})
            if not eligible_votes:
                for (_, cid), n in file_votes.items():
                    if cid:
                        eligible_votes[(None, cid)] += n
            file_votes = eligible_votes
        tag_file(f, eligible, clients, file_votes, topic_client)
        if blocked:
            f.client_id = previous_client
        if f.project_id in blocked:
            f.project_id = None
        if prune and not blocked and not f.topic_locked and f.origin == "search" and f.located_at and not (f.project_id or f.client_id):
            if f.id in votes or s.query(FileShare).filter(FileShare.file_id == f.id).first():
                f.origin = "shared"
            else:
                dropped.append(f.id)
                s.delete(f)
    if dropped:
        set_state(s, REJECTED_KEY, (list(get_state(s, REJECTED_KEY) or []) + dropped)[-MAX_REJECTED:])
    s.flush()
    return {"files_tagged": len(rows), "files_dropped": len(dropped)}


def collect_file_tags(ctx) -> None:
    """Pipeline step: locate a batch of documents, then re-tag everything."""
    locate(ctx)
    ctx.stats.update(tag_files(ctx.s))


def set_manual(f: File, project_id: int | None, client_id: int | None) -> None:
    f.project_id, f.client_id, f.topic_locked, f.tag_reason = project_id, client_id, True, "manual"
