"""Thread analysis: what matters, who owes what, and whether it's waiting on you.

Uses the Responses API on an Azure AI Foundry / Azure OpenAI v1 endpoint when
configured, otherwise a simple heuristic so the portal still works.
"""

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from .collect.base import Me
from .collect.engage import bystander
from . import org
from .config import settings
from .followup import sync_threads as sync_followups
from .models import Client, Item, Project, Thread

log = logging.getLogger(__name__)

STATUSES = {"waiting_on_me", "waiting_on_others", "fyi", "done"}

# Bump when the prompt or post-processing changes so older LLM reads get refreshed.
ANALYSIS_VERSION = 2

BOILERPLATE = re.compile(
    r"sent to you in error|do not reply|don't reply|unsubscribe|contact (us|the helpdesk)|this is an automated",
    re.IGNORECASE,
)


def _specific(items: list) -> list:
    """Drop generic footer/disclaimer text the model sometimes reports as an ask."""
    out = []
    for a in items:
        text = a.get("text") if isinstance(a, dict) else a if isinstance(a, str) else None
        if isinstance(text, str) and BOILERPLATE.search(text):
            continue
        out.append(a)
    return out

SYSTEM = """You are WorkStation, a calm, practical chief-of-staff for {name}{role}.
{given} is autistic and has ADHD. Every client, colleague and project works differently, and
information is scattered across email, Teams chats and meetings. Your job is to take the
heavy lifting off {given}: read one conversation and say, plainly and briefly, what matters.

Rules:
- Be concrete and specific (names, dates, deliverables). No filler, no pleasantries.
- {english}.
- Only state what the conversation supports. If unclear, say so.
- "asks_of_me": ONLY concrete requests directed at {given} personally (by name, clearly addressed
  to {given}, or a direct question to {given} in a 1:1) that {given} hasn't done yet. Always say who asked.
  EXCLUDE generic or boilerplate text: footers and disclaimers ("reply if you believe this was sent
  to you in error", "contact us", "unsubscribe", "please do not reply"), mass or broadcast mail,
  requests to a whole group with no specific owner, and automated reminders unless they name a
  concrete action only {given} can do. When in doubt, leave it out.
  On Viva Engage (channel "engage", the company social network) posts go to a whole community: only
  count an ask if it @mentions {given} or replies to something {given} posted.
- "my_commitments": specific things {given} personally said they would do (same specificity rule).
  "their_commitments": specific things named others said they'd do.
- "copilot" on each ask and commitment: "cowork" if Microsoft 365 Copilot Cowork could do most of it (producing a
  deck, report, document or plan from several sources), "chat" if Copilot Chat could (summarising, drafting a
  reply, reviewing or checking something), or null if it needs {given} (a call, a decision, an approval, a meeting).
- "status": waiting_on_me (someone needs something from {given}), waiting_on_others
  ({given} is waiting on someone), fyi (no action), done (resolved).
- "importance": 1 (noise) to 5 (urgent / client-critical / blocking others).

Respond with JSON only:
{{"summary": "1-3 sentences: what this is about and where it stands",
  "status": "waiting_on_me|waiting_on_others|fyi|done",
  "asks_of_me": [{{"text": "...", "from": "name", "due": "date or null", "copilot": "chat|cowork|null"}}],
  "my_commitments": [{{"text": "...", "due": "date or null", "copilot": "chat|cowork|null"}}],
  "their_commitments": [{{"text": "...", "who": "name", "due": "date or null"}}],
  "decisions": ["..."],
  "importance": 1}}"""


def analyse_threads(s: Session, me: Me, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=settings.analyse_window_days)
    q = s.query(Thread).filter(Thread.last_ts >= cutoff)
    pending = [
        t
        for t in q.order_by(Thread.importance.desc(), Thread.last_ts.desc()).all()
        if t.analysed_count != t.item_count
        or (
            settings.llm_enabled
            and not t.automated
            and not bystander(t.source, t.meta)
            and (t.analysis_source != "llm" or t.analysis_version != ANALYSIS_VERSION)
        )
    ]
    stats = {"analysed_llm": 0, "analysed_heuristic": 0, "analysis_errors": 0, "analysis_backlog": 0}
    budget = settings.analyse_per_run
    projects = {p.id: p for p in s.query(Project).all()}
    clients = {c.id: c.name for c in s.query(Client).all()}
    system = SYSTEM.format(english=settings.english, name=me.name, role=org.role(me.title), given=me.given or me.name)
    if note := org.prompt_note(me.given or me.name):
        system += "\n\n" + note
    from .knowledge import profile_text

    profile = profile_text(s, ("role", "work", "client", "person", "preference", "pattern"), limit=30, chars=2500)
    if profile:
        system += f"\n\nWhat you know about {me.given or me.name} (use it to judge importance and what's theirs):\n{profile}"
    jobs: list[tuple[Thread, list[Item], str]] = []
    analysed: list[Thread] = []
    for t in pending:
        items = s.query(Item).filter(Item.thread_key == t.key).order_by(Item.ts).all()
        if not items:
            continue
        # Viva Engage threads I'm not in are about my work, not for me to act on: no model needed.
        fyi_only = bystander(t.source, t.meta)
        if not t.automated and not fyi_only and settings.llm_enabled and budget > 0:
            budget -= 1
            jobs.append((t, items, _prompt(t, items, me, _context(t, projects, clients))))
            continue
        if settings.llm_enabled and not t.automated and not fyi_only:
            stats["analysis_backlog"] += 1
            if t.analysis_source == "llm":
                continue  # keep the model's last read until there's budget to refresh it
        _heuristic(t, items, me)
        stats["analysed_heuristic"] += 1
        t.analysed_count, t.analysed_at = len(items), now
        analysed.append(t)

    if jobs:
        with ThreadPoolExecutor(max_workers=settings.llm_concurrency) as pool:
            results = list(pool.map(lambda j: _safe_complete(system, j[2]), jobs))
        for (t, items, _), (data, err) in zip(jobs, results):
            if err:
                log.warning("LLM analysis failed for %s: %s", t.key[:60], err)
                _heuristic(t, items, me)
                stats["analysis_errors"] += 1
            else:
                _apply(t, data)
                stats["analysed_llm"] += 1
            t.analysed_count, t.analysed_at = len(items), now
            analysed.append(t)
    sync_followups(s, analysed, now)  # carry per-item decisions over the rewritten lists
    s.flush()
    return stats


def _safe_complete(system: str, user: str):
    try:
        return complete_json(system, user), None
    except Exception as e:  # keep going; heuristics as a fallback
        return None, str(e)[:300]


def _heuristic(t: Thread, items: list[Item], me: Me) -> None:
    last = items[-1]
    if t.automated or bystander(t.source, t.meta):
        status, importance = "fyi", 1
    elif last.from_me:
        status, importance = "waiting_on_others", 2
    else:
        body = (last.body or "").lower()
        mentioned = me.given.lower() in body if me.given else False
        one_to_one = t.source == "chat" and len(t.participants or []) <= 2
        status = "waiting_on_me" if ("?" in body or mentioned or one_to_one) else "fyi"
        importance = 3 if status == "waiting_on_me" else 2
    if not t.status_locked:
        t.status = status
    t.importance = importance
    latest_other = next((i for i in reversed(items) if not i.from_me and i.body), None)
    t.summary = (latest_other.body if latest_other else last.body or "")[:280] or None
    t.asks, t.my_commitments, t.their_commitments, t.decisions = [], [], [], []
    t.analysis_source = "heuristic"


def _transcript(items: list[Item], me: Me, limit_items: int = 25, per_item: int = 1500) -> str:
    out = []
    for it in items[-limit_items:]:
        who = f"{me.given or 'Me'} (me)" if it.from_me else (it.sender_name or it.sender_email or "Unknown")
        ts = it.ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        body = (it.body or "(no body stored)").strip()[:per_item]
        out.append(f"[{ts}] {who} via {it.source}:\n{body}")
    return "\n\n".join(out)


def _context(t: Thread, projects: dict, clients: dict) -> str:
    """'Client: X · Topic: Y (opportunity) · Themes: Z' for the prompt; best guesses from matching."""
    topic = projects.get(t.project_id)
    themes = [projects[i].name for i in (t.theme_ids or []) if i in projects]
    parts = [f"Client: {clients.get(t.client_id) or 'unknown'}",
             f"Topic: {f'{topic.name} ({topic.kind})' if topic else 'unassigned'}"]
    if themes:
        parts.append(f"Themes: {', '.join(themes)}")
    return " · ".join(parts)


def _prompt(t: Thread, items: list[Item], me: Me, context: str | None) -> str:
    people = ", ".join(sorted({p.get("name") or p.get("email") for p in t.participants or [] if p})) or "unknown"
    return (
        f"Conversation: {t.title or '(no title)'}\nChannel: {t.source}\n"
        f"Context (best guess): {context or 'unassigned'}\nParticipants: {people}\n"
        f"Today: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}\n\n{_transcript(items, me)}"
    )


def _apply(t: Thread, data: dict) -> None:
    status = data.get("status")
    if not t.status_locked and status in STATUSES:
        t.status = status
    t.summary = (data.get("summary") or "")[:1200] or None
    t.asks = _specific(_list(data.get("asks_of_me")))
    t.my_commitments = _specific(_list(data.get("my_commitments")))
    t.their_commitments = _specific(_list(data.get("their_commitments")))
    t.decisions = _list(data.get("decisions"))
    try:
        t.importance = max(1, min(5, int(data.get("importance") or 2)))
    except (TypeError, ValueError):
        t.importance = 2
    t.analysis_source = "llm"
    t.analysis_version = ANALYSIS_VERSION


def _list(v) -> list:
    return v[:12] if isinstance(v, list) else []


def complete_json(system: str, user: str) -> dict:
    url = settings.llm_base_url.rstrip("/") + "/responses"
    body = {
        "model": settings.llm_model,
        "input": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "text": {"format": {"type": "json_object"}},
        "max_output_tokens": 4000,
    }
    if settings.llm_reasoning_effort:
        body["reasoning"] = {"effort": settings.llm_reasoning_effort}
    headers = {"api-key": settings.llm_api_key, "Content-Type": "application/json"}
    with httpx.Client(timeout=120) as http:
        for attempt in range(4):
            r = http.post(url, headers=headers, json=body)
            if r.status_code == 400 and "reasoning" in r.text and "reasoning" in body:
                body.pop("reasoning")
                continue
            if r.status_code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(float(r.headers.get("retry-after", 2 ** (attempt + 1))))
                continue
            break
        r.raise_for_status()
        resp = r.json()
    text = resp.get("output_text") or "".join(
        c.get("text", "")
        for o in resp.get("output", [])
        if o.get("type") == "message"
        for c in o.get("content", [])
        if c.get("type") in ("output_text", "text")
    )
    return json.loads(text)
