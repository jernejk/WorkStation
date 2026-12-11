"""Knowledge: what WorkStation knows about me, and how it learns.

Facts are short, plain statements ("Leads the Kestrel Copilot Cowork engagement", "Prefers Teams for
quick questions, email for anything formal"). They come from three places:

  learned     a daily reflection over recent conversations, sent messages, the calendar and my
              corrections proposes new facts and reinforces existing ones
  told        I say so (the Profile page, or "remember that..." in Ask)
  correction  inferred from what I change: dismissals, status and topic moves

Learned facts start as "proposed" and only count once I confirm them. Facts I mark "not accurate"
(rejected) are kept so they aren't proposed again. Facts that were true but no longer are ("past") are
kept as history: Ask can use them for what I used to do, but they're never treated as current.
Confirmed facts are given to Ask and to conversation analysis.

Work-related only: the reflection prompt forbids health, family, religion, politics and other personal
attributes. Everything stays in the local database; the model is pass-through.
"""

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from .calendar_kind import is_background
from . import llm_usage, org
from .config import settings
from .db import Base
from .models import BrowseDay, BrowsePage, Client, Event, Item, Note, Project, Thread
from .state import get_state, set_state

log = logging.getLogger(__name__)

CATEGORIES = {
    "role": "Role and responsibilities",
    "work": "Current work",
    "client": "Clients and accounts",
    "person": "People and relationships",
    "pattern": "How I work",
    "preference": "Preferences",
    "expertise": "Expertise",
    "style": "Writing style",
    "other": "Other",
}
STATUSES = ("proposed", "confirmed", "past", "rejected")
MAX_PAST_IN_PROFILE = 20
ORIGINS = ("learned", "told", "correction")

PROGRESS_KEY = "knowledge.progress"
BOOTSTRAP_DAYS = 90
BACK_STEP = timedelta(days=7)
FORWARD_EVERY = timedelta(hours=24)
MAX_THREADS = 80
MAX_SENT = 25
MAX_FACTS_IN_PROMPT = 160
SIMILAR = 0.75


class Fact(Base):
    __tablename__ = "fact"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(16), default="other", index=True)
    subject: Mapped[str | None] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="proposed", index=True)
    origin: Mapped[str] = mapped_column(String(16), default="learned")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    times_seen: Mapped[int] = mapped_column(Integer, default=1)
    evidence: Mapped[list] = mapped_column(JSON, default=list)  # thread keys
    meta: Mapped[dict] = mapped_column(JSON, default=dict)  # e.g. {"supersedes": id, "reason": "..."}
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Feedback(Base):
    """Something I changed by hand: a signal about what matters to me."""

    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # status | topic | client | followup (one item in a list)
    thread_key: Mapped[str] = mapped_column(String(512), index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- recording signals


def record_feedback(s: Session, t: Thread, kind: str, before, after, names: dict | None = None,
                    extra: dict | None = None) -> None:
    if before == after:
        return
    names = names or {}
    s.add(Feedback(kind=kind, thread_key=t.key, detail={
        "title": (t.title or "")[:200],
        "from": names.get(before, before),
        "to": names.get(after, after),
        "source": t.source,
        "last_sender": t.last_sender,
        **(extra or {}),
    }))


# ---------------------------------------------------------------- facts


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2}


def similar(a: str, b: str) -> float:
    """Word overlap; a short fact restated inside a longer one counts as the same fact."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    jaccard = len(ta & tb) / len(ta | tb)
    small = min(len(ta), len(tb))
    contained = len(ta & tb) / small if small >= 4 else 0.0
    return max(jaccard, 1.0 if contained >= 0.9 else 0.0)


def find_similar(s: Session, text: str, statuses=STATUSES) -> Fact | None:
    best, score = None, 0.0
    for f in s.query(Fact).filter(Fact.status.in_(statuses)):
        sc = similar(text, f.text)
        if sc > score:
            best, score = f, sc
    return best if score >= SIMILAR else None


def tell(s: Session, text: str, category: str = "other", subject: str | None = None) -> Fact:
    """Something I said is true. Confirmed straight away; replaces a near-duplicate."""
    text = text.strip()[:1000]
    category = category if category in CATEGORIES else "other"
    now = _now()
    f = find_similar(s, text)
    if f:
        f.text, f.category, f.status, f.origin = text, category, "confirmed", "told"
        f.subject = subject or f.subject
    else:
        f = Fact(text=text, category=category, subject=subject, origin="told", status="confirmed", confidence=1.0,
                 evidence=[], meta={})
        s.add(f)
    f.confirmed_at = f.updated_at = f.last_seen_at = now
    f.confidence = 1.0
    s.flush()
    return f


def profile_text(s: Session, categories: tuple[str, ...] | None = None, limit: int = 60, chars: int = 4000) -> str:
    """Confirmed facts as a compact block for prompts."""
    q = s.query(Fact).filter(Fact.status == "confirmed")
    if categories:
        q = q.filter(Fact.category.in_(categories))
    facts = q.order_by(Fact.category, Fact.confidence.desc(), Fact.times_seen.desc()).limit(limit).all()
    if not facts and (categories or not s.query(Fact).filter(Fact.status == "past").first()):
        return ""
    lines, cur = [], None
    for f in facts:
        if f.category != cur:
            cur = f.category
            lines.append(f"{CATEGORIES.get(cur, cur)}:")
        lines.append(f"- {f.text}" + (f" ({f.subject})" if f.subject and f.subject.lower() not in f.text.lower() else ""))
    past = (
        s.query(Fact).filter(Fact.status == "past").order_by(Fact.updated_at.desc()).limit(MAX_PAST_IN_PROFILE).all()
        if not categories else []
    )
    if past:
        lines.append("No longer true (history only, never current):")
        lines += [f"- {f.text}" + (f" (ended {f.meta['ended']})" if (f.meta or {}).get("ended") else "") for f in past]
    out = "\n".join(lines)
    return out[:chars]


# ---------------------------------------------------------------- reflection

SYSTEM = """You are WorkStation, building an understanding of {given}{role} so you can
help with their work over time: who they are at work, what they're responsible for, the clients and
people they deal with, how they work, what they care about, what they're good at, and how they write.

You get a slice of recent work (conversations with summaries, messages {given} sent, meetings, and
changes {given} made by hand) plus what you already know. Propose NEW facts, and REINFORCE, UPDATE or
CONTRADICT known ones.

Rules:
- Work only. NEVER record or infer health, disability, family, relationships, religion, politics,
  finances, location/travel plans or other personal attributes, even if they appear in the material.
- Each fact is one short, specific, durable sentence about {given} ("Leads the Kestrel Copilot Cowork
  engagement", "Usually replies to Penny Lam in Teams within the hour", "Writes short, direct emails
  that open with the answer"). Third person, present tense, no "{given} is…" boilerplate needed.
- Durable means likely to still be true next month. Skip one-off events and today's to-dos.
- Only what the material supports. Give the conversation ids that show it as evidence.
- Work patterns (meeting load, focus time, after-hours work, reply times) support "pattern" facts such as
  "Usually replies in Teams within minutes" or "Often works into the evening", only if they hold over weeks.
- Notes I wrote and what I keep open in the browser show what I work on, the tools I use and what I
  research. Use them for durable patterns and expertise, never for one-off browsing.
- Hand-made changes are strong signals: repeated dismissals of a kind of mail is a preference;
  moving conversations to a topic says what that topic covers.
- Don't repeat known, past or not-accurate facts. If a slice adds support for a known fact, reinforce it.
- Past facts were true once and aren't now (e.g. a finished engagement). Never propose them again as
  current. If the material shows a confirmed fact has stopped being true, CONTRADICT it and say why.
- Categories: role, work, client, person, pattern, preference, expertise, style, other.
- At most 8 new facts per slice. Fewer, better facts beat many weak ones. {english}.

Respond with JSON only:
{{"new": [{{"category": "...", "subject": "person, client or topic name, or null", "text": "...",
           "confidence": 0.0-1.0, "evidence": ["c1"]}}],
  "reinforce": [{{"id": 12, "evidence": ["c3"]}}],
  "update": [{{"id": 12, "text": "better wording or corrected fact", "reason": "..."}}],
  "contradict": [{{"id": 12, "reason": "..."}}]}}"""


def _progress(s: Session) -> dict:
    return dict(get_state(s, PROGRESS_KEY) or {})


def is_running(p: dict, now: datetime | None = None) -> bool:
    """A 'Learn now' in progress; stale after 10 minutes in case it died."""
    since = p.get("running_since")
    return bool(since) and (now or _now()) - datetime.fromisoformat(since) < timedelta(minutes=10)


def status(s: Session) -> dict:
    p = _progress(s)
    floor = p.get("bootstrap_floor")
    back = p.get("back_until")
    counts = {st: s.query(Fact).filter(Fact.status == st).count() for st in STATUSES}
    return {
        "enabled": settings.llm_enabled,
        "last_run": p.get("last_run"),
        "last_result": p.get("last_result"),
        "learned_back_to": back,
        "bootstrap_floor": floor,
        "bootstrap_done": bool(floor and back and back <= floor),
        "running": is_running(p),
        "counts": counts,
    }


def _window(p: dict, now: datetime, force: bool) -> tuple[datetime, datetime, str] | None:
    """Next slice to learn from: anything new since the last forward pass (daily), else one more week
    of history until BOOTSTRAP_DAYS are covered."""
    fwd = datetime.fromisoformat(p["forward_until"])
    if now - fwd >= (timedelta(hours=1) if force else FORWARD_EVERY):
        return fwd, now, "forward"
    back, floor = datetime.fromisoformat(p["back_until"]), datetime.fromisoformat(p["bootstrap_floor"])
    if back > floor:
        return max(floor, back - BACK_STEP), back, "back"
    return None


def reflect(s: Session, now: datetime | None = None, force: bool = False, complete=None, manual: bool = False) -> dict:
    """Learn from one slice of work. Safe to call every run: it only does something when a slice is due."""
    if not settings.llm_enabled:
        return {}
    now = now or _now()
    p = _progress(s)
    if is_running(p, now) and not manual:
        return {}  # "Learn now" has it
    if "forward_until" not in p:
        p.update(forward_until=now.isoformat(), back_until=now.isoformat(),
                 bootstrap_floor=(now - timedelta(days=BOOTSTRAP_DAYS)).isoformat())
    win = _window(p, now, force)
    if not win:
        return {}
    lo, hi, direction = win
    payload, ids = _material(s, lo, hi, direction == "forward")
    result: dict = {"window": [lo.isoformat(), hi.isoformat()], "direction": direction, "slices": 1}
    if payload:
        if complete is None:
            from .analyse import complete_json as complete
        me = get_state(s, "me") or {}
        given = me.get("given") or (me.get("name") or "the user").split(" ")[0]
        system = SYSTEM.format(english=settings.english, given=given, role=org.role(me.get("title")))
        if note := org.prompt_note(given):
            system += "\n\n" + note
        try:
            with llm_usage.task("learning", background=not manual):
                data = complete(system, payload)
        except Exception as e:
            log.warning("knowledge reflection failed: %s", str(e)[:300])
            result["error"] = str(e)[:300]
            p.update(last_run=now.isoformat(), last_result=result)
            set_state(s, PROGRESS_KEY, p)
            return {"knowledge_error": 1}
        result.update(_apply(s, data, ids, now, from_feedback=direction == "forward"))
    if direction == "forward":
        p["forward_until"] = hi.isoformat()
    else:
        p["back_until"] = lo.isoformat()
    p.update(last_run=now.isoformat(), last_result=result)
    set_state(s, PROGRESS_KEY, p)
    s.flush()
    return {f"knowledge_{k}": v for k, v in result.items() if isinstance(v, int)}


def _material(s: Session, lo: datetime, hi: datetime, with_feedback: bool) -> tuple[str, dict[str, str]]:
    topics = {p.id: p for p in s.query(Project).all()}
    clients = {c.id: c.name for c in s.query(Client).all()}
    threads = (
        s.query(Thread)
        .filter(Thread.automated.is_(False), Thread.last_ts >= lo, Thread.last_ts < hi, Thread.summary.isnot(None),
                Thread.analysis_source == "llm")
        .order_by(Thread.importance.desc(), Thread.last_ts.desc())
        .limit(MAX_THREADS)
        .all()
    )
    sent = (
        s.query(Item)
        .filter(Item.from_me.is_(True), Item.ts >= lo, Item.ts < hi, Item.body.isnot(None))
        .order_by(Item.ts.desc())
        .limit(MAX_SENT * 3)
        .all()
    )
    sent = [i for i in sent if len((i.body or "").strip()) > 40][:MAX_SENT]
    events = (
        s.query(Event)
        .filter(Event.start >= lo, Event.start < hi, Event.cancelled.is_(False), Event.personal.is_(False))
        .order_by(Event.start)
        .all()
    )
    events = [e for e in events if not is_background(e)]
    feedback = (
        s.query(Feedback).filter(Feedback.created_at >= lo, Feedback.created_at < hi).order_by(Feedback.created_at).all()
        if with_feedback else []
    )
    notes = (
        s.query(Note).filter(Note.modified_at >= lo, Note.modified_at < hi, Note.text.isnot(None))
        .order_by(Note.modified_at.desc()).limit(12).all()
    )
    browsed = (
        s.query(BrowsePage).filter(BrowsePage.last_seen >= lo, BrowsePage.last_seen < hi, BrowsePage.kind != "web")
        .order_by(BrowsePage.visits.desc()).limit(40).all()
    )
    sites = (
        s.query(BrowseDay.domain, func.sum(BrowseDay.visits), func.sum(BrowseDay.seconds))
        .filter(BrowseDay.day >= lo.date(), BrowseDay.day < hi.date()).group_by(BrowseDay.domain)
        .order_by(func.sum(BrowseDay.visits).desc()).limit(15).all()
    )
    if not threads and not sent and not feedback and not notes and not browsed:
        return "", {}

    ids = {f"c{i}": t.key for i, t in enumerate(threads)}
    from .followup import open_lists  # followup imports this module

    lists = open_lists(s, threads)  # leaves out what I've marked done, no longer needed or on hold
    conv = []
    for cid, t in zip(ids, threads):
        topic = topics.get(t.project_id)
        where = " · ".join(x for x in [clients.get(t.client_id), f"{topic.name} ({topic.kind})" if topic else None] if x)
        loops = []
        if lists[t.key]["asks"]:
            loops.append("asked of me: " + "; ".join(a.get("text", "") for a in lists[t.key]["asks"][:3]))
        if lists[t.key]["mine"]:
            loops.append("I said I'd: " + "; ".join(a.get("text", "") for a in lists[t.key]["mine"][:3]))
        if t.decisions:
            loops.append("decided: " + "; ".join(d for d in t.decisions[:2] if isinstance(d, str)))
        people = ", ".join(sorted({p.get("name") or p.get("email") for p in (t.participants or [])[:8] if p}))
        conv.append(f"[{cid}] {t.title or '(no title)'} | {t.source} | {where or 'unfiled'} | status {t.status}"
                    f" | with {people or '?'}\n  {(t.summary or '')[:400]}" + (f"\n  {' | '.join(loops)[:400]}" if loops else ""))
    msgs = [f"- [{i.source}, {_aware(i.ts).strftime('%a %H:%M UTC')}] {re.sub(r'\s+', ' ', i.body.strip())[:300]}" for i in sent]
    by_org = sum(1 for e in events if e.organizer_email and e.organizer_email.lower() == ((get_state(s, 'me') or {}).get('email') or '').lower())
    cal = (f"{len(events)} meetings ({by_org} organised by me). Subjects: "
           + "; ".join((e.subject or "")[:60] for e in events[:30])) if events else "No meetings."
    fb = [f"- {f.kind}: " + (f"'{f.detail['item']}' ({f.detail.get('list')}) in " if f.detail.get("item") else "")
          + f"'{f.detail.get('title')}' from {f.detail.get('from')} to {f.detail.get('to')}"
          + (f" (by {f.detail['by']})" if f.detail.get("by") == "WorkStation" else "")
          + (f" — my reason: \"{f.detail['explanation']}\"" if f.detail.get("explanation") else "") for f in feedback[:40]]

    known = (
        s.query(Fact).filter(Fact.status.in_(("confirmed", "proposed")))
        .order_by(Fact.status, Fact.times_seen.desc()).limit(MAX_FACTS_IN_PROMPT).all()
    )
    rejected = s.query(Fact).filter(Fact.status == "rejected").order_by(Fact.updated_at.desc()).limit(50).all()
    past = s.query(Fact).filter(Fact.status == "past").order_by(Fact.updated_at.desc()).limit(50).all()
    parts = [
        f"Slice: {lo.strftime('%Y-%m-%d')} to {hi.strftime('%Y-%m-%d')}",
        "Known facts (id, status, category: text):\n" + ("\n".join(
            f"{f.id} {f.status} {f.category}: {f.text}" for f in known) or "none yet"),
        "Not accurate (never propose again):\n" + ("\n".join(f"- {f.text}" for f in rejected) or "none"),
        "Past facts (were true, no longer; never propose as current):\n" + ("\n".join(f"- {f.text}" for f in past) or "none"),
        "Conversations:\n" + ("\n".join(conv) or "none"),
        "Messages I sent (samples):\n" + ("\n".join(msgs) or "none"),
        "Calendar: " + cal,
    ]
    if fb:
        parts.append("Changes I made by hand:\n" + "\n".join(fb))
    if notes:
        parts.append("My OneNote pages (notes I wrote):\n" + "\n".join(
            f"- {n.notebook} › {n.section or ''} › {n.title}: {re.sub(r'\s+', ' ', (n.text or '')).strip()[:350]}" for n in notes))
    if with_feedback:  # the daily forward pass: how the last month looked, for durable habits
        try:
            from .patterns import summary_text

            parts.append("My work patterns (computed from calendar, messages and browser):\n" + summary_text(s, 4))
        except Exception:  # never let a patterns problem stop learning
            log.exception("work patterns for learning failed")
    if browsed or sites:
        parts.append("What I had open in my work browser (documents, sites, apps, searches; visits):\n" + "\n".join(
            f"- {b.kind}: {(b.name or b.title or b.domain)[:120]} ({b.visits})" for b in browsed)
            + ("\nSites I spend most time in: " + "; ".join(f"{d} ({int(v or 0)} visits, {int((sec or 0) / 60)} min)"
                                                          for d, v, sec in sites) if sites else ""))
    return "\n\n".join(parts), ids


def _apply(s: Session, data: dict, ids: dict[str, str], now: datetime, from_feedback: bool) -> dict:
    out = {"new": 0, "reinforced": 0, "updated": 0, "contradicted": 0}
    known = {f.id: f for f in s.query(Fact).all()}

    def evidence(refs) -> list[str]:
        return [ids[r] for r in refs or [] if isinstance(r, str) and r in ids]

    for n in (data.get("new") or [])[:8]:
        if not isinstance(n, dict) or not str(n.get("text") or "").strip():
            continue
        text = str(n["text"]).strip()[:500]
        ev = evidence(n.get("evidence"))
        dup = find_similar(s, text)
        if dup:
            if dup.status not in ("rejected", "past"):
                _reinforce(dup, ev, now)
                out["reinforced"] += 1
            continue
        try:
            conf = max(0.0, min(1.0, float(n.get("confidence") or 0.5)))
        except (TypeError, ValueError):
            conf = 0.5
        category = n.get("category") if n.get("category") in CATEGORIES else "other"
        s.add(Fact(category=category, subject=(str(n.get("subject")).strip()[:200] if n.get("subject") else None),
                   text=text, status="proposed", origin="correction" if from_feedback and not ev else "learned",
                   confidence=conf, times_seen=1, evidence=ev[:10], meta={}, created_at=now, updated_at=now,
                   last_seen_at=now))
        s.flush()
        out["new"] += 1
    for r in data.get("reinforce") or []:
        f = known.get(r.get("id")) if isinstance(r, dict) else None
        if f and f.status not in ("rejected", "past"):
            _reinforce(f, evidence(r.get("evidence")), now)
            out["reinforced"] += 1
    for u in data.get("update") or []:
        f = known.get(u.get("id")) if isinstance(u, dict) else None
        text = str((u or {}).get("text") or "").strip()[:500] if isinstance(u, dict) else ""
        if not f or not text or f.status in ("rejected", "past") or similar(text, f.text) > 0.95:
            continue
        if f.status == "proposed":
            f.text, f.updated_at = text, now
        else:  # never silently rewrite something I confirmed: propose the change instead
            s.add(Fact(category=f.category, subject=f.subject, text=text, status="proposed", origin="learned",
                       confidence=f.confidence, evidence=list(f.evidence or []), created_at=now, updated_at=now,
                       last_seen_at=now, meta={"supersedes": f.id, "reason": str(u.get("reason") or "")[:300]}))
        out["updated"] += 1
    for c in data.get("contradict") or []:
        f = known.get(c.get("id")) if isinstance(c, dict) else None
        if f and f.status == "confirmed":
            f.meta = {**(f.meta or {}), "disputed": str(c.get("reason") or "")[:300], "disputed_at": now.isoformat()}
            out["contradicted"] += 1
    s.flush()
    return out


def _reinforce(f: Fact, ev: list[str], now: datetime) -> None:
    f.times_seen = (f.times_seen or 1) + 1
    f.last_seen_at = now
    f.confidence = min(0.95 if f.origin != "told" else 1.0, (f.confidence or 0.5) + 0.05)
    f.evidence = list(dict.fromkeys(list(f.evidence or []) + ev))[-10:]
