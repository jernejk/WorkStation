"""Organisations' icons, from their own websites (#100), for People when someone has no directory photo.

Only ever the organisation's own site: https://<domain>/ (then www.<domain>), the icons its home page names
(apple-touch-icon first, as the clearest at avatar size), then /favicon.ico. Never a third-party logo service, so
nothing about who I deal with goes anywhere but to that organisation's own site, and nothing breaks if a service does.

Safe to point at any domain in my mail: HTTPS only (redirects too), and only to public addresses (a domain that
resolves to my own network is refused), with short timeouts and size caps, and only real images are kept (checked by
their first bytes, not the server's word). Cached in the org_icon table: found icons for REFRESH_DAYS, and "none" for
RETRY_DAYS so a site without one isn't asked again for a while. SAW_ORG_ICONS=false turns it off.
"""

import ipaddress
import logging
import re
import socket
import threading
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx
from sqlalchemy.orm import Session

from . import APP_VERSION
from .config import settings
from .models import OrgIcon
from .org import SECOND_LEVEL, clean_domain

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(5.0, connect=4.0)
MAX_PAGE = 512 * 1024
MAX_ICON = 256 * 1024
MAX_REDIRECTS = 4
MAX_TRIES = 6  # icon URLs tried per site
REFRESH_DAYS = 60
RETRY_DAYS = 14
HEADERS = {"User-Agent": f"WorkStation/{APP_VERSION} (organisation icon)", "Accept": "text/html,image/*;q=0.9,*/*;q=0.5"}

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def base_domain(domain: str) -> str:
    """'au.contoso.com' -> 'contoso.com'; 'mail.contoso.com.au' -> 'contoso.com.au'. The site an email domain belongs to."""
    labels = clean_domain(domain).split(".")
    keep = 3 if len(labels) >= 3 and labels[-2] in SECOND_LEVEL else 2
    return ".".join(labels[-keep:])


def _public(host: str) -> bool:
    """Every address the host resolves to is on the public internet (not this computer, my network or a reserved range)."""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        return False
    addrs = {info[4][0] for info in infos}
    return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


def _get(client: httpx.Client, url: str, limit: int) -> tuple[str, str, bytes] | None:
    """(final URL, content type, body) for an HTTPS URL on a public host, following a few HTTPS redirects; None if
    anything about it isn't right, or it's bigger than ``limit``."""
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443) or not _public(parts.hostname):
            return None
        try:
            with client.stream("GET", url) as r:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code != 200 or int(r.headers.get("content-length") or 0) > limit:
                    return None
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > limit:
                        return None
                return str(r.url), (r.headers.get("content-type") or "").split(";")[0].strip().lower(), bytes(body)
        except (httpx.HTTPError, OSError, ValueError):
            return None
    return None


class _Links(HTMLParser):
    """The icons a page's <link> tags name: (rel, href, largest size)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str, int]] = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower()
        if a.get("href") and ("icon" in rel.split() or "apple-touch-icon" in rel or "apple-touch-icon-precomposed" in rel):
            sizes = [int(x) for x in re.findall(r"(\d+)x\d+", a.get("sizes", ""))]
            self.links.append((rel, a["href"].strip(), max(sizes, default=0)))


def icon_urls(page_url: str, html: str) -> list[str]:
    """The icons worth trying for a page, best first: apple-touch-icon, then the largest other icon, then /favicon.ico."""
    parser = _Links()
    try:
        parser.feed(html)
    except Exception:  # noqa: BLE001 - a broken page still has /favicon.ico
        pass
    ranked = sorted(parser.links, key=lambda x: ("apple-touch-icon" not in x[0], -x[2], x[1].lower().endswith(".ico")))
    out = [urljoin(page_url, href) for _, href, _ in ranked if not href.lower().startswith("data:")]
    out.append(urljoin(page_url, "/favicon.ico"))
    return list(dict.fromkeys(u for u in out if u.lower().startswith("https://")))


def sniff(data: bytes) -> str | None:
    """The image type from the first bytes, or None if it isn't an image WorkStation shows."""
    if len(data) < 64:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if (head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head)) and b"<script" not in data.lower():
        return "image/svg+xml"
    return None


def fetch(domain: str, transport: httpx.BaseTransport | None = None) -> tuple[str, bytes, str] | None:
    """(mime, data, where it came from) for an organisation's icon from its own website, or None."""
    site = base_domain(domain)
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, headers=HEADERS, transport=transport) as client:
        for host in (site, f"www.{site}"):
            page = _get(client, f"https://{host}/", MAX_PAGE)
            if page is None and host == site:
                continue  # try www.
            page_url, ctype, body = page or (f"https://{host}/", "", b"")
            html = body.decode("utf-8", "replace") if "html" in ctype else ""
            for url in icon_urls(page_url, html)[:MAX_TRIES]:
                got = _get(client, url, MAX_ICON)
                if got and (mime := sniff(got[2])):
                    return mime, got[2], url
            return None
    return None


def _lock(domain: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(domain, threading.Lock())


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _fresh(row: OrgIcon | None, now: datetime) -> bool:
    if row is None:
        return False
    return now - _aware(row.fetched_at) < timedelta(days=REFRESH_DAYS if row.data else RETRY_DAYS)


def icon(s: Session, domain: str) -> OrgIcon | None:
    """The cached icon for the organisation a domain belongs to, fetched first if it's due. ValueError for a bad domain."""
    site = base_domain(domain)
    now = datetime.now(timezone.utc)
    row = s.get(OrgIcon, site)
    if _fresh(row, now) or not settings.org_icons:
        return row
    with _lock(site):
        s.expire_all()
        row = s.get(OrgIcon, site)
        if _fresh(row, now):
            return row
        try:
            got = fetch(site)
        except Exception as e:  # noqa: BLE001 - no icon is fine; initials stand in
            log.info("icon for %s: %s", site, str(e)[:200])
            got = None
        if got:
            mime, data, source = got
            row = s.merge(OrgIcon(domain=site, mime=mime, data=data, source=source, fetched_at=now))
        elif row is not None and row.data:
            row.fetched_at = now - timedelta(days=REFRESH_DAYS - RETRY_DAYS)  # keep the old one; try again in a while
        else:
            row = s.merge(OrgIcon(domain=site, mime=None, data=None, source=None, fetched_at=now))
        s.commit()
        return row
