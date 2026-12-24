"""Mail collector: every folder (Inbox, Sent, Deleted Items...) via /me/messages."""

import logging
import re
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..config import settings
from ..mcp import McpError
from ..models import Item
from ..state import get_state, set_state
from ..text import clean_subject, html_to_text, iso_z, parse_dt, redact, strip_quoted
from .base import Ctx

log = logging.getLogger(__name__)

META_MIN = "id,subject,from,receivedDateTime,conversationId,webLink,importance,hasAttachments,isRead"
META = META_MIN + ",toRecipients,ccRecipients"
# uniqueBody = only the new text in a reply, which keeps pages small. The Work IQ
# Mail tool caps each response at 51,200 bytes, so pages shrink when they overflow.
SELECT = META + ",uniqueBody"
PAGE = 10
BODY_LIMIT = 6000


def _addr(x: dict | None) -> dict:
    e = (x or {}).get("emailAddress") or {}
    return {"name": e.get("name"), "email": (e.get("address") or "").lower()}


def _rewrite(args: dict, select: str, top: int) -> dict:
    """Same page (same filter/skip), different $select and $top."""
    if "queryParameters" in args:
        q = re.sub(r"\$select=[^&]*", f"$select={select}", args["queryParameters"])
        q = re.sub(r"\$top=\d+", f"$top={top}", q)
        return {**args, "queryParameters": q}
    parts = urlsplit(args["nextLink"])
    q = [
        (k, select if k == "$select" else str(top) if k == "$top" else v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return {**args, "nextLink": urlunsplit(parts._replace(query=urlencode(q, safe="$,/:'")))}


def _too_big(e: McpError) -> bool:
    return "exceeds the maximum allowed size" in str(e)


def _server_filter(ctx: Ctx) -> str:
    """Subject prefixes that are dropped anyway are excluded at the source, saving pages."""
    clauses = []
    for prefix in ctx.excl.server_subject_prefixes:
        clauses.append(f" and not startswith(subject,'{prefix.replace(chr(39), chr(39) * 2)}')")
    return "".join(clauses)


def _page(ctx: Ctx, args: dict) -> dict:
    if getattr(ctx.client, "direct", False):
        # Graph has no connector size cap. Keep its opaque continuation URL byte for byte.
        return ctx.client.call("mail", "SearchMessagesQueryParameters", args)
    for top in (PAGE, 5, 2, 1):
        try:
            return ctx.client.call("mail", "SearchMessagesQueryParameters", _rewrite(args, SELECT, top))
        except McpError as e:
            if not _too_big(e):
                raise
            ctx.bump("mail_page_shrinks")
    # A single message is still too big (huge body or recipient list): metadata only.
    for select in (META, META_MIN):
        try:
            res = ctx.client.call("mail", "SearchMessagesQueryParameters", _rewrite(args, select, 1))
        except McpError as e:
            if not _too_big(e):
                raise
            continue
        for m in res.get("value", []):
            m["_needs_body"] = True
            m["_broadcast"] = select == META_MIN
        return res
    raise McpError("mail page too large even as minimal metadata")


def _fetch_body(ctx: Ctx, msg_id: str) -> str:
    try:
        r = ctx.client.call("mail", "GetMessage", {"id": msg_id})
    except McpError as e:
        log.info("GetMessage failed: %s", str(e)[:200])
        return ""
    data = r.get("data", r) if isinstance(r, dict) else {}
    body = data.get("body") or ""
    if isinstance(body, str):
        return strip_quoted(html_to_text(body) if "<" in body[:200] else body)
    content = body.get("content") or data.get("bodyPreview") or ""
    if (body.get("contentType") or "").lower() == "html":
        content = html_to_text(content)
    return strip_quoted(content)


def sweep_mail(ctx: Ctx, since, until=None, max_pages: int | None = None) -> tuple[object, int, bool]:
    """Store every message received in [since, until). Returns (newest seen, pages, complete)."""
    newest = since
    window = f"receivedDateTime ge {iso_z(since)}" + (f" and receivedDateTime lt {iso_z(until)}" if until else "")
    args = {
        "queryParameters": f"?$select={SELECT}&$filter={window}{_server_filter(ctx)}&$top={PAGE}",
        "preferTextBody": True,
    }
    limit = max_pages or settings.mail_max_pages
    pages = 0
    while True:
        res = _page(ctx, args)
        for m in res.get("value", []):
            ts = parse_dt(m.get("receivedDateTime"))
            if ts and ts > newest:
                newest = ts
            _store(ctx, m, ts)
        pages += 1
        nxt = res.get("@odata.nextLink")
        if not nxt:
            return newest, pages, True
        if pages >= limit:
            return newest, pages, False
        args = {"nextLink": nxt, "preferTextBody": True}
        ctx.s.flush()


def collect_mail(ctx: Ctx) -> None:
    wm = parse_dt(get_state(ctx.s, "mail.watermark"))
    since = (wm - timedelta(minutes=10)) if wm else ctx.backfill_start
    newest, pages, complete = sweep_mail(ctx, since)
    # Results are unordered, so only advance the watermark after a complete sweep.
    if complete:
        set_state(ctx.s, "mail.watermark", iso_z(max(newest, wm or newest)))
    ctx.stats["mail_pages"] = pages


def _store(ctx: Ctx, m: dict, ts) -> None:
    if not ts:
        return
    sender = _addr(m.get("from"))
    people = [_addr(x) for x in (m.get("toRecipients") or []) + (m.get("ccRecipients") or [])]
    participants = [sender] + people
    subject = m.get("subject") or ""
    ub = m.get("uniqueBody") or {}
    raw_body = ub.get("content") or ""
    if (ub.get("contentType") or "").lower() == "html":
        raw_body = html_to_text(raw_body)

    # Decide on drop/automated from metadata first, so we don't fetch bodies we'll discard.
    reason = ctx.excl.drop_reason(subject, raw_body, participants, sender["email"], ctx.me.email)
    broadcast = bool(m.get("_broadcast"))  # recipient list too big to even list: a mass mailing
    if not reason and m.get("_needs_body") and not broadcast and not ctx.excl.is_automated(sender["email"], subject):
        raw_body = _fetch_body(ctx, m["id"])
        reason = ctx.excl.drop_reason(subject, raw_body, participants, sender["email"], ctx.me.email)
    item_id = f"mail:{m['id']}"
    if reason:
        ctx.bump(f"mail_dropped_{reason.replace(' ', '_')}")
        existing = ctx.s.get(Item, item_id)
        if existing:
            ctx.s.delete(existing)
        return

    automated = broadcast or ctx.excl.is_automated(sender["email"], subject)
    from_me = ctx.me.is_me(sender["email"], sender["name"])
    body = None if automated else redact(strip_quoted(raw_body))[:BODY_LIMIT]
    thread_key = f"mail:{m.get('conversationId') or m['id']}"

    item = ctx.s.get(Item, item_id) or Item(id=item_id)
    item.source = "mail"
    item.thread_key = thread_key
    item.title = clean_subject(subject)
    item.sender_name = ctx.me.name if from_me else sender["name"]
    item.sender_email = ctx.me.email if from_me else sender["email"]
    item.from_me = from_me
    item.participants = [p for p in participants if p.get("email")][:40]
    item.ts = ts
    item.body = body
    item.web_url = m.get("webLink")
    item.meta = {
        "importance": m.get("importance"),
        "hasAttachments": m.get("hasAttachments"),
        "isRead": m.get("isRead"),
    }
    item.automated = automated
    ctx.s.merge(item)
    ctx.touched.add(thread_key)
    ctx.bump("mail_automated" if automated else "mail_stored")
