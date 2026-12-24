"""Files related to my clients and topics, from three places:

  search   each active topic's name and keywords searched in SharePoint and OneDrive every few
           hours; documents touched in the last files_window_days are kept
  folder   my client folders in OneDrive (e.g. aaCLIENTS), laid out as "<Client> - <Topic>"
           subfolders; matched to a client and topic by folder name, kept while they exist
  shared   attachments, SharePoint/OneDrive links and Teams files in my conversations; tied to the
           conversation (FileShare), so they follow its client and topic
"""

import hashlib
import logging
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, unquote, urlsplit

from ..assign import active_clients, active_projects
from ..filetags import location_of, rejected
from ..config import settings
from ..mcp import McpError
from ..models import File, FileShare, Item, Project, TopicExclusion
from ..rules import match
from ..state import get_state, set_state
from ..text import aware, iso_z, parse_dt
from .base import Ctx

log = logging.getLogger(__name__)

SEARCHES = [("sharepoint", "findFileOrFolder"), ("onedrive", "findFileOrFolderInMyDrive")]
MAX_TERMS = 3
MIN_KEYWORD_LEN = 5
ORIGIN_RANK = {"search": 0, "shared": 1, "folder": 2}  # a stronger origin is never downgraded
MAX_FOLDER_DEPTH = 5
MAX_FOLDER_ITEMS = 3000


# ---------------------------------------------------------------- search


def collect_files(ctx: Ctx) -> None:
    last = parse_dt(get_state(ctx.s, "files.last_run"))
    if last and ctx.now - aware(last) < timedelta(hours=settings.files_every_hours):
        ctx.stats["files_skipped"] = 1
        return
    cutoff = ctx.now - timedelta(days=settings.files_window_days)
    seen: dict[str, File] = {}
    skip = rejected(ctx.s)
    for p in ctx.s.query(Project).filter(Project.active.is_(True), Project.suggested.is_(False)).all():
        for term in file_terms(p.name, p.keywords):
            for server, tool in SEARCHES:
                try:
                    res = ctx.client.call(server, tool, {"searchQuery": term})
                except Exception as e:  # one failed search shouldn't stop the rest
                    log.info("file search %s/%s failed: %s", server, term, str(e)[:160])
                    ctx.bump("files_search_errors")
                    continue
                values = res.get("value") if isinstance(res, dict) else None
                for f in values if isinstance(values, list) else []:
                    if isinstance(f, dict) and _fid(f) not in skip:
                        store_file(ctx.s, seen, f, server, p.id, cutoff, ctx.now, client_id=p.client_id)
        ctx.s.flush()
    ctx.stats["files_stored"] = len(seen)
    # Forget search results nobody has touched within the window (folder and shared files stay).
    protected = ctx.s.query(TopicExclusion.key).filter(TopicExclusion.kind == "file")
    ctx.s.query(File).filter(File.origin == "search", File.modified_at < cutoff,
                            File.id.notin_(protected), File.topic_locked.is_(False)).delete(synchronize_session=False)
    set_state(ctx.s, "files.last_run", iso_z(ctx.now))


def file_terms(name: str, keywords: list[str] | None) -> list[str]:
    """The project name plus its longer keywords; short or generic ones are too noisy."""
    terms = [name] + [k for k in (keywords or []) if isinstance(k, str) and len(k.strip()) >= MIN_KEYWORD_LEN]
    seen, out = set(), []
    for t in terms:
        t = (t or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:MAX_TERMS]


def _fid(f: dict) -> str:
    return f"{(f.get('parentReference') or {}).get('driveId') or ''}:{f.get('id')}"[:512]


def store_file(s, seen: dict, f: dict, server: str, project_id: int | None, cutoff: datetime | None, now: datetime,
               origin: str = "search", client_id: int | None = None, folder_path: str | None = None) -> File | None:
    """Upsert one driveItem. Search results older than the cutoff are skipped. Returns the row or None."""
    modified = aware(parse_dt(f.get("lastModifiedDateTime")))
    if not f.get("id") or (cutoff and (not modified or modified < cutoff)):
        return None
    fid = _fid(f)
    row = seen.get(fid) or s.get(File, fid)
    if row is None:
        row = File(id=fid, origin=origin)
        s.add(row)
    seen[fid] = row
    by = (f.get("lastModifiedBy") or {}).get("user") or {}
    created = (f.get("createdBy") or {}).get("user") or {}
    row.source = server
    row.name = f.get("name") or "(untitled)"
    row.web_url = f.get("webUrl") or row.web_url
    row.is_folder = "folder" in f
    row.modified_at = modified or row.modified_at
    row.modified_by = by.get("displayName") or row.modified_by
    row.modified_by_email = (by.get("email") or "").lower() or row.modified_by_email
    row.created_by = created.get("displayName") or row.created_by
    row.size = f.get("size") if isinstance(f.get("size"), int) else row.size
    if (where := location_of(f)) is not None:
        row.location, row.located_at = where, now
    if origin == "search" and row.found_for is None:
        row.found_for = project_id
    stronger = ORIGIN_RANK.get(origin, 0) > ORIGIN_RANK.get(row.origin or "search", 0)
    if stronger or row.origin == origin:
        row.origin = origin
        if origin == "folder":
            row.folder_path = folder_path
            row.project_id, row.client_id = project_id, client_id  # where I filed it wins
    if origin != "folder" and row.origin != "folder":
        # A document found by several topics' searches stays with the first one.
        if row.project_id is None and project_id:
            row.project_id = project_id
        if row.client_id is None and client_id:
            row.client_id = client_id
    row.seen_at = now
    return row


# ---------------------------------------------------------------- client folders


def collect_client_folders(ctx: Ctx) -> None:
    """Walk my client folders in OneDrive; each top-level "<Client> - <Topic>" folder maps to a client and topic."""
    if not settings.onedrive_client_folders:
        return
    last = parse_dt(get_state(ctx.s, "files.folders_last_run"))
    if last and ctx.now - aware(last) < timedelta(hours=settings.client_folders_every_hours):
        ctx.stats["folders_skipped"] = 1
        return
    topics, clients = active_projects(ctx.s), active_clients(ctx.s)
    seen: dict[str, File] = {}
    complete = True
    for root_name in settings.onedrive_client_folders:
        root = _find_root(ctx, root_name)
        if not root:
            log.info("client folder %s not found in OneDrive", root_name)
            ctx.bump("folders_missing")
            complete = False
            continue
        try:
            _walk(ctx, root["id"], root_name, None, 0, topics, clients, seen)
        except McpError as e:
            log.warning("walking %s failed: %s", root_name, str(e)[:200])
            complete = False
    ctx.stats["folder_files"] = len(seen)
    if complete:
        # Moved out or deleted: forget, unless it was also shared in a conversation.
        gone = ctx.s.query(File).filter(File.origin == "folder")
        if seen:
            gone = gone.filter(File.id.notin_(list(seen)))
        for f in gone:
            if ctx.s.query(FileShare).filter(FileShare.file_id == f.id).first():
                f.origin, f.folder_path = "shared", None
            elif not ctx.s.query(TopicExclusion).filter_by(kind="file", key=f.id).first():
                ctx.s.delete(f)
    set_state(ctx.s, "files.folders_last_run", iso_z(ctx.now))


def _find_root(ctx: Ctx, name: str) -> dict | None:
    cache = get_state(ctx.s, "files.folder_roots") or {}
    if cache.get(name):
        return {"id": cache[name]}
    res = ctx.client.call("onedrive", "findFileOrFolderInMyDrive", {"searchQuery": name})
    for f in (res.get("value") or []) if isinstance(res, dict) else []:
        if isinstance(f, dict) and "folder" in f and (f.get("name") or "").lower() == name.lower():
            set_state(ctx.s, "files.folder_roots", {**cache, name: f["id"]})
            return f
    return None


def _children(ctx: Ctx, folder_id: str) -> list[dict]:
    out, cursor = [], None
    for _ in range(20):
        args = {"parentFolderId": folder_id}
        if cursor:
            args["pageCursor"] = cursor
        res = ctx.client.call("onedrive", "getFolderChildrenInMyOnedrive", args)
        out += [f for f in (res.get("value") or []) if isinstance(f, dict)] if isinstance(res, dict) else []
        cursor = res.get("nextPageCursor") if isinstance(res, dict) else None
        if not cursor:
            break
    return out


def folder_match(path_parts: list[str], topics, clients):
    """'Meridian - Q7 Transformation' (plus any subfolders) -> client and topic, by the same rules as messages."""
    text = " \n".join(p.replace(" - ", " \n") for p in path_parts)
    return match(topics, clients, text, [])


def _walk(ctx: Ctx, folder_id: str, path: str, top: str | None, depth: int, topics, clients, seen: dict) -> None:
    if depth > MAX_FOLDER_DEPTH or len(seen) >= MAX_FOLDER_ITEMS:
        return
    for f in _children(ctx, folder_id):
        name = f.get("name") or ""
        if depth == 0 and any(name.lower().startswith(p.lower()) for p in settings.onedrive_skip_prefixes):
            continue
        child_path = f"{path}/{name}"
        if "folder" in f:
            _walk(ctx, f["id"], child_path, top or name, depth + 1, topics, clients, seen)
            continue
        m = folder_match([top or "", name] if top else [name], topics, clients)
        store_file(ctx.s, seen, f, "onedrive", m.topic_id, None, ctx.now, origin="folder", client_id=m.client_id,
                   folder_path=path)
        ctx.bump("folder_files_seen")
    ctx.s.flush()


# ---------------------------------------------------------------- shared in conversations

LINK_RE = re.compile(r"https://[a-z0-9-]+(?:-my)?\.sharepoint\.com/[^\s<>\"')\]]+", re.I)
SAFELINK_RE = re.compile(r"https://[a-z0-9.-]*safelinks\.protection\.outlook\.com/\?[^\s<>\"')\]]+", re.I)
SHARE_KIND = {"w": "Word document", "x": "Excel workbook", "p": "PowerPoint deck", "b": "PDF", "v": "Video",
              "f": "Folder", "fl": "Loop component", "o": "OneNote", "u": "File", "t": "Text file", "i": "Image"}
INLINE_IMAGE_RE = re.compile(r"^(image\d*|Outlook-\w+)\.(png|jpe?g|gif|bmp)$", re.I)


def links_in(text: str | None) -> list[str]:
    """SharePoint and OneDrive links in a message body, with Safe Links unwrapped."""
    if not text:
        return []
    found = []
    for m in SAFELINK_RE.finditer(text):
        target = parse_qs(urlsplit(m.group(0)).query).get("url", [""])[0]
        if LINK_RE.fullmatch(target or ""):
            found.append(target)
    found += LINK_RE.findall(text)
    out = []
    for u in found:
        u = u.rstrip(".,;:!?")
        if _is_site_root(u) or u in out:
            continue
        out.append(u)
    return out


def _is_site_root(url: str) -> bool:
    """A link to a site or a list view, not to a document."""
    path = urlsplit(url).path.rstrip("/")
    if re.match(r"^/:[a-z]+:/", path, re.I):
        return False  # sharing link
    last = unquote(path.rsplit("/", 1)[-1])
    return "." not in last or path.lower().endswith(("/allitems.aspx", "/home.aspx"))


def link_name(url: str) -> str:
    parts = urlsplit(url)
    m = re.match(r"^/:([a-z]+):/", parts.path, re.I)
    last = unquote(parts.path.rstrip("/").rsplit("/", 1)[-1])
    if "." in last and not m:
        return last
    return SHARE_KIND.get(m.group(1).lower(), "Shared file") if m else (last or "Shared file")


def _sha(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:24]


def collect_shared_files(ctx: Ctx) -> None:
    """Files that turn up in conversations: attachments, SharePoint/OneDrive links and Teams files.

    Works through messages in the order they were stored, a limited number of lookups per run.
    """
    s = ctx.s
    budget = settings.shared_files_per_run
    since = ctx.now - timedelta(days=settings.shared_files_window_days)
    # Outlook grants access to mail attachment metadata only. Leave the proxy cursor and URL cache alone.
    direct = getattr(ctx.client, "direct", False)
    cursor = "mail.attachments_until" if direct else "files.shared_until"
    wm = parse_dt(get_state(s, cursor))
    q = s.query(Item).filter(Item.ts >= since, Item.automated.is_(False), Item.source.in_(("mail", "chat")))
    if wm:
        q = q.filter(Item.created_at >= wm - timedelta(seconds=1))
    url_cache: dict = dict(get_state(s, "files.url_cache") or {})
    done_items = {i for (i,) in s.query(FileShare.item_id).distinct()}
    newest = wm
    for it in q.order_by(Item.created_at).limit(2000):
        attachments = it.source == "mail" and (it.meta or {}).get("hasAttachments")
        links = [] if direct else links_in(it.body)
        teams = [] if direct else [f for f in (it.meta or {}).get("files") or [] if isinstance(f, dict) and f.get("url")]
        cost = (1 if attachments else 0) + sum(1 for u in links + [f["url"] for f in teams] if _sha(u) not in url_cache)
        if cost and budget - cost < 0 and budget < settings.shared_files_per_run:
            break  # out of lookups for this run; carry on next time from here
        if it.id not in done_items:
            if attachments:
                _attachments(ctx, it)
                budget -= 1
            for u in links:
                budget -= _share_link(ctx, it, u, "link", None, url_cache)
            for f in teams:
                budget -= _share_link(ctx, it, f["url"], "teams", f.get("name"), url_cache)
        newest = max(filter(None, [newest, aware(it.created_at)]))
    if newest:
        set_state(s, cursor, iso_z(newest))
    if not direct:
        set_state(s, "files.url_cache", dict(list(url_cache.items())[-3000:]))
    s.flush()


def _share(ctx: Ctx, f: File, it: Item, how: str) -> None:
    if ctx.s.get(FileShare, (f.id, it.id)):
        return
    ctx.s.add(FileShare(file_id=f.id, item_id=it.id, thread_key=it.thread_key, shared_by=it.sender_name,
                        from_me=it.from_me, shared_at=it.ts, how=how))
    ctx.bump("files_shared")


def _attachments(ctx: Ctx, it: Item) -> None:
    msg_id = it.id.split(":", 1)[1]
    try:
        res = ctx.client.call("mail", "GetAttachments", {"messageId": msg_id})
    except McpError as e:
        log.info("attachments for %s failed: %s", it.id[:40], str(e)[:160])
        return
    for a in (res.get("data") or res.get("value") or []) if isinstance(res, dict) else []:
        name = a.get("name") or ""
        if not name or a.get("isInline") or INLINE_IMAGE_RE.match(name):
            continue
        if (a.get("contentType") or "").startswith("image/") and (a.get("size") or 0) < 40_000:
            continue  # signatures and logos
        fid = f"att:{_sha(msg_id + name + str(a.get('size')))}"
        f = ctx.s.get(File, fid) or File(id=fid, origin="shared")
        f.source, f.name, f.web_url, f.size = "mail", name[:500], it.web_url, a.get("size")
        f.modified_at, f.modified_by, f.modified_by_email = it.ts, it.sender_name, it.sender_email
        f.is_folder, f.seen_at = False, ctx.now
        ctx.s.merge(f)
        ctx.s.flush()
        _share(ctx, f, it, "attachment")


def _share_link(ctx: Ctx, it: Item, url: str, how: str, name: str | None, url_cache: dict) -> int:
    """Resolve a link to its file (cached), record that it was shared here. Returns lookups used."""
    key = _sha(url)
    fid = url_cache.get(key)
    used = 0
    if fid is None:
        used = 1
        try:
            meta = ctx.client.call("sharepoint", "getFileOrFolderMetadataByUrl", {"fileOrFolderUrl": url})
            meta = meta.get("value", meta) if isinstance(meta, dict) else {}
        except McpError:
            meta = {}
        if isinstance(meta, dict) and meta.get("id"):
            server = "onedrive" if "-my.sharepoint.com" in url.lower() else "sharepoint"
            row = store_file(ctx.s, {}, meta, server, None, None, ctx.now, origin="shared")
            if row and row.located_at is None:
                row.located_at = ctx.now
            fid = row.id if row else None
        if not fid:
            # Couldn't look it up (no access, a Loop component, a page): keep the link itself.
            fid = f"link:{key}"
            f = ctx.s.get(File, fid) or File(id=fid, origin="shared")
            f.source, f.web_url, f.name = "link", url, (name or link_name(url))[:500]
            f.modified_at, f.is_folder, f.seen_at = f.modified_at or it.ts, False, ctx.now
            ctx.s.merge(f)
        ctx.s.flush()
        url_cache[key] = fid
    f = ctx.s.get(File, fid)
    if f:
        _share(ctx, f, it, how)
    return used
