"""Done for you: a log of what's been done to my items, by WorkStation or by me, so any of it can be undone.

Every change to a follow-up item's state is logged (the buttons in Asked of me now; what WorkStation tidies or
suggests itself in later steps), with WorkStation's reason and evidence when it acted. Undo and Change to… go
through followup.decide, the same path as the buttons in Asked of me, so the item, the log and the feedback for
the nightly learning stay in step.

The log isn't tied to follow-ups: `subject` says what an entry is about and keeps the item's wording and
conversation even after the item itself has gone, so other automatic actions can use it later.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base
from .knowledge import Feedback
from .models import Thread

ACTORS = ("workstation", "me")
ACTIONS = ("tidied", "merged", "proposed", "confirmed", "undone", "changed", "explained", "switched",
           "drafted", "posted", "booked", "unbooked")  # switched: the AI model; drafted: an email draft saved in
#                                  Outlook; posted: a Teams reply (saw/drafts.py); booked / unbooked: a block of time on
#                                  my calendar, and deleting it later (saw/schedule.py)
BY = {"me": "me", "auto": "workstation"}  # followup.decided_by -> actor


class ActionError(Exception):
    """Something the person asked for that can't be done; `status` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class ActionLog(Base):
    __tablename__ = "action_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(16))  # workstation | me
    action: Mapped[str] = mapped_column(String(16), index=True)  # see ACTIONS
    followup_id: Mapped[int | None] = mapped_column(ForeignKey("followup.id", ondelete="SET NULL"), index=True)
    # What it's about, kept if the item goes: {"kind": "followup", "text", "list", "thread_key", "title", "source"}
    subject: Mapped[dict | None] = mapped_column(JSON)
    from_state: Mapped[str | None] = mapped_column(String(16))
    to_state: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list | None] = mapped_column(JSON)  # [{"quote", "who", "when", "thread_key", "title"}]
    note: Mapped[str | None] = mapped_column(Text)  # my explanation
    about_id: Mapped[int | None] = mapped_column(ForeignKey("action_log.id", ondelete="SET NULL"), index=True)


def subject_of(s: Session, f) -> dict:
    t = s.get(Thread, f.thread_key)
    return {"kind": "followup", "text": f.text, "list": f.list, "thread_key": f.thread_key,
            "title": t.title if t else None, "source": t.source if t else None}


def record(s: Session, action: str, actor: str, f=None, from_state: str | None = None, to_state: str | None = None,
           reason: str | None = None, evidence: list | None = None, note: str | None = None,
           about: ActionLog | None = None, subject: dict | None = None, now: datetime | None = None) -> ActionLog:
    if action not in ACTIONS or actor not in ACTORS:
        raise ValueError(f"Unknown action or actor: {action}, {actor}")
    entry = ActionLog(at=now or datetime.now(timezone.utc), actor=actor, action=action,
                      followup_id=f.id if f is not None else None,
                      subject=subject or (subject_of(s, f) if f is not None else None),
                      from_state=from_state, to_state=to_state, reason=reason, evidence=evidence, note=note,
                      about_id=about.id if about is not None else None)
    s.add(entry)
    s.flush()
    return entry


def _item(s: Session, entry: ActionLog):
    from .followup import Followup

    f = s.get(Followup, entry.followup_id) if entry.followup_id else None
    if f is None:
        raise ActionError("That item no longer exists: its conversation has gone.", 410)
    return f


def can_undo(entry: ActionLog, current: str | None) -> bool:
    """Only a change of state can be undone, and only while the item is still as that change left it."""
    return bool(entry.followup_id and entry.from_state and entry.to_state and entry.from_state != entry.to_state
                and current == entry.to_state)


def undo(s: Session, entry: ActionLog, now: datetime | None = None) -> ActionLog:
    """Put the item back as it was before this entry. Undoing an undo redoes it."""
    from .followup import decide

    if not (entry.from_state and entry.to_state) or entry.from_state == entry.to_state:
        raise ActionError("There's nothing to undo here.", 400)
    f = _item(s, entry)
    if f.state != entry.to_state:
        raise ActionError("It's been changed since, so there's nothing to undo. Use Change to… instead.")
    return decide(s, f, entry.from_state, by="me", now=now, action="undone", about=entry)


def change(s: Session, entry: ActionLog, state: str, now: datetime | None = None) -> ActionLog:
    """Set the item this entry is about to another state."""
    from .followup import STATE_NAMES, STATES, decide

    if state not in STATES:
        raise ActionError(f"Unknown state: {state}", 422)
    f = _item(s, entry)
    if f.state == state:
        raise ActionError(f"It's already {STATE_NAMES.get(state, state)}.", 400)
    return decide(s, f, state, by="me", now=now, action="changed", about=entry)


def explain(s: Session, entry: ActionLog, note: str, now: datetime | None = None) -> ActionLog:
    """Say why (or why not). Kept on the entry, logged, and passed to the nightly learning as feedback, even if the
    item or its conversation has since gone."""
    from .followup import LABELS, STATE_NAMES, Followup

    note = (note or "").strip()[:2000]
    if not note:
        raise ActionError("Write an explanation first.", 422)
    if entry.action == "explained":
        raise ActionError("Add the explanation to the change itself.", 400)
    f = s.get(Followup, entry.followup_id) if entry.followup_id else None
    sub = entry.subject or (subject_of(s, f) if f else {})
    entry.note = note
    out = record(s, "explained", "me", f, entry.from_state, entry.to_state, note=note, about=entry,
                 subject=sub, now=now)
    t = s.get(Thread, sub.get("thread_key")) if sub.get("thread_key") else None
    s.add(Feedback(kind="followup", thread_key=sub.get("thread_key") or "", detail={
        "title": (sub.get("title") or (t.title if t else "") or "")[:200],
        "from": STATE_NAMES.get(entry.from_state, entry.from_state),
        "to": STATE_NAMES.get(entry.to_state, entry.to_state),
        "source": sub.get("source") or (t.source if t else None),
        "last_sender": t.last_sender if t else None,
        "item": (sub.get("text") or "")[:200],
        "list": LABELS.get(sub.get("list"), sub.get("list")),
        "followup_id": entry.followup_id,
        "by": "WorkStation" if entry.actor == "workstation" else "me",
        "explanation": note[:500],
    }))
    return out
