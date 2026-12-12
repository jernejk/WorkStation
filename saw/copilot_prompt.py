"""Start in Copilot: which asks Copilot Chat or Cowork could help with, and a ready-to-paste prompt for one.

Whether an ask suits Copilot comes from the analysis ("copilot" on each ask and commitment, for threads analysed
since 0.5.0) or, for older ones, from its wording (``fit``). The prompt is written on demand, when the dialog
opens: the ask, who asked and by when, the conversation, the files shared in it and the topic's recent files,
with links. WorkStation supplies the links even when the model leaves them out.
"""

import json
import logging
import re
from pathlib import Path

from sqlalchemy.orm import Session

from . import llm_usage, org
from .config import settings
from .models import Client, File, FileShare, Project, Thread

log = logging.getLogger(__name__)

CHAT_URL = "https://copilot.cloud.microsoft/chat"
COWORK_URL = "https://copilot.cloud.microsoft/cowork"

# Producing something substantial: Cowork (a making verb and a deliverable, or research). Reading, drafting or checking: Chat.
MAKE = re.compile(r"\b(prepare|prep|create|build|write|draft|develop|produce|compile|consolidate|pull together|put together|update|refresh|turn .* into)\b", re.I)
DELIVERABLE = re.compile(
    r"\b(deck|slides?|presentation|powerpoint|ppt|report|proposal|plan|roadmap|business case|statement of work|sow|"
    r"strategy|playbook|guide|documentation|template|spreadsheet|tracker|dashboard|white ?paper|design|architecture|estimate)\b", re.I)
RESEARCH = re.compile(r"\b(research|analys[ie]s|analyse|compare options|market scan|competitive)\b", re.I)
CHAT = re.compile(
    r"\b(review|summar[iy]s\w*|summary|draft|write|reply to|respond to|feedback|comments? on|look over|"
    r"explain|edit|agenda|recap|share (your |my )?thoughts|brief|outline|proofread|rewrite|reword)\b", re.I)
# Things only a person can do, or admin in another system.
HUMAN = re.compile(
    r"\b(call|ring|meet|attend|approve|sign|pay|book|join|catch up|chat with|introduce|decide|interview|travel|"
    r"expense|timesheet|time report|claim|per diem|invoice|log ?in|password|access|account|licen[cs]e|install|"
    r"set up|follow-up required|reversal)\b", re.I)


def fit(text: str | None) -> str | None:
    """'cowork', 'chat' or None, from an ask's wording."""
    if not text or HUMAN.search(text):
        return None
    if (MAKE.search(text) and DELIVERABLE.search(text)) or RESEARCH.search(text):
        return "cowork"
    if CHAT.search(text):
        return "chat"
    return None


def kind_of(a: dict) -> str | None:
    v = a.get("copilot")
    if v in ("chat", "cowork"):
        return v
    if v in (None, "") and "copilot" not in a:
        return fit(a.get("text"))
    return None


SYSTEM = """You write prompts for Microsoft 365 Copilot on behalf of {name}{role}. Write in {english}.

The task is a request or a promise. You may also have a conversation summary and file names for context.
Choose the tool:
- "cowork" (Copilot Cowork): multi-step work that produces something: a deck, report, document or plan from several sources.
- "chat" (Copilot Chat): reading, summarising, drafting a reply or email, reviewing or checking one or two things.

Write a first-person prompt ready to paste into Copilot:
- Ask for the outcome first. Keep any requester, deadline, audience and constraints given in the task.
- Refer to relevant sources by name. WorkStation adds the links. Leave URLs out of your text.
  Recent files for the topic may be unrelated. Don't assume a file is attached or guess its contents.
- Say what to produce for my review. For Cowork, set out the steps or sections.
- Ask Copilot to flag missing information or sources it can't open. Don't make up facts, dates or figures.
- Keep it under 1,500 characters. Leave out unknown details and placeholders.

Respond with JSON only: {{"tool": "chat|cowork", "why": "one short sentence on how Copilot could help", "prompt": "..."}}"""


def _context(s: Session, thread: Thread | None, a: dict) -> tuple[str, list[dict]]:
    lines, links = [], []
    lines.append(f"Task: {a.get('text')}")
    if a.get("kind") == "mine":
        lines.append("This is something I said I'd do.")
    elif a.get("from"):
        lines.append(f"Asked by: {a['from']}")
    if a.get("due"):
        lines.append(f"Due: {a['due']}")
    if thread:
        topic = s.get(Project, thread.project_id) if thread.project_id else None
        client = s.get(Client, thread.client_id) if thread.client_id else None
        if client:
            lines.append(f"Client: {client.name}")
        if topic:
            lines.append(f"Topic: {topic.name}" + (f" ({topic.description})" if topic.description else ""))
        lines.append(f"Conversation: {thread.title or '(no subject)'} ({thread.source})")
        if thread.summary:
            lines.append(f"Where it stands: {thread.summary}")
        seen_urls, seen_files = set(), set()
        if url := (thread.web_url or "").strip():
            seen_urls.add(url)
            links.append({"name": thread.title or "The conversation", "url": url, "kind": "conversation"})
        shared = (s.query(File).join(FileShare, FileShare.file_id == File.id)
                  .filter(FileShare.thread_key == thread.key, File.web_url.isnot(None))
                  .order_by(FileShare.shared_at.desc().nullslast()).limit(6).all())
        recent = []
        if topic:
            recent = (s.query(File).filter(File.project_id == topic.id, File.is_folder.is_(False), File.web_url.isnot(None))
                      .order_by(File.modified_at.desc().nullslast()).limit(4).all())
        for f, how in [(f, "shared in the conversation") for f in shared] + [(f, "recent for the topic") for f in recent]:
            url = (f.web_url or "").strip()
            if not url or f.id in seen_files:
                continue
            # Several attachments can share a message URL. Keep each name in the model's context.
            seen_files.add(f.id)
            lines.append(f"File ({how}): {f.name}")
            if url in seen_urls:
                continue
            seen_urls.add(url)
            links.append({"name": f.name, "url": url, "kind": "file"})
    return "\n".join(lines), links


# Use the same rules as the prompt editor. Each alternative captures a whole source URL.
_URL_PATTERNS = json.loads((Path(__file__).parent / "data" / "copilot_urls.json").read_text(encoding="utf-8"))


def _with_links(prompt: str, links: list[dict]) -> str:
    """Preserve inline links, including names with spaces and titled Markdown links."""
    if not links:
        return prompt
    urls = sorted({link["url"] for link in links}, key=len, reverse=True)
    pattern = "|".join(_URL_PATTERNS.values()).replace("URL", "|".join(map(re.escape, urls)))
    present = {match[match.lastindex] for match in re.finditer(pattern, prompt)}
    missing = [f"- {link['name']}: {link['url']}" for link in links if link["url"] not in present]
    return prompt + "\n\nSources:\n" + "\n".join(missing) if missing else prompt


def _fallback(a: dict, tool: str, links: list[dict]) -> str:
    lines = [(a.get("text") or "").strip()]
    if a.get("kind") == "mine":
        lines.append("I promised to do this.")
    elif a.get("from"):
        lines.append(f"Requested by: {a['from']}")
    if a.get("due"):
        lines.append(f"Due: {a['due']}")
    lines.append("")
    lines.append("Work through the steps and prepare a draft for my review." if tool == "cowork"
                 else "Give me a concise response I can review.")
    lines.append("Flag any missing information or sources you can't open.")
    return _with_links("\n".join(lines), links)


def draft(s: Session, a: dict, complete=None) -> dict:
    """a: {thread, text, kind ('asks'|'mine'), from, due}. Returns {tool, why, prompt, links, chat_url, cowork_url}."""
    from .analyse import complete_json
    from .state import get_state

    thread = s.get(Thread, a.get("thread")) if a.get("thread") else None
    context, links = _context(s, thread, a)
    tool = kind_of({"text": a.get("text")}) or "chat"
    out = {"tool": tool, "why": None, "prompt": _fallback(a, tool, links), "links": links, "chat_url": CHAT_URL, "cowork_url": COWORK_URL}
    if not settings.llm_enabled:
        return out
    me = get_state(s, "me") or {}
    try:
        with llm_usage.task("copilot_prompt"):
            system = SYSTEM.format(english=settings.english, name=me.get("name") or me.get("given") or "the user",
                                   role=org.role(me.get("title")))
            data = (complete or complete_json)(system, context)
    except Exception as e:  # noqa: BLE001 - the plain prompt is still useful
        log.warning("Copilot prompt failed: %s", e)
        return out
    if not isinstance(data, dict) or not isinstance(data.get("prompt"), str) or not data["prompt"].strip():
        return out
    if data.get("tool") in ("chat", "cowork"):
        out["tool"] = data["tool"]
    out["prompt"] = _with_links(data["prompt"].strip()[:4000], links)
    if isinstance(data.get("why"), str):
        out["why"] = data["why"].strip()[:300]
    return out
