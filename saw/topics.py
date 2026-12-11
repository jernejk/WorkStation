"""Topic suggestions: once a day, look at what isn't assigned to anything and propose topics for it.

Suggestions are stored as inactive topics (suggested=True) until accepted in the portal. Rejected
names are remembered so they aren't proposed again.

Find topics now (#190) runs the same thing on demand, in the background (``find``), looking further back, and says
what happened (``status``). One run at a time, daily or on demand, so the two can't suggest the same thing twice.
"""

import logging
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .analyse import complete_json
from . import llm_usage, org
from .config import settings
from .db import SessionLocal
from .models import KINDS, Client, Project, Thread
from .state import get_state, set_state

log = logging.getLogger(__name__)

LAST_KEY = "topics.suggested_at"
REJECTED_KEY = "topics.rejected"
EVERY = timedelta(hours=24)
WINDOW_DAYS = 21
FIND_WINDOW_DAYS = 60  # Find topics now looks further back, so a new install has more to go on
FIND_EVERY = 300  # seconds between Find topics now runs that asked the AI model
MAX_THREADS = 120
MAX_NEW = 5
MAX_PENDING = 8
MIN_THREADS = 5

_running = threading.Lock()  # a suggestion run, daily or Find topics now
_find = {"status": "idle", "started_at": None, "finished_at": None, "outcome": None}
_asked_at = 0.0  # monotonic time the last Find topics now asked the AI model

SYSTEM = """You help {given}{role} organise work into topics.

A topic is what work is about. Kinds:
- engagement: delivery work for a client (a project that is under way)
- opportunity: possible work not yet won (pre-sales, proposals, scoping, "we might do X for Y")
- theme: a subject that runs across clients or projects, e.g. a product or practice area ("Agent 365")
- event: a conference, workshop or one-off occasion
- internal: work inside {org} (practice, staffing, admin, training)

A client is who the work is for (an organisation outside {org}).{partners}

Look at conversations that aren't assigned to any topic and propose up to {max_new} NEW topics that
several of them clearly share. Only propose something that recurs (at least 2 conversations) and that
{given} would recognise as a distinct piece of work. Don't propose topics that already exist (or are
close variants), names in the rejected list, people's names, or vague buckets ("Meetings", "Admin",
"General"). Prefer specific names ("State Police - SharePoint migration"). Use {english}.

Respond with JSON only:
{{"suggestions": [{{
  "name": "short specific name",
  "kind": "engagement|opportunity|theme|event|internal",
  "client": "existing client name, a new client's name, or null",
  "client_domains": ["email domains for a NEW client, if evident from participants"],
  "keywords": ["2-5 distinctive words or phrases that identify this topic in text"],
  "description": "one sentence: what this is",
  "reason": "one sentence: why you think it's a topic",
  "examples": ["c3", "c17"]
}}]}}"""


def remember_rejected(s: Session, name: str) -> None:
    names = list(get_state(s, REJECTED_KEY) or [])
    if name and name.lower() not in {n.lower() for n in names}:
        set_state(s, REJECTED_KEY, (names + [name])[-200:])


def _domains(t: Thread, mine) -> list[str]:
    """The three commonest outside domains in a conversation (not my organisation's)."""
    doms = Counter((p.get("email") or "").split("@")[-1].lower() for p in t.participants or [] if "@" in (p.get("email") or ""))
    return [d for d, _ in doms.most_common() if not org.matches(d, mine)][:3]


def suggest_topics(s: Session, now: datetime | None = None, force: bool = False) -> dict:
    """Propose topics for unassigned work. At most once a day unless forced. Skipped if Find topics now is running."""
    if not settings.llm_enabled:
        return {}
    now = now or datetime.now(timezone.utc)
    last = get_state(s, LAST_KEY)
    if not force and last and now - datetime.fromisoformat(last) < EVERY:
        return {}
    if not _running.acquire(blocking=False):
        return {}
    try:
        with llm_usage.task("topics", background=True):
            out = suggest(s, now)
    finally:
        _running.release()
    stats = {"topics_suggested": out["suggested"]}
    if out["result"] == "failed":
        stats["topics_suggest_error"] = 1
    return stats


def suggest(s: Session, now: datetime | None = None, window_days: int = WINDOW_DAYS) -> dict:
    """One suggestion run, saying what happened.

    ``result`` is one of: suggested (``suggested`` new ones), nothing_new (the model had nothing that recurs and isn't
    already a topic or rejected), waiting (``waiting`` suggestions already, at MAX_PENDING: no more until they're
    reviewed), too_few (``conversations`` of the ``needed`` analysed conversations with no topic), failed (``error``)
    or no_model.
    """
    now = now or datetime.now(timezone.utc)
    out = {"result": "", "suggested": 0, "waiting": 0, "conversations": 0, "needed": MIN_THREADS,
           "days": window_days, "error": None}
    if not settings.llm_enabled:
        return {**out, "result": "no_model"}
    pending = s.query(Project).filter(Project.suggested.is_(True)).count()
    out["waiting"] = pending
    if pending >= MAX_PENDING:
        log.info("topic suggestions: %d waiting to be reviewed, so none suggested", pending)
        return {**out, "result": "waiting"}

    threads = (
        s.query(Thread)
        .filter(
            Thread.project_id.is_(None),
            Thread.automated.is_(False),
            Thread.status != "dismissed",
            Thread.last_ts >= now - timedelta(days=window_days),
            Thread.analysis_source == "llm",
        )
        .order_by(Thread.importance.desc(), Thread.last_ts.desc())
        .limit(MAX_THREADS)
        .all()
    )
    set_state(s, LAST_KEY, now.isoformat())
    out["conversations"] = len(threads)
    if len(threads) < MIN_THREADS:
        log.info("topic suggestions: only %d analysed conversations with no topic, need %d", len(threads), MIN_THREADS)
        return {**out, "result": "too_few"}

    me = get_state(s, "me") or {}
    me_domain = (me.get("email") or "@").split("@")[-1].lower()
    mine = {me_domain, *settings.internal_domains} - {""}
    clients = s.query(Client).all()
    topics = s.query(Project).all()
    rejected = list(get_state(s, REJECTED_KEY) or [])
    ids = {f"c{i}": t for i, t in enumerate(threads)}
    lines = [
        f"[{cid}] {t.title or '(no title)'} | client: "
        f"{next((c.name for c in clients if c.id == t.client_id), 'none')} | domains: {', '.join(_domains(t, mine)) or '-'}"
        f" | {(t.summary or '')[:300]}"
        for cid, t in ids.items()
    ]
    user = (
        "Existing clients: " + ("; ".join(f"{c.name} ({', '.join(c.domains or []) or 'no domains'})" for c in clients) or "none")
        + "\nExisting topics: " + ("; ".join(f"{p.name} [{p.kind}]" for p in topics) or "none")
        + "\nRejected suggestions (never propose again): " + ("; ".join(rejected) or "none")
        + f"\n\nUnassigned conversations, last {window_days} days:\n" + "\n".join(lines)
    )
    given = me.get("given") or me.get("name") or "the user"
    partners = "; ".join(p["name"] for p in settings.partners)
    system = SYSTEM.format(english=settings.english, given=given, role=org.role(me.get("title")), org=org.outside(),
                           partners=f"\nPartners ({partners}) work alongside {given}: they are never clients." if partners else "",
                           max_new=min(MAX_NEW, MAX_PENDING - pending))
    try:
        data = complete_json(system, user)
    except Exception as e:
        log.warning("topic suggestions failed: %s", str(e)[:300])
        return {**out, "result": "failed", "error": str(e)[:300]}
    added = _store(s, data, ids, clients, topics, rejected, MAX_PENDING - pending)
    proposed = len(data.get("suggestions") or []) if isinstance(data, dict) else 0
    log.info("topic suggestions: %d suggested from %d conversations (%d proposed by the model)", added, len(threads), proposed)
    return {**out, "result": "suggested" if added else "nothing_new", "suggested": added, "waiting": pending + added}


def find(window_days: int = FIND_WINDOW_DAYS) -> dict:
    """Find topics now: start a suggestion run in the background. Returns the status, or raises Busy."""
    global _asked_at
    wait = FIND_EVERY - (time.monotonic() - _asked_at) if _asked_at else 0
    if wait > 0:
        raise Busy(f"WorkStation looked for topics a moment ago. Try again in {max(1, round(wait / 60))} minute"
                   f"{'' if round(wait / 60) <= 1 else 's'}.")
    if not _running.acquire(blocking=False):
        if _find["status"] == "running":
            return status()
        raise Busy("WorkStation is looking for topics already. Try again in a minute.")
    _find.update(status="running", started_at=datetime.now(timezone.utc).isoformat(), finished_at=None, outcome=None)
    threading.Thread(target=_find_run, args=(window_days,), name="find-topics", daemon=True).start()
    return status()


def _find_run(window_days: int) -> None:
    global _asked_at
    try:
        with SessionLocal() as s:
            with llm_usage.task("topics"):
                out = suggest(s, window_days=window_days)
            s.commit()
        if out["result"] in ("suggested", "nothing_new", "failed"):  # the AI model was asked
            _asked_at = time.monotonic()
    except Exception as e:  # noqa: BLE001 - said on Topics
        log.exception("Find topics now failed")
        out = {"result": "failed", "suggested": 0, "error": str(e)[:300]}
    finally:
        _running.release()
    _find.update(status="done", finished_at=datetime.now(timezone.utc).isoformat(), outcome=out)


def status() -> dict:
    return dict(_find)


def wait_found(timeout: float = 30) -> bool:
    """Until Find topics now has finished. For tests."""
    end = time.monotonic() + timeout
    while _find["status"] == "running" and time.monotonic() < end:
        time.sleep(0.05)
    return _find["status"] != "running"


class Busy(Exception):
    """Find topics now can't start yet: the message says why and when to try again."""


def _store(s: Session, data: dict, ids: dict, clients: list[Client], topics: list[Project], rejected: list[str],
           room: int) -> int:
    taken = {p.name.lower() for p in topics} | {n.lower() for n in rejected}
    by_name = {c.name.lower(): c for c in clients}
    added = 0
    for sug in (data.get("suggestions") or [])[:MAX_NEW]:
        if added >= room or not isinstance(sug, dict):
            break
        name = str(sug.get("name") or "").strip()[:200]
        kind = sug.get("kind") if sug.get("kind") in KINDS else "engagement"
        examples = [ids[e].key for e in sug.get("examples") or [] if isinstance(e, str) and e in ids]
        if not name or name.lower() in taken or len(examples) < 2:
            continue
        client_name = str(sug.get("client") or "").strip()
        client = by_name.get(client_name.lower()) if client_name else None
        keywords = sorted({str(k).strip().lower() for k in sug.get("keywords") or [] if str(k).strip()})[:8]
        s.add(Project(
            name=name, kind=kind, keywords=keywords, domains=[], active=False, suggested=True,
            client_id=client.id if client else None,
            description=str(sug.get("description") or "").strip()[:500] or None,
            suggestion={
                "reason": str(sug.get("reason") or "").strip()[:500],
                "examples": examples[:6],
                "new_client": None if client or not client_name else {
                    "name": client_name[:200],
                    "domains": sorted({str(d).strip().lower() for d in sug.get("client_domains") or [] if "." in str(d)})[:5],
                },
            },
        ))
        taken.add(name.lower())
        added += 1
    s.flush()
    return added
