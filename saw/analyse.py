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
# 3: time estimates on asks and commitments, and the follow-up cue (Schedule, #11).
# 4: cite the message where each decision was made.
ANALYSIS_VERSION = 4
MINUTES = (15, 30, 45, 60, 90, 120)  # the buckets a time estimate can take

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
- "minutes" on each ask and my_commitment: roughly how long it would take {given}, one of 15, 30, 45, 60, 90, 120, or
  null if unclear. "focus": true only if it needs uninterrupted work time (writing, analysis, a deck, a review), false
  for a quick reply, a call or a nudge.
- "follow_up": only when the conversation puts something off to a later time without fixing a date ("let's catch up
  after the holidays", "circle back next month", "ping me Thursday"); otherwise null. "action": what {given} should do
  then, in a few words. "msg": the ref of the message that says it (m1, m2...). "when": the words that say when, copied
  exactly. "quote": up to 12 words copied exactly from that message, including "when". Never work out a date yourself.
- "decisions": cite the message where the decision was made, not a later reply. Include its "msg" ref
  and a short exact "quote" supporting the decision. Do not supply a date.
- "status": waiting_on_me (someone needs something from {given}), waiting_on_others
  ({given} is waiting on someone), fyi (no action), done (resolved).
- "importance": 1 (noise) to 5 (urgent / client-critical / blocking others).

Respond with JSON only:
{{"summary": "1-3 sentences: what this is about and where it stands",
  "status": "waiting_on_me|waiting_on_others|fyi|done",
  "asks_of_me": [{{"text": "...", "from": "name", "due": "date or null", "copilot": "chat|cowork|null", "minutes": 30, "focus": false}}],
  "my_commitments": [{{"text": "...", "due": "date or null", "copilot": "chat|cowork|null", "minutes": 60, "focus": true}}],
  "their_commitments": [{{"text": "...", "who": "name", "due": "date or null"}}],
  "follow_up": {{"action": "...", "msg": "m3", "when": "after the holidays", "quote": "..."}},
  "decisions": [{{"text": "...", "msg": "m1", "quote": "..."}}],
  "importance": 1}}"""


DATE_PROMPT = """Find the original message for each listed decision in this conversation.
Return only JSON in the form {"decisions": [{"text": "exact listed decision", "msg": "m1", "quote": "exact words"}]}.
Use a short verbatim quote from the message that made the decision. Omit decisions with no supporting message."""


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
    # Conversations with new messages first; ones that only need reading again for a newer prompt wait their turn, so a
    # version bump's refresh of the whole window (60 a run) never holds up fresh mail. The sort keeps importance order.
    pending.sort(key=lambda t: t.analysed_count == t.item_count)
    stats ={"analysed_llm": 0, "analysed_heuristic": 0, "analysis_errors": 0, "analysis_backlog": 0}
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
    jobs: list[tuple[Thread, list[Item], str, str]] = []
    analysed: list[Thread] = []
    for t in pending:
        # Version 4 only adds dates. Don't rewrite unchanged work or spend a call on an empty list.
        dates_only = (ANALYSIS_VERSION == 4 and t.analysis_source == "llm" and t.analysis_version == 3
                      and t.analysed_count == t.item_count)
        if dates_only and not t.decisions:
            t.analysis_version = ANALYSIS_VERSION
            continue
        items = s.query(Item).filter(Item.thread_key == t.key).order_by(Item.ts).all()
        if not items:
            continue
        # Viva Engage threads I'm not in are about my work, not for me to act on: no model needed.
        fyi_only = bystander(t.source, t.meta)
        if not t.automated and not fyi_only and settings.llm_enabled and budget > 0:
            budget -= 1
            if dates_only:
                prompt = f"Decisions: {json.dumps(t.decisions, ensure_ascii=False)}\n\n{_transcript(items, me)}"
                jobs.append((t, items, DATE_PROMPT, prompt))
            else:
                jobs.append((t, items, system, _prompt(t, items, me, _context(t, projects, clients))))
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
            results = list(pool.map(lambda j: _safe_complete(j[2], j[3]), jobs))
        for (t, items, instruction, _), (data, err) in zip(jobs, results):
            dates_only = instruction == DATE_PROMPT
            if not isinstance(data, dict) or not data or (dates_only and not isinstance(data.get("decisions"), list)):
                err = err or "Missing analysis"
            if err is not None:
                log.warning("LLM analysis failed for %s: %s", t.key[:60], err)
                stats["analysis_errors"] += 1
                if t.analysis_source == "llm":
                    continue  # leave the prior read, follow-ups and version intact for a retry
                _heuristic(t, items, me)
            elif dates_only:
                dates = _decision_dates(_list(data["decisions"]), _refs(items))
                t.meta = {**(t.meta or {}), "decision_dates": {d: dates[d] for d in t.decisions if isinstance(d, str) and d in dates}}
                t.analysis_version = ANALYSIS_VERSION
                stats["analysed_llm"] += 1
                continue
            elif not _has_work_lists(data):
                # Never sync an incomplete read as four empty lists. Leave the counts pending for a retry.
                log.warning("Incomplete analysis for %s", t.key[:60])
                stats["analysis_errors"] += 1
                continue
            else:
                _apply(t, data, items)
                stats["analysed_llm"] += 1
            t.analysed_count, t.analysed_at = len(items), now
            analysed.append(t)
    sync_followups(s, analysed, now)  # carry per-item decisions over the rewritten lists
    s.flush()
    return stats


def _safe_complete(system: str, user: str):
    from . import llm_usage

    try:
        # Runs in a thread pool, which doesn't carry the caller's context: say what this is here.
        with llm_usage.task("analysis", background=True):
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
    t.meta = {k: v for k, v in (t.meta or {}).items() if k != "decision_dates"}
    t.follow_up = None
    t.analysis_source = "heuristic"


TRANSCRIPT_ITEMS = 25


def _refs(items: list[Item], limit_items: int = TRANSCRIPT_ITEMS) -> dict[str, Item]:
    """m1, m2...: the messages the transcript shows, by the ref the model cites them with."""
    return {f"m{i}": it for i, it in enumerate(items[-limit_items:], 1)}


def _transcript(items: list[Item], me: Me, limit_items: int = TRANSCRIPT_ITEMS, per_item: int = 1500) -> str:
    out = []
    for ref, it in _refs(items, limit_items).items():
        who = f"{me.given or 'Me'} (me)" if it.from_me else (it.sender_name or it.sender_email or "Unknown")
        ts = it.ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        body = (it.body or "(no body stored)").strip()[:per_item]
        out.append(f"[{ref} · {ts}] {who} via {it.source}:\n{body}")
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


def _has_work_lists(data) -> bool:
    """Only an explicit empty list can clear work. Retry malformed replies as a whole."""
    if not isinstance(data, dict):
        return False
    for key in ("asks_of_me", "my_commitments", "their_commitments", "decisions"):
        if not isinstance(data.get(key), list):
            return False
        for row in data[key]:
            if isinstance(row, dict):
                row = row.get("text")
            elif key != "decisions":  # decisions can also be plain strings
                return False
            if not isinstance(row, str) or not row.strip():
                return False
    return True


def _apply(t: Thread, data: dict, items: list[Item] | None = None) -> None:
    """Store the model's read of a conversation. ``items``: the messages it was given, to check its follow-up cue
    against; without them no cue is kept."""
    status = data.get("status")
    if not t.status_locked and status in STATUSES:
        t.status = status
    t.summary = (data.get("summary") or "")[:1200] or None
    t.asks = _estimated(_specific(_list(data.get("asks_of_me"))))
    t.my_commitments = _estimated(_specific(_list(data.get("my_commitments"))))
    t.their_commitments = _specific(_list(data.get("their_commitments")))
    refs = _refs(items or [])
    _decisions(t, _list(data.get("decisions")), refs)
    t.follow_up = _follow_up(data.get("follow_up"), refs)
    try:
        t.importance = max(1, min(5, int(data.get("importance") or 2)))
    except (TypeError, ValueError):
        t.importance = 2
    t.analysis_source = "llm"
    t.analysis_version = ANALYSIS_VERSION


def _list(v) -> list:
    return v[:12] if isinstance(v, list) else []


def _estimated(items: list) -> list:
    """Keep a time estimate only as one of the buckets, and focus only as true or false."""
    out = []
    for a in items:
        if isinstance(a, dict):
            a = dict(a)
            m = a.pop("minutes", None)
            if isinstance(m, (int, float, str)) and not isinstance(m, bool):
                try:
                    m = float(m)
                except (ValueError, OverflowError):  # OverflowError: an integer too big for a float (10**309)
                    m = None
                # Exactly a bucket: not 59.5, not infinity or NaN (which int() can't take).
                if m is not None and m.is_integer() and int(m) in MINUTES:
                    a["minutes"] = int(m)
            if not isinstance(a.get("focus"), bool):
                a.pop("focus", None)
        out.append(a)
    return out


def _plain(text: str) -> str:
    """Lower case, letters and digits only, single spaces: how a quote is matched against its message."""
    text = (text or "").lower().replace("’", "'").replace("‘", "'")
    return " ".join(re.findall(r"[\w']+", text))


def _decisions(t: Thread, rows: list, refs: dict[str, Item]) -> None:
    """Keep the string list used throughout the app. Date only decisions grounded in this transcript."""
    texts = [row.get("text") if isinstance(row, dict) else row for row in rows]
    t.decisions = [text.strip() for text in texts if isinstance(text, str) and text.strip()]
    t.meta = {**(getattr(t, "meta", None) or {}), "decision_dates": _decision_dates(rows, refs)}


def _decision_dates(rows: list, refs: dict[str, Item]) -> dict[str, str]:
    dates = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            continue
        item = refs.get(str(row.get("msg") or "").strip().lower())
        quote = _plain(row["quote"]) if isinstance(row.get("quote"), str) else ""
        if item and quote and f" {quote} " in f" {_plain(item.body or '')} ":
            ts = item.ts if item.ts.tzinfo else item.ts.replace(tzinfo=timezone.utc)
            dates[row["text"].strip()] = ts.astimezone(timezone.utc).isoformat()
    return dates


def _follow_up(raw, refs: dict[str, Item]) -> dict | None:
    """The follow-up cue, if it's grounded: the message it cites exists, the quote is in that message, and the words
    saying when are in the quote. Anything else is dropped rather than trusted. ``said_at`` comes from the message,
    never from the model."""
    if not isinstance(raw, dict):
        return None
    item = refs.get(str(raw.get("msg") or "").strip().lower())
    action, when, quote = (str(raw.get(k) or "").strip() for k in ("action", "when", "quote"))
    if item is None or not (action and when and quote) or len(quote.split()) > 30:
        return None
    # Whole words only: "ee in Bris" isn't a quote of "coffee in Brisbane".
    q, w = _plain(quote), _plain(when)
    if not q or not w or f" {q} " not in f" {_plain(item.body or '')} " or f" {w} " not in f" {q} ":
        return None
    ts = item.ts if item.ts.tzinfo else item.ts.replace(tzinfo=timezone.utc)
    return {"action": action[:200], "when": when[:80], "quote": quote[:300], "said_at": ts.isoformat(),
            "who": None if item.from_me else (item.sender_name or item.sender_email), "from_me": bool(item.from_me),
            "item_id": item.id}


def complete_json(system: str, user: str) -> dict:
    """One model call that answers JSON. Work nobody is waiting for (``llm_usage.task(..., background=True)``) goes on
    Azure's Flex tier at half the price, and again on the default tier if Flex is busy, slow or not offered."""
    from . import llm_usage

    job = llm_usage.current()
    url = settings.llm_base_url.rstrip("/") + "/responses"
    body = {
        "model": settings.llm_model,
        "input": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "text": {"format": {"type": "json_object"}},
        "max_output_tokens": 4000,
    }
    if settings.llm_reasoning_effort:
        body["reasoning"] = {"effort": settings.llm_reasoning_effort}
    flex = job.background and settings.llm_flex and settings.llm_model not in _NO_FLEX
    if flex:
        body["service_tier"] = "flex"
    fell_back = False
    headers = {"api-key": settings.llm_api_key, "Content-Type": "application/json"}
    try:
        # Flex can queue a request for minutes when Azure is busy; the default tier answers or fails quickly.
        with httpx.Client(timeout=FLEX_TIMEOUT if flex else 120) as http:
            for attempt in range(4):
                try:
                    r = http.post(url, headers=headers, json=body)
                except httpx.TimeoutException:
                    if not body.pop("service_tier", None):
                        raise
                    fell_back = True
                    continue
                if r.status_code == 400 and "reasoning" in r.text and "reasoning" in body:
                    body.pop("reasoning")
                    continue
                if body.get("service_tier") and (r.status_code == 429 or (r.status_code == 400 and "service_tier" in r.text)):
                    if r.status_code == 400:
                        _NO_FLEX.add(settings.llm_model)  # this model has no Flex: don't ask again
                    log.info("Flex unavailable for %s (HTTP %s); using the default tier", job.name, r.status_code)
                    body.pop("service_tier")
                    fell_back = True
                    continue
                if r.status_code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(float(r.headers.get("retry-after", 2 ** (attempt + 1))))
                    continue
                break
            r.raise_for_status()
            resp = r.json()
    except Exception:
        llm_usage.record(job.name, None, fell_back=fell_back, failed=True)
        raise
    llm_usage.record(job.name, resp.get("usage"), flex=resp.get("service_tier") == "flex", fell_back=fell_back)
    text = resp.get("output_text") or "".join(
        c.get("text", "")
        for o in resp.get("output", [])
        if o.get("type") == "message"
        for c in o.get("content", [])
        if c.get("type") in ("output_text", "text")
    )
    return json.loads(text)


FLEX_TIMEOUT = 600  # seconds; Microsoft suggests allowing up to 15 minutes for a Flex request
_NO_FLEX: set[str] = set()  # models that said they don't offer Flex, for this process
