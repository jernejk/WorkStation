"""Browser history from my work Edge profiles: the documents, sites and tools I actually spend time in.

Reads each configured profile's History database (a copy, read-only) from the Edge "User Data" folder,
mounted into the worker. Only the profiles listed in SAW_BROWSER_PROFILES are read, so personal profiles
are never touched. Visits are folded into one row per page (BrowsePage) and per site per day (BrowseDay),
matched to clients and topics, and kept for browser_retention_days. Sign-in pages and similar noise are
skipped, and query strings are dropped except what identifies a document or a search.
"""

import hashlib
import logging
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from zoneinfo import ZoneInfo

from ..assign import active_clients, active_projects
from ..config import settings
from ..models import BrowseDay, BrowsePage
from ..rules import match
from ..state import get_state, set_state
from ..text import aware, iso_z, parse_dt
from .base import Ctx

log = logging.getLogger(__name__)

EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)  # Chromium timestamps: microseconds since 1601
MAX_VISITS_PER_RUN = 20000
MAX_VISIT_SECONDS = 3600  # one long-open tab shouldn't count as a day's work
SUBFRAME = {3, 4}  # page transition types for embedded frames, not pages I opened

DOC_EXT = re.compile(r"\.(docx?|xlsx?|xlsm|pptx?|pdf|vsdx?|one|loop|txt|csv|md)$", re.I)
SHARE_LINK = re.compile(r"^/:(w|x|p|b|o|v|f|u|l|i):/", re.I)
TITLE_SUFFIX = re.compile(
    r"\s*[-|–:]\s*(Microsoft\s+)?(Word|Excel|PowerPoint|OneNote|Visio|Loop)(\s+Online|\s+for the web)?\s*$", re.I)
SEARCH_HOSTS = re.compile(r"(^|\.)(bing\.com|google\.[a-z.]+|duckduckgo\.com)$")
APP_HOSTS = {
    "outlook.office.com": "Outlook", "outlook.office365.com": "Outlook", "outlook.cloud.microsoft": "Outlook",
    "teams.microsoft.com": "Teams", "teams.cloud.microsoft": "Teams", "m365.cloud.microsoft": "Microsoft 365 Copilot",
    "copilot.cloud.microsoft": "Microsoft 365 Copilot", "portal.azure.com": "Azure portal", "ai.azure.com": "Azure AI Foundry",
    "make.powerautomate.com": "Power Automate", "make.powerapps.com": "Power Apps", "admin.powerplatform.microsoft.com":
    "Power Platform admin", "copilotstudio.microsoft.com": "Copilot Studio", "admin.microsoft.com": "Microsoft 365 admin",
    "entra.microsoft.com": "Entra admin", "intune.microsoft.com": "Intune admin", "purview.microsoft.com": "Purview",
    "security.microsoft.com": "Defender", "admin.teams.microsoft.com": "Teams admin", "github.com": "GitHub",
    "loop.cloud.microsoft": "Loop", "planner.cloud.microsoft": "Planner", "tasks.office.com": "Planner",
    "to-do.office.com": "To Do", "engage.cloud.microsoft": "Viva Engage", "web.yammer.com": "Viva Engage",
    "admin.cloud.microsoft": "Microsoft 365 admin",
    "make.powerapps.com": "Power Apps", "app.powerbi.com": "Power BI", "dev.azure.com": "Azure DevOps",
}
SIGN_IN_TITLES = re.compile(r"^(sign in to your account|sign in|redirecting|working\.\.\.)$", re.I)


def _us(dt: datetime) -> int:
    return int((dt - EPOCH).total_seconds() * 1_000_000)


def _dt(us: int) -> datetime:
    return EPOCH + timedelta(microseconds=us)


def _skip_host(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in settings.browser_skip_hosts)


def clean_title(title: str | None) -> str:
    t = (title or "").strip()
    return TITLE_SUFFIX.sub("", t).strip()


def normalise(url: str, title: str | None = None) -> dict | None:
    """What a visit was to: {key, url, domain, kind, name}. None for things not worth keeping."""
    try:
        u = urlsplit(url)
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname:
        return None
    host = u.hostname.lower()
    if _skip_host(host):
        return None
    path = u.path or "/"
    q = parse_qs(u.query)
    base = f"{u.scheme}://{host}{path}"
    name = clean_title(title)
    if SIGN_IN_TITLES.match(name) or "/_forms/" in path.lower() or "/_login/" in path.lower():
        return None

    if SEARCH_HOSTS.search(host) and path.rstrip("/") in ("/search", "/webhp", "/html", ""):
        terms = (q.get("q") or [""])[0].strip()
        if not terms:
            return None
        return {"key": f"search:{terms.lower()}", "url": url[:2000], "domain": host, "kind": "search", "name": terms[:300]}

    if host.endswith(".sharepoint.com"):
        low = path.lower()
        if low.endswith(("/doc.aspx", "/doc2.aspx", "/xlviewer.aspx", "/wopiframe.aspx", "/wopiframe2.aspx")):
            doc = (q.get("sourcedoc") or q.get("sourceDoc") or [""])[0]
            fname = (q.get("file") or [""])[0]
            if not doc and not fname:
                return None
            return {"key": f"doc:{host}:{(doc or fname).lower()}", "url": url[:2000], "domain": host, "kind": "doc",
                    "name": fname or name}
        if SHARE_LINK.match(path):
            return {"key": f"doc:{host}{path.lower()}", "url": base[:2000], "domain": host, "kind": "doc", "name": name}
        if DOC_EXT.search(path):
            return {"key": f"doc:{host}{low}", "url": base[:2000], "domain": host, "kind": "doc",
                    "name": unquote(path.rsplit("/", 1)[-1])}
        if "/_layouts/15/" in low and not low.endswith(("/onedrive.aspx", "/viewlsts.aspx")):
            return None  # settings, sign-in and service pages
        return {"key": f"site:{host}{low.rstrip('/')}", "url": base[:2000], "domain": host, "kind": "site", "name": name}

    if host == "loop.cloud.microsoft" and "/p/" in path:
        return {"key": f"doc:{host}{path}", "url": base[:2000], "domain": host, "kind": "doc", "name": name}
    if host in APP_HOSTS:
        return {"key": f"app:{host}", "url": f"{u.scheme}://{host}/", "domain": host, "kind": "app", "name": APP_HOSTS[host]}
    return {"key": f"web:{host}{path.rstrip('/').lower() or '/'}", "url": base[:2000], "domain": host, "kind": "web",
            "name": name}


def _page_id(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()


def read_history(path: Path, since_us: int, limit: int = MAX_VISITS_PER_RUN) -> list[tuple]:
    """(url, title, visit_time_us, duration_us, transition) for visits after since_us, from a copy of the DB."""
    fd, tmp = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    try:
        shutil.copyfile(path, tmp)
        db = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            return db.execute(
                "SELECT urls.url, urls.title, visits.visit_time, visits.visit_duration, visits.transition "
                "FROM visits JOIN urls ON urls.id = visits.url WHERE visits.visit_time > ? "
                "ORDER BY visits.visit_time LIMIT ?", (since_us, limit)).fetchall()
        finally:
            db.close()
    finally:
        os.remove(tmp)


def collect_browsing(ctx: Ctx) -> None:
    if not settings.browser_profiles:
        return
    last = parse_dt(get_state(ctx.s, "browse.last_run"))
    if last and ctx.now - aware(last) < timedelta(minutes=settings.browser_every_minutes):
        return
    root = Path(settings.browser_dir)
    tz = ZoneInfo(settings.timezone)
    pages: dict[str, BrowsePage] = {}
    days: dict[tuple, list[int]] = {}
    read = 0
    for profile in settings.browser_profiles:
        hist = root / profile / "History"
        if not hist.is_file():
            ctx.bump("browse_profiles_missing")
            continue
        key = f"browse.{profile}"
        wm = (get_state(ctx.s, key) or {}).get("until")
        since = int(wm) if wm else _us(ctx.now - timedelta(days=settings.browser_first_days))
        try:
            rows = read_history(hist, since)
        except (OSError, sqlite3.Error) as e:
            log.warning("reading %s history failed: %s", profile, e)
            ctx.bump("browse_profiles_failed")
            continue
        newest = since
        for url, title, vt, dur, trans in rows:
            newest = max(newest, vt)
            if (trans or 0) & 0xFF in SUBFRAME:
                continue
            n = normalise(url, title)
            if not n:
                continue
            when = _dt(vt)
            secs = min(MAX_VISIT_SECONDS, int((dur or 0) / 1_000_000))
            pid = _page_id(n["key"])
            p = pages.get(pid) or ctx.s.get(BrowsePage, pid)
            if p is None:
                p = BrowsePage(id=pid, key=n["key"][:2000], url=n["url"], domain=n["domain"][:255], kind=n["kind"],
                               first_seen=when, last_seen=when, visits=0, seconds=0)
                ctx.s.add(p)
            pages[pid] = p
            p.visits = (p.visits or 0) + 1
            p.seconds = (p.seconds or 0) + secs
            if when >= aware(p.last_seen):
                p.last_seen, p.url, p.profile = when, n["url"], profile
                if n.get("name"):
                    p.name = n["name"][:500]
                if title:
                    p.title = title[:500]
            p.matched = False
            d = days.setdefault((when.astimezone(tz).date(), n["domain"][:255]), [0, 0])
            d[0] += 1
            d[1] += secs
        set_state(ctx.s, key, {"until": str(newest)})
        ctx.bump("browse_visits", len(rows))
        read += 1
    for (day, domain), (visits, secs) in days.items():
        row = ctx.s.get(BrowseDay, (day, domain))
        if row is None:
            ctx.s.add(BrowseDay(day=day, domain=domain, visits=visits, seconds=secs))
        else:
            row.visits += visits
            row.seconds += secs
    ctx.s.flush()
    match_pages(ctx.s)
    cutoff = ctx.now - timedelta(days=settings.browser_retention_days)
    ctx.s.query(BrowsePage).filter(BrowsePage.last_seen < cutoff).delete(synchronize_session=False)
    ctx.s.query(BrowseDay).filter(BrowseDay.day < cutoff.date()).delete(synchronize_session=False)
    ctx.stats["browse_pages"] = len(pages)
    if read:  # nothing readable (e.g. the folder isn't mounted): try again next run
        set_state(ctx.s, "browse.last_run", iso_z(ctx.now))


def page_text(p: BrowsePage) -> str:
    """What to match a page on: its name and title, and the words in its address (SharePoint site names)."""
    words = re.sub(r"[/_\-.%:?=&+]+", " ", unquote(p.key.split(":", 1)[-1]))
    return "\n".join(x for x in (p.name, p.title, words) if x)


def match_pages(s, pages: list[BrowsePage] | None = None) -> int:
    """Match pages to a client and topic, by name, title and address (a client's own domain counts as its people)."""
    topics, clients = active_projects(s), active_clients(s)
    q = pages if pages is not None else s.query(BrowsePage).filter(BrowsePage.matched.is_(False), BrowsePage.kind != "app").all()
    n = 0
    for p in q:
        m = match(topics, clients, page_text(p), [f"site@{p.domain}"])
        p.client_id, p.project_id, p.matched = m.client_id, m.topic_id, True
        if not p.client_id:
            p.client_id = tenant_client(p.domain, clients)
        n += 1
    return n


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def tenant_client(host: str, clients) -> int | None:
    """A client's own SharePoint (kestrelintl.sharepoint.com is Kestrel's): the tenant name starts with
    the client's name or one of its keywords."""
    if not host.endswith(".sharepoint.com"):
        return None
    tenant = host.split(".")[0].removesuffix("-my")
    for c in clients:
        for k in [c.name] + list(c.keywords or []):
            k = _alnum(k)
            if len(k) >= 4 and tenant.startswith(k):
                return c.id
    return None
