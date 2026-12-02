"""Copilot meeting recaps (notes, action items) for recently finished Teams meetings."""

import logging
from datetime import timedelta

from ..calendar_kind import is_background
from ..config import settings
from ..mcp import McpError
from ..models import Event, Item
from ..text import aware, redact
from .base import Ctx

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(hours=2)


def collect_recaps(ctx: Ctx) -> None:
    candidates = (
        ctx.s.query(Event)
        .filter(
            Event.join_url.isnot(None),
            Event.personal.is_(False),
            Event.cancelled.is_(False),
            Event.end <= ctx.now,
            Event.end >= ctx.now - timedelta(days=3),
            # Delegated access only covers meetings you organised (/me endpoint).
            Event.organizer_email == ctx.me.email,
            (Event.recap_status.is_(None)) | (Event.recap_status == "pending"),
            Event.recap_attempts < MAX_ATTEMPTS,
        )
        .order_by(Event.end.desc())
        .all()
    )
    done = 0
    for ev in candidates:
        if done >= settings.recaps_per_run:
            break
        # Not a meeting that happened, just a long booking: no recap to fetch.
        if is_background(ev):
            continue
        if ev.recap_checked_at and ctx.now - aware(ev.recap_checked_at) < RETRY_AFTER:
            continue
        done += 1
        ev.recap_attempts += 1
        ev.recap_checked_at = ctx.now
        args = {"joinWebUrl": ev.join_url}
        try:
            res = ctx.client.call("calendar", "GetOnlineMeetingAiInsights", args)
        except McpError as e:
            ev.recap_status = "pending" if ev.recap_attempts < MAX_ATTEMPTS else "unavailable"
            log.info("no recap for %s: %s", ev.subject, str(e)[:160])
            continue
        text = _render(res)
        if not text:
            ev.recap_status = "pending" if ev.recap_attempts < MAX_ATTEMPTS else "unavailable"
            continue
        thread_key = f"event:{ev.ical_uid or ev.id}"
        ctx.s.merge(
            Item(
                id=f"recap:{ev.ical_uid or ev.id}",
                source="recap",
                thread_key=thread_key,
                title=ev.subject,
                sender_name="Copilot meeting recap",
                sender_email=None,
                from_me=False,
                participants=[{"name": a.get("name"), "email": a.get("email")} for a in ev.attendees or []][:40],
                ts=ev.end,
                body=redact(text)[:12000],
                web_url=ev.web_link,
                meta={"eventId": ev.id},
                automated=False,
            )
        )
        ev.recap_status = "done"
        ctx.touched.add(thread_key)
        ctx.bump("recaps_stored")


def _render(res) -> str:
    """Flatten the latest AI insight into readable text: notes, then action items."""
    if not isinstance(res, dict):
        return ""
    insights = res.get("allInsights") or []
    insight = insights[-1] if insights else (res.get("insight") or {})
    if isinstance(insight, dict) and isinstance(insight.get("content"), dict):
        insight = insight["content"]
    if not isinstance(insight, dict):
        return ""
    lines: list[str] = []
    for note in insight.get("meetingNotes") or []:
        title = note.get("title")
        if title:
            lines.append(f"## {title}")
        if note.get("text"):
            lines.append(note["text"])
        for sp in note.get("subpoints") or []:
            lines.append(f"- {sp.get('title', '')}: {sp.get('text', '')}".strip(": "))
    actions = insight.get("actionItems") or []
    if actions:
        lines.append("## Action items")
        for a in actions:
            owner = a.get("ownerDisplayName") or "Unassigned"
            lines.append(f"- [{owner}] {a.get('title') or ''} {a.get('text') or ''}".strip())
    return "\n".join(lines).strip()
