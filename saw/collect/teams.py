"""Teams chats collector: 1:1, group and meeting chats with new messages."""

import logging
from datetime import timedelta
from time import sleep

from ..config import settings
from ..mcp import McpError, McpProxyHttpError
from ..models import ChatMember, Item
from ..state import get_state, set_state
from ..text import html_to_text, iso_z, parse_dt, redact, teams_message_url
from .base import Ctx

log = logging.getLogger(__name__)

BODY_LIMIT = 4000


def collect_teams(ctx: Ctx) -> None:
    try:
        res = ctx.client.call("teams", "ListChats", {})
    except McpProxyHttpError as e:
        if e.status_code != 504:
            raise
        # A slow synchronous proxy run can outlive the front door's response window,
        # even if the Teams action succeeds. Retry only this read, before any chat
        # is stored or its watermark advanced. A second failure still marks the run partial.
        ctx.bump("teams_list_retries")
        log.info("Teams chat listing timed out at the proxy; retrying once")
        sleep(5)
        res = ctx.client.call("teams", "ListChats", {})
    chats = res.get("chats", [])
    ctx.stats["chats_listed"] = len(chats)
    for c in chats:
        chat_id = c.get("id")
        last = parse_dt((c.get("lastMessagePreview") or {}).get("createdDateTime"))
        if not chat_id or not last:
            continue
        key = f"chat.{chat_id}"
        wm = parse_dt((get_state(ctx.s, key) or {}).get("watermark"))
        floor = wm or ctx.backfill_start
        if last <= floor:
            continue
        try:
            members = _members(ctx, chat_id)
            newest = _messages(ctx, chat_id, c.get("topic") or "", floor, members)
            set_state(ctx.s, key, {"watermark": iso_z(max(newest, floor))})
            ctx.bump("chats_updated")
        except McpError as e:
            log.warning("chat %s failed: %s", chat_id[:40], e)
            ctx.bump("chats_failed")
        ctx.s.flush()


def _members(ctx: Ctx, chat_id: str) -> dict[str, ChatMember]:
    rows = ctx.s.query(ChatMember).filter(ChatMember.chat_id == chat_id).all()
    if rows:
        return {r.user_id: r for r in rows}
    res = ctx.client.call("teams", "ListChatMembers", {"chatId": chat_id})
    out = {}
    for m in res.get("members", []):
        uid = m.get("userId") or m.get("id")
        if not uid:
            continue
        row = ChatMember(chat_id=chat_id, user_id=uid, name=m.get("displayName"), email=(m.get("email") or "").lower() or None)
        ctx.s.merge(row)
        out[uid] = row
    return out


def _files(m: dict) -> list[dict]:
    """Files attached to a Teams message (they're links to SharePoint or OneDrive)."""
    return [
        {"name": (a.get("name") or "")[:300], "url": a["contentUrl"]}
        for a in m.get("attachments") or []
        if isinstance(a, dict) and a.get("contentType") == "reference" and a.get("contentUrl")
    ][:10]


def _title(ctx: Ctx, topic: str, members: dict[str, ChatMember]) -> str:
    if topic:
        return topic
    others = [m.name for uid, m in members.items() if not ctx.me.is_me(m.email, user_id=uid) and m.name]
    if not others:
        return "Chat"
    if len(others) <= 3:
        return ", ".join(others)
    return f"{', '.join(others[:3])} +{len(others) - 3}"


def _messages(ctx: Ctx, chat_id: str, topic: str, floor, members, max_pages: int | None = None) -> object:
    thread_key = f"chat:{chat_id}"
    participants = [{"name": m.name, "email": m.email} for m in members.values() if m.email][:40]
    newest = floor
    # Same rules as mail: personal contacts, excluded domains and addresses are never collected.
    if ctx.excl.drop_reason("", "", participants, "", ctx.me.email):
        ctx.bump("chats_excluded")
        return newest
    title = _title(ctx, topic, members)
    # Attachments too, so files shared in chats can be picked up (see collect/files.py).
    args = {"chatId": chat_id, "top": 50, "include": "attachments"}
    for _ in range(max_pages or settings.chat_max_pages):
        res = ctx.client.call("teams", "ListChatMessages", args)
        msgs = res.get("messages", [])
        reached_floor = False
        for m in msgs:
            ts = parse_dt(m.get("createdDateTime"))
            if not ts or ts <= floor:
                reached_floor = True
                continue
            sender = m.get("from") or {}
            if not sender.get("id"):
                continue  # system events (member added, call started...)
            text = html_to_text((m.get("body") or {}).get("content"))
            if not text and not _files(m):
                continue
            uid = sender.get("id")
            member = members.get(uid)
            from_me = ctx.me.is_me(member.email if member else None, user_id=uid)
            item_id = f"chat:{chat_id}:{m['id']}"
            ctx.s.merge(
                Item(
                    id=item_id,
                    source="chat",
                    thread_key=thread_key,
                    title=title,
                    sender_name=sender.get("displayName"),
                    sender_email=ctx.me.email if from_me else (member.email if member else None),
                    from_me=from_me,
                    participants=participants,
                    ts=ts,
                    body=redact(text)[:BODY_LIMIT],
                    web_url=teams_message_url(chat_id, m["id"]),
                    meta={"chatId": chat_id, **({"files": files} if (files := _files(m)) else {})},
                    automated=False,
                )
            )
            newest = max(newest, ts)
            ctx.bump("chat_messages_stored")
        ctx.touched.add(thread_key)
        nxt = res.get("nextLink")
        if reached_floor or not res.get("hasMoreResults") or not nxt:
            break
        args = {"chatId": chat_id, "nextLink": nxt, "include": "attachments"}
    return newest
