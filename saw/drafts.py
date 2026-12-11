"""Drafting replies: emails (#194) and Teams chat replies. WorkStation's AI writes it, I edit it.

``write`` only reads: the conversation, what's asked of me in it (and the item I'm answering, from Asked of me), and
what I want to say, go to my AI model, which writes the email or chat message. I can edit it and copy it whatever the
settings.

``save`` puts an email in my Outlook Drafts through the Work IQ Mail connector, only when Settings → Email drafts is on
(``settings.email_drafts``, off by default). A reply is a reply draft in the conversation's own thread (Reply or Reply
all to its latest message from someone else); anything else is a new draft. It's never sent: ``McpClient.draft``
allows only the draft tools and forces sendImmediately off.

``post`` posts a Teams reply in the chat it answers, the one thing WorkStation sends, and only when Settings → Teams
replies is on (``settings.teams_post``, off by default) and I've clicked Post on the text as I left it. Only to that
chat (``McpClient.post_chat`` builds the arguments itself: no mentions, cards or attachments). ``unpost`` takes it back
within UNDO_WINDOW, and only a message WorkStation posted.

Each saved draft and each post is logged in Done for you.
"""

import html
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import llm_usage, org
from .actions import ActionLog, record
from .config import settings
from .models import Client, Item, Project, Thread
from .state import get_state
from .text import teams_message_url

log = logging.getLogger(__name__)

MODES = ("reply", "reply_all", "new", "teams")
MESSAGES = 8  # latest messages given to the model
BODY = 1200  # characters of each
OUTLOOK_DRAFTS = "https://outlook.office.com/mail/drafts"
UNDO_WINDOW = timedelta(minutes=10)  # a Teams reply can be taken back this long after it's posted
MAX_POST = 4000  # characters in a Teams reply

TEAMS_SYSTEM = """You write Teams chat replies for {given}. {given} is {name}{role}. Write in {english}.

You're given a Teams chat and what {given} wants to say. Write the message {given} would post next in it:
- In {given}'s own voice, as a chat message: short (usually one to four sentences), natural, no subject, no sign-off
  and no greeting unless the chat uses them. Match the chat's tone.
- Say what {given} asked for and nothing more. Don't promise dates, prices, people or actions {given} didn't mention.
  If something it needs is unknown, write it in square brackets for {given} to fill in, e.g. [date].
- If {given} didn't say what to write, write the reply the chat needs from {given}, from what's asked of them.

Respond with JSON only: {{"body": "the message, plain text"}}"""

SYSTEM = """You write emails for {given} to send from Outlook. {given} is {name}{role}. Write in {english}.

You're given a conversation and what {given} wants to say. Write the email {given} would send:
- In {given}'s own voice: plain and direct, matching the conversation's tone (warmer with colleagues, more formal
  with clients). Start with a greeting using the first name of who it's to.
- Say what {given} asked for and nothing more. Don't promise dates, prices, people or actions {given} didn't mention.
  If something the email needs is unknown, write it in square brackets for {given} to fill in, e.g. [date].
- Short: usually under 150 words. For a reply, don't repeat the conversation back.
- End with a short sign-off and {given}'s first name; no signature block.
- If {given} didn't say what to write, write the reply the conversation needs from {given}, from what's asked of them.

Respond with JSON only: {{"subject": "subject line (used for a new email)", "body": "the email, plain text"}}"""


class DraftError(Exception):
    """Something the person asked for that can't be done; the message says why. ``status``: the HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _messages(s: Session, thread: Thread) -> list[Item]:
    rows = (s.query(Item).filter(Item.thread_key == thread.key).order_by(Item.ts.desc()).limit(MESSAGES).all())
    return rows[::-1]


def reply_target(s: Session, thread: Thread) -> Item | None:
    """The message a reply answers: the latest from someone else in a mail conversation (else my own latest)."""
    if thread.source != "mail":
        return None
    rows = (s.query(Item).filter(Item.thread_key == thread.key, Item.source == "mail", Item.id.like("mail:%"))
            .order_by(Item.ts.desc()).all())
    return next((i for i in rows if not i.from_me), rows[0] if rows else None)


def recipients(thread: Thread, me: str) -> list[str]:
    """Everyone in the conversation but me, for a new email from a chat or meeting."""
    out: list[str] = []
    for p in thread.participants or []:
        e = (p.get("email") or "").strip()
        if e and "@" in e and e.lower() != me.lower() and e.lower() not in (x.lower() for x in out):
            out.append(e)
    return out[:20]


def _context(s: Session, thread: Thread, mode: str, ask: str, about: str = "") -> str:
    lines = [f"Conversation: {thread.title or '(no subject)'} ({thread.source})"]
    client = s.get(Client, thread.client_id) if thread.client_id else None
    topic = s.get(Project, thread.project_id) if thread.project_id else None
    if client:
        lines.append(f"Client: {client.name}")
    if topic:
        lines.append(f"Topic: {topic.name}")
    if thread.summary:
        lines.append(f"Where it stands: {thread.summary}")
    asks = [a.get("text") for a in thread.asks or [] if isinstance(a, dict) and a.get("text") and not a.get("state")]
    if asks:
        lines.append("Asked of me here: " + "; ".join(asks[:5]))
    lines.append("")
    for i in _messages(s, thread):
        who = "Me" if i.from_me else (i.sender_name or i.sender_email or "Someone")
        when = i.ts.strftime("%a %d %b %H:%M") if i.ts else ""
        lines.append(f"--- {who}, {when}\n{(i.body or '(no text)')[:BODY]}")
    lines.append("")
    lines.append({"reply": "Write a reply to the latest message.", "reply_all": "Write a reply to everyone on the latest message.",
                  "new": "Write a new email to the people in this conversation.",
                  "teams": "Write my next message in this Teams chat."}[mode])
    if about.strip():
        lines.append(f"It answers this item on my list: {about.strip()[:500]}")
    lines.append(f"What I want to say: {ask.strip() or '(nothing given: write the reply the conversation needs from me)'}")
    return "\n".join(lines)


def chat_id(thread: Thread) -> str | None:
    """The Teams chat a conversation is, from its key (collect/teams.py: chat:<chatId>)."""
    if thread.source != "chat" or not thread.key.startswith("chat:"):
        return None
    return thread.key.removeprefix("chat:") or None


def write(s: Session, thread_key: str, mode: str = "reply", ask: str = "", complete=None, about: str = "") -> dict:
    """A draft to look over: {mode, subject, body, to, reply_to, thread}. Nothing is written anywhere. ``teams``: the
    next message in a Teams chat; ``about``: the item on Asked of me it answers."""
    from .analyse import complete_json

    if mode not in MODES:
        raise DraftError(f"Unknown kind of reply: {mode}")
    thread = s.get(Thread, thread_key)
    if thread is None:
        raise DraftError("That conversation isn't in WorkStation any more.", 404)
    if mode == "teams" and not chat_id(thread):
        raise DraftError("Only a Teams chat can have a Teams reply.")
    if not settings.llm_enabled:
        raise DraftError("Writing a reply needs an AI model. Set one up in Settings → AI model.")
    target = reply_target(s, thread) if mode in ("reply", "reply_all") else None
    if mode in ("reply", "reply_all") and target is None:
        mode = "new"  # a chat or meeting: email the people in it
    me = get_state(s, "me") or {}
    given = me.get("given") or (me.get("name") or "me").split()[0]
    system = (TEAMS_SYSTEM if mode == "teams" else SYSTEM).format(
        given=given, name=me.get("name") or given, role=org.role(me.get("title")), english=settings.english)
    try:
        with llm_usage.task("drafts"):
            data = (complete or complete_json)(system, _context(s, thread, mode, ask[:1000], about))
    except Exception as e:  # noqa: BLE001 - said in the dialog
        log.warning("%s draft failed: %s", mode, str(e)[:300])
        raise DraftError(f"The AI model didn't answer: {str(e)[:200]}", 502) from e
    body = str((data or {}).get("body") or "").strip() if isinstance(data, dict) else ""
    if not body:
        raise DraftError("The AI model didn't write anything. Try again, or say a little more about what you want.", 502)
    mine = (me.get("email") or "").lower()
    if mode == "teams":
        return {"mode": mode, "subject": thread.title or "", "body": body[:MAX_POST], "thread": thread.key,
                "to": recipients(thread, mine), "reply_to": None}
    subject = str(data.get("subject") or "").strip()[:200] or (thread.title or "")
    to = recipients(thread, mine) if mode == "new" else _answering(target, mode, mine)
    return {"mode": mode, "subject": subject if mode == "new" else _re(thread.title), "body": body[:6000], "to": to,
            "reply_to": target.id if target else None, "thread": thread.key}


def _answering(target: Item | None, mode: str, mine: str) -> list[str]:
    """Who a reply goes to: the sender, or for Reply all everyone on the message, never me."""
    if target is None:
        return []
    people = [target.sender_email or ""]
    if mode == "reply_all":
        people += [(p.get("email") or "") for p in target.participants or []]
    return [e for e in dict.fromkeys(people) if e and "@" in e and e.lower() != mine][:20]


def _re(title: str | None) -> str:
    t = (title or "").strip()
    return t if re.match(r"(?i)^re:", t) else f"RE: {t}".strip()


def _html(text: str) -> str:
    """Plain text as simple HTML, so line breaks survive in Outlook."""
    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    return "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in paras)


def save(s: Session, client, draft: dict) -> dict:
    """Put a draft in my Outlook Drafts, if Email drafts is on. Never sends. Returns {"saved", "web_url"}."""
    if not settings.email_drafts:
        raise DraftError("Saving drafts in Outlook is off. Turn it on in Settings → Email drafts, or copy the text.", 403)
    mode = draft.get("mode")
    body = str(draft.get("body") or "").strip()
    if mode not in ("reply", "reply_all", "new") or not body:
        raise DraftError("There's nothing to save.")
    thread = s.get(Thread, draft.get("thread")) if draft.get("thread") else None
    if mode == "new":
        to = [str(x).strip() for x in draft.get("to") or [] if str(x).strip()][:20]
        if not to:
            raise DraftError("Who's it to? Add at least one email address.")
        cc = [str(x).strip() for x in draft.get("cc") or [] if str(x).strip()][:20]
        subject = str(draft.get("subject") or "").strip()[:200]
        res = client.draft("CreateDraftMessage", {"subject": subject, "body": _html(body), "to": to, "cc": cc,
                                                  "contentType": "HTML"})
    else:
        item = s.get(Item, draft.get("reply_to")) if draft.get("reply_to") else None
        if item is None or not item.id.startswith("mail:") or (thread and item.thread_key != thread.key):
            raise DraftError("The message to reply to isn't in WorkStation any more.", 404)
        to = _answering(item, mode, ((get_state(s, "me") or {}).get("email") or "").lower())
        subject = _re(item.title)
        res = client.draft("ReplyAllToMessage" if mode == "reply_all" else "ReplyToMessage",
                           {"id": item.id.removeprefix("mail:"), "comment": _html(body), "preferHtml": True})
    web = _web_link(res) or OUTLOOK_DRAFTS
    record(s, "drafted", "me", subject={
        "kind": "email_draft", "mode": mode, "subject": subject, "to": to, "thread_key": thread.key if thread else None,
        "title": thread.title if thread else None, "source": thread.source if thread else None, "web_url": web},
        reason="You asked WorkStation to write it, checked it and saved it to your Outlook Drafts. It isn't sent.")
    log.info("saved a %s email draft", mode)
    return {"saved": True, "web_url": web}


def _web_link(res) -> str | None:
    if isinstance(res, dict):
        for k in ("webLink", "web_link", "weblink"):
            if isinstance(res.get(k), str) and res[k].startswith("https://"):
                return res[k]
        for v in res.values():
            if isinstance(v, dict) and (found := _web_link(v)):
                return found
    return None


def _message_id(res) -> str | None:
    """The posted message's id, wherever the connector put it."""
    if isinstance(res, dict):
        for k in ("messageId", "id"):
            if isinstance(res.get(k), str) and res[k]:
                return res[k]
        for v in res.values():
            if isinstance(v, dict) and (found := _message_id(v)):
                return found
    return None


def post(s: Session, client, thread_key: str, body: str, about: str = "", now: datetime | None = None) -> dict:
    """Post my reply in the Teams chat it answers, if Teams replies is on: exactly this text, only to this chat.
    Returns {"posted", "action_id", "web_url", "undo_until"}."""
    if not settings.teams_post:
        raise DraftError("Posting in Teams is off. Turn it on in Settings → Teams replies, or copy the text.", 403)
    thread = s.get(Thread, thread_key)
    if thread is None:
        raise DraftError("That conversation isn't in WorkStation any more.", 404)
    chat = chat_id(thread)
    if not chat:
        raise DraftError("Only a Teams chat can have a Teams reply.")
    text = (body or "").strip()
    if not text:
        raise DraftError("There's nothing to post.")
    if len(text) > MAX_POST:
        raise DraftError(f"That's too long for a chat message: keep it under {MAX_POST} characters.")
    now = now or datetime.now(timezone.utc)
    res = client.post_chat(chat, _html(text))
    mid = _message_id(res)
    web = teams_message_url(chat, mid) if mid else thread.web_url
    entry = record(s, "posted", "me", now=now, subject={
        "kind": "teams_post", "chat_id": chat, "message_id": mid, "thread_key": thread.key, "title": thread.title,
        "source": thread.source, "text": text[:1000], "about": about[:500] or None, "web_url": web},
        reason="You asked WorkStation to write it, checked it and clicked Post.")
    log.info("posted a Teams reply")
    return {"posted": True, "action_id": entry.id, "web_url": web,
            "undo_until": (now + UNDO_WINDOW).isoformat() if mid else None}


def unpost(s: Session, client, action_id: int, now: datetime | None = None) -> ActionLog:
    """Take back a Teams reply WorkStation posted, within UNDO_WINDOW. Logged as undone."""
    e = s.get(ActionLog, action_id)
    sub = (e.subject or {}) if e else {}
    if e is None or e.action != "posted" or sub.get("kind") != "teams_post":
        raise DraftError("That isn't a Teams reply WorkStation posted.", 404)
    if not sub.get("message_id") or not sub.get("chat_id"):
        raise DraftError("Teams didn't say which message it was, so delete it in Teams.", 409)
    if s.query(ActionLog).filter(ActionLog.about_id == e.id, ActionLog.action == "undone").first():
        raise DraftError("It's already been taken back.", 409)
    now = now or datetime.now(timezone.utc)
    at = e.at if e.at.tzinfo else e.at.replace(tzinfo=timezone.utc)
    if now - at > UNDO_WINDOW:
        raise DraftError("It's too late to take it back here. Delete it in Teams.", 409)
    client.unpost_chat(sub["chat_id"], sub["message_id"])
    return record(s, "undone", "me", about=e, now=now, subject={**sub, "kind": "teams_post"},
                  reason="You took back the Teams reply.")
