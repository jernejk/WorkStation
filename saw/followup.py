"""Follow-ups: each item in Asked of me, I said I'd and Waiting on others, kept as a row of its own.

Analysis rewrites a conversation's lists (thread.asks, my_commitments, their_commitments) every time it reads it.
A follow-up row carries an item across those rewrites, so what I decide about one item (done, no longer needed,
on hold) sticks while the conversation stays open. Rows are matched to the latest list by their wording: the same
text, or close enough (knowledge.similar). An item the latest analysis no longer lists is marked gone (gone_at),
and comes back with its state if it's listed again.

Later steps add states WorkStation proposes or sets itself (proposed, tidied, merged, not_yet), with the evidence
in `proposal` and duplicates pointing at `merged_into`.
"""

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, func, or_
from sqlalchemy.orm import Mapped, Session, mapped_column

from .actions import BY, ActionLog, record
from .copilot_prompt import kind_of
from .db import Base
from .knowledge import Feedback, record_feedback, similar
from .models import Thread
from .state import get_state, set_state

log = logging.getLogger(__name__)

SINCE_KEY = "followups_since"  # when follow-up tracking started (ISO time)

# Which thread field each list comes from, and which key names the person.
LISTS = {"asks": ("asks", "from"), "mine": ("my_commitments", None), "theirs": ("their_commitments", "who")}
STATES = ("open", "done", "not_needed", "on_hold")  # what I can set an item to
ALL_STATES = STATES + ("proposed", "tidied", "merged")  # ...and what WorkStation can (followup_rules)
HIDDEN = ("done", "not_needed", "on_hold")  # states I set that take an item off the lists
SHOWN = ("open", "proposed")  # states that keep an item on the lists (proposed: with a question about it)
TIDIED = ("tidied", "merged")  # taken off the lists by WorkStation, shown under "Tidied for you"
STATE_NAMES = {"open": "open", "done": "done", "not_needed": "no longer needed", "on_hold": "on hold",
               "proposed": "asked about", "tidied": "tidied", "merged": "merged"}
LABELS = {"asks": "Asked of me", "mine": "I said I'd", "theirs": "Waiting on others"}
MATCH = 0.6
UNDO_WINDOW = timedelta(minutes=10)  # changing my mind within this undoes the feedback too


class Followup(Base):
    __tablename__ = "followup"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    list: Mapped[str] = mapped_column(String(8))  # asks | mine | theirs
    thread_key: Mapped[str] = mapped_column(String(512), index=True)
    text: Mapped[str] = mapped_column(Text)  # latest wording
    person: Mapped[str | None] = mapped_column(String(320))  # who asked (asks) or who said they would (theirs)
    due: Mapped[str | None] = mapped_column(Text)
    copilot: Mapped[str | None] = mapped_column(String(8))  # chat | cowork
    minutes: Mapped[int | None] = mapped_column(Integer)  # the analysis's rough estimate (asks and mine)
    focus: Mapped[bool | None] = mapped_column(Boolean)  # needs uninterrupted time
    fingerprint: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, default=0)  # order in the latest list
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    gone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(16), default="open", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(8))  # me | auto
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proposal: Mapped[dict | None] = mapped_column(JSON)
    merged_into: Mapped[int | None] = mapped_column(ForeignKey("followup.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def fingerprint(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))[:500]


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _items(t: Thread, lst: str) -> list[dict]:
    field, who = LISTS[lst]
    out = []
    for a in getattr(t, field) or []:
        if isinstance(a, dict) and isinstance(a.get("text"), str) and a["text"].strip():
            due = a.get("due")
            out.append({
                "text": a["text"].strip(),
                "person": (str(a.get(who) or "").strip()[:320] or None) if who else None,
                "due": str(due).strip() if due not in (None, "") else None,
                "copilot": kind_of(a) if lst != "theirs" else None,
                "minutes": a.get("minutes") if lst != "theirs" and isinstance(a.get("minutes"), int) else None,
                "focus": a.get("focus") if lst != "theirs" and isinstance(a.get("focus"), bool) else None,
            })
    return out


def _set(row: Followup, **values) -> bool:
    changed = False
    for k, v in values.items():
        old = getattr(row, k)
        if isinstance(v, datetime) or isinstance(old, datetime):
            same = _aware(old) == _aware(v)
        else:
            same = old == v
        if not same:
            setattr(row, k, v)
            changed = True
    return changed


def _sync_list(s: Session, t: Thread, lst: str, rows: list[Followup], seen: datetime) -> int:
    """Carry rows forward onto the thread's current list; returns how many rows were added or changed."""
    items = _items(t, lst)
    fps = [fingerprint(a["text"]) for a in items]
    pairs = []
    for i, a in enumerate(items):
        for r in rows:
            score = 2.0 if r.fingerprint == fps[i] else similar(a["text"], r.text)
            if score >= MATCH:
                pairs.append((-score, r.gone_at is not None, r.id or 0, i, r))
    pairs.sort(key=lambda p: p[:3])  # best match first; rows still listed, then older rows, win ties
    taken_items: set[int] = set()
    taken_rows: set[int] = set()
    changes = 0
    for *_, i, r in pairs:
        if i in taken_items or id(r) in taken_rows:
            continue
        taken_items.add(i)
        taken_rows.add(id(r))
        a = items[i]
        changes += _set(r, text=a["text"], fingerprint=fps[i], person=a["person"], due=a["due"], copilot=a["copilot"],
                        minutes=a["minutes"], focus=a["focus"], position=i, last_seen=seen, gone_at=None)
    for i, a in enumerate(items):
        if i not in taken_items:
            s.add(Followup(list=lst, thread_key=t.key, text=a["text"], fingerprint=fps[i], person=a["person"],
                           due=a["due"], copilot=a["copilot"], minutes=a["minutes"], focus=a["focus"], position=i,
                           first_seen=seen, last_seen=seen, state="open"))
            changes += 1
    for r in rows:
        if id(r) not in taken_rows and r.gone_at is None:
            r.gone_at = seen
            changes += 1
    return changes


def sync_threads(s: Session, threads: list[Thread], now: datetime | None = None) -> int:
    """Bring follow-up rows in line with these threads' lists. Idempotent: unchanged threads write nothing.

    An item is "seen" when its thread was last analysed, so running this again without a new analysis changes nothing.
    """
    if not threads:
        return 0
    now = now or datetime.now(timezone.utc)
    threads = list({t.key: t for t in threads}.values())
    by_thread: dict[str, list[Followup]] = {}
    keys = [t.key for t in threads]
    for i in range(0, len(keys), 500):
        for r in s.query(Followup).filter(Followup.thread_key.in_(keys[i:i + 500])):
            by_thread.setdefault(r.thread_key, []).append(r)
    changes = 0
    for t in threads:
        seen = _aware(t.analysed_at) or now
        rows = by_thread.get(t.key, [])
        for lst in LISTS:
            changes += _sync_list(s, t, lst, [r for r in rows if r.list == lst], seen)
    return changes


def sync_all(s: Session) -> int:
    """At start-up: rows for every conversation with something listed (or rows still showing), and none for
    conversations that no longer exist."""
    if get_state(s, SINCE_KEY) is None:
        # When tracking started, for Work patterns (saw/plate.py): rows made now are backfilled, not new.
        first = s.query(func.min(Followup.created_at)).scalar()
        set_state(s, SINCE_KEY, (_aware(first) or datetime.now(timezone.utc)).isoformat())
    have =  {k for (k,) in s.query(Followup.thread_key).filter(Followup.gone_at.is_(None)).distinct()}
    threads = [t for t in s.query(Thread) if t.key in have or t.asks or t.my_commitments or t.their_commitments]
    changes = sync_threads(s, threads)
    known = {k for (k,) in s.query(Thread.key)}
    orphans = {k for (k,) in s.query(Followup.thread_key).distinct()} - known
    if orphans:
        gone = [i for (i,) in s.query(Followup.id).filter(Followup.thread_key.in_(orphans))]
        # The log keeps its own copy of the item; unlink it so a reused id can't point it at another item.
        for i in range(0, len(gone), 500):
            s.query(ActionLog).filter(ActionLog.followup_id.in_(gone[i:i + 500])).update(
                {ActionLog.followup_id: None}, synchronize_session=False)
    for k in orphans:
        s.query(Followup).filter(Followup.thread_key == k).delete(synchronize_session=False)
    if changes or orphans:
        log.info("follow-ups: %d rows added or changed, %d gone conversations cleared", changes, len(orphans))
    return changes


def decide(s: Session, f: Followup, state: str, by: str = "me", now: datetime | None = None, action: str = "changed",
           about=None, reason: str | None = None, evidence: list | None = None, merged_into: int | None = None):
    """Set an item's state and log it (Done for you). What I decide is recorded as feedback for the nightly
    learning; undoing it straight away takes that back instead of recording both. Returns the log entry, or None if
    the item was already in that state.

    Every change of state goes through here, so Asked of me, its Undo, and Done for you all behave the same.
    `merged_into` is the item a merged one was folded into; leaving "merged" clears it."""
    if state not in ALL_STATES:
        raise ValueError(f"Unknown state: {state}")
    if state == f.state:
        return None
    now = now or datetime.now(timezone.utc)
    before, decided_at = f.state, _aware(f.decided_at)
    if state == "merged" and merged_into is None:
        # Redoing a merge (undoing its undo): fold it back into the same item.
        last = (s.query(ActionLog).filter(ActionLog.followup_id == f.id, ActionLog.action == "merged")
                .order_by(ActionLog.id.desc()).first())
        merged_into = ((last.subject or {}).get("merged_into") if last else None) or f.merged_into
    f.state, f.decided_by, f.decided_at = state, by, now
    f.merged_into = merged_into if state == "merged" else None
    entry = record(s, action, BY.get(by, by), f, before, state, reason=reason, evidence=evidence, about=about, now=now)
    if state == "merged":
        entry.subject = {**(entry.subject or {}), "merged_into": merged_into}
    t = s.get(Thread, f.thread_key) if by == "me" else None
    if t is None:
        return entry
    names = STATE_NAMES
    recent = next((x for x in s.query(Feedback).filter(Feedback.kind == "followup", Feedback.thread_key == f.thread_key)
                   .order_by(Feedback.id.desc()).limit(20) if (x.detail or {}).get("followup_id") == f.id), None)
    if (recent and decided_at and now - decided_at <= UNDO_WINDOW
            and recent.detail.get("from") == names.get(state) and recent.detail.get("to") == names.get(before)
            and not recent.detail.get("explanation")):
        s.delete(recent)
        return entry
    record_feedback(s, t, "followup", before, state, names,
                    extra={"item": f.text[:200], "list": LABELS.get(f.list, f.list), "followup_id": f.id})
    return entry


def hidden_items(s: Session, keys: list[str]) -> dict[tuple[str, str, str], str]:
    """(thread_key, list, fingerprint) -> state, for listed items that are off the lists (marked done, no longer
    needed or on hold, or folded into another item), for the places that read a thread's lists directly."""
    out: dict[tuple[str, str, str], str] = {}
    keys = list(dict.fromkeys(keys))
    for i in range(0, len(keys), 500):
        q = s.query(Followup.thread_key, Followup.list, Followup.fingerprint, Followup.state, Followup.merged_into).filter(
            Followup.thread_key.in_(keys[i:i + 500]), Followup.gone_at.is_(None),
            or_(Followup.state.notin_(SHOWN), Followup.merged_into.isnot(None)))
        out.update(((k, lst, fp), "merged" if merged else state) for k, lst, fp, state, merged in q)
    return out


def is_hidden(hidden, key: str, lst: str, item) -> bool:
    return isinstance(item, dict) and (key, lst, fingerprint(item.get("text") or "")) in hidden


def open_lists(s: Session, threads: list[Thread]) -> dict[str, dict[str, list[dict]]]:
    """Each conversation's lists (asks, mine, theirs) as analysis wrote them, less the items I've put aside.

    The same items as the open follow-up rows, in the same order, but in the shape the thread's own lists use, so
    Wrap up my day, Ask and meeting prep can keep reading them as before. A thread not yet synced shows everything.
    """
    aside = hidden_items(s, [t.key for t in threads])
    return {t.key: {lst: [a for a in getattr(t, field) or [] if isinstance(a, dict) and not is_hidden(aside, t.key, lst, a)]
                    for lst, (field, _) in LISTS.items()} for t in threads}


def marked_lists(aside: dict, t: Thread) -> dict[str, list]:
    """A conversation's lists in full, for views of the conversation itself: items put aside stay, with their state."""
    out = {}
    for lst, (field, _) in LISTS.items():
        out[field] = [{**a, "state": aside[(t.key, lst, fingerprint(a.get("text") or ""))]}
                      if is_hidden(aside, t.key, lst, a) else a for a in getattr(t, field) or []]
    return out
