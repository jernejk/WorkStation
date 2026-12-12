"""Start in Copilot: which asks Copilot Chat or Cowork could help with, and a ready-to-paste prompt for one.

Whether an ask suits Copilot comes from the analysis ("copilot" on each ask and commitment, for threads analysed
since 0.5.0) or, for older ones, from its wording (``fit``). The prompt is written on demand, when the dialog
opens: the ask, who asked and by when, the conversation, the files shared in it and the topic's recent files,
with links (Copilot opens them with the user's own permissions, so their content isn't pasted in).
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


SYSTEM = """You write prompts for Microsoft 365 Copilot that {given} will paste in to get a piece of work done.
{given} is {name}{role}. {english}.

You're given a task (something asked of {given}, or something {given} promised), its conversation and related files.
Choose the tool:
- "cowork" (Copilot Cowork): multi-step work that produces something: a deck, report, document or plan from several sources.
- "chat" (Copilot Chat): reading, summarising, drafting a reply or email, reviewing or checking one or two things.

Write the prompt as {given}, to Copilot, in the first person:
- Start with the outcome wanted, then the context (who asked, by when, the client or topic), then specifics.
- Refer to the conversation and files by their links, exactly as given (Copilot opens them itself); don't invent links.
- Say what to produce and its shape (length, format, audience). For Cowork, list the steps or sections.
- Keep it under 1,500 characters. No placeholders like [name] unless something is truly unknown.

Respond with JSON only: {{"tool": "chat|cowork", "why": "one short sentence on how Copilot helps here", "prompt": "..."}}"""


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
        if thread.web_url:
            lines.append(f"Conversation link: {thread.web_url}")
            links.append({"name": thread.title or "The conversation", "url": thread.web_url, "kind": "conversation"})
        seen = set()
        shared = (s.query(File).join(FileShare, FileShare.file_id == File.id)
                  .filter(FileShare.thread_key == thread.key, File.web_url.isnot(None))
                  .order_by(FileShare.shared_at.desc().nullslast()).limit(6).all())
        recent = []
        if topic:
            recent = (s.query(File).filter(File.project_id == topic.id, File.is_folder.is_(False), File.web_url.isnot(None))
                      .order_by(File.modified_at.desc().nullslast()).limit(4).all())
        for f, how in [(f, "shared in the conversation") for f in shared] + [(f, "recent for the topic") for f in recent]:
            if f.id in seen or not f.web_url:
                continue
            seen.add(f.id)
            lines.append(f"File ({how}): {f.name} {f.web_url}")
            links.append({"name": f.name, "url": f.web_url, "kind": "file"})
    return "\n".join(lines), links


def _fallback(a: dict, tool: str, links: list[dict]) -> str:
    who = f" {a['from']} asked me" if a.get("from") and a.get("kind") != "mine" else " I need"
    due = f" by {a['due']}" if a.get("due") else ""
    refs = "\n".join(f"- {x['name']}: {x['url']}" for x in links)
    ask = (a.get("text") or "").rstrip(".")
    body = (f"{who.strip().capitalize()} to: {ask}{due}.\n\n"
            + ("Please do this step by step and produce the finished piece of work." if tool == "cowork"
               else "Please help me with this: draft what's needed and point out anything I should check."))
    return body + (f"\n\nUse these:\n{refs}" if refs else "")


# Keep the editor and generated draft in agreement. Each alternative captures one whole URL.
_URL_PATTERNS = json.loads((Path(__file__).parent / "data" / "copilot_urls.json").read_text(encoding="utf-8"))
_URLS = "|".join(_URL_PATTERNS.values())


def _with_links(prompt: str, links: list[dict]) -> str:
    """Restore references omitted by the model, even when a longer URL shares a prefix."""
    if not links:
        return prompt
    # Known addresses can include unescaped spaces in file names. Match them literally, longest first.
    urls = "|".join(re.escape(url) for url in sorted({link["url"] for link in links}, key=len, reverse=True))
    present = {match[match.lastindex] for match in re.finditer(_URLS.replace("URL", urls), prompt)}
    missing = {}
    for link in links:
        url = link["url"]
        if url not in present:
            missing.setdefault(url, link["name"])
    if not missing:
        return prompt
    refs = "\n".join(f"- {name}: {url}" for url, name in missing.items())
    return f"{prompt}\n\nReferences\n{refs}"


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
            data = (complete or complete_json)(SYSTEM.format(english=settings.english, name=me.get("name") or "me", given=me.get("given") or "I",
                                                             role=org.role(me.get("title"))), context)
    except Exception as e:  # noqa: BLE001 - the plain prompt is still useful
        log.warning("Copilot prompt failed: %s", e)
        return out
    if data.get("tool") in ("chat", "cowork"):
        out["tool"] = data["tool"]
    if isinstance(data.get("prompt"), str) and data["prompt"].strip():
        out["prompt"] = _with_links(data["prompt"].strip()[:4000], links)
    if isinstance(data.get("why"), str):
        out["why"] = data["why"].strip()[:300]
    return out
