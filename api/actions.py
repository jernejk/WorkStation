"""Done for you endpoints: the log of what's been done to my items, with undo, change and explain."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from saw import actions as act
from saw.actions import ActionError, ActionLog
from saw.db import SessionLocal
from saw.followup import LABELS, Followup
from saw.models import Thread

router = APIRouter(prefix="/api/actions")
MAX_PAGE = 1000


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def entries_out(s: Session, entries: list[ActionLog]) -> list[dict]:
    fids = {e.followup_id for e in entries if e.followup_id}
    items = {f.id: f for f in s.query(Followup).filter(Followup.id.in_(fids))} if fids else {}
    keys = {(e.subject or {}).get("thread_key") for e in entries} - {None}
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_(keys))} if keys else {}
    ids = [e.id for e in entries]
    undone_by = {}
    if ids:
        # A block taken off the calendar later (Delete block, "unbooked") is as done with as one undone.
        for u in (s.query(ActionLog).filter(ActionLog.about_id.in_(ids), ActionLog.action.in_(("undone", "unbooked")))
                  .order_by(ActionLog.id)):
            undone_by[u.about_id] = u.id
    out = []
    for e in entries:
        sub = e.subject or {}
        f = items.get(e.followup_id)
        t = threads.get(sub.get("thread_key"))
        lst = f.list if f else sub.get("list")
        out.append({
            "id": e.id, "at": _iso(e.at), "actor": e.actor, "action": e.action, "kind": sub.get("kind") or "followup",
            # Entries not about a follow-up (an AI model switch) show what they're about instead of an item.
            "subject": sub if sub.get("kind") not in (None, "followup") else None,
            "from_state": e.from_state, "to_state": e.to_state, "reason": e.reason, "evidence": e.evidence or [],
            "note": e.note, "about_id": e.about_id, "undone_by": undone_by.get(e.id),
            # How keen the done-check was, and how sure the model was, when WorkStation suggested it (#188).
            "check": sub.get("check"),
            "can_undo": act.can_undo(e, f.state if f else None),
            "item": {
                "id": e.followup_id if f else None, "text": f.text if f else sub.get("text"), "list": lst,
                "list_label": LABELS.get(lst, lst), "thread": sub.get("thread_key") if t else None,
                "title": t.title if t else sub.get("title"), "source": t.source if t else sub.get("source"),
                "state": f.state if f else None, "gone": f is None or f.gone_at is not None, "exists": f is not None,
            },
        })
    return out


@router.get("")
def list_actions(list: str | None = None, action: str | None = None, who: str | None = None, limit: int = 50,
                 offset: int = 0, s: Session = Depends(db)):
    """Newest first. Explanations show on the entry they explain, so they're only listed when asked for."""
    q = s.query(ActionLog)
    if list:
        q = q.filter(ActionLog.subject["list"].as_string() == list)
    if action:
        q = q.filter(ActionLog.action == action)
    else:
        q = q.filter(ActionLog.action != "explained")
    if who in act.ACTORS:
        q = q.filter(ActionLog.actor == who)
    total = q.with_entities(func.count(ActionLog.id)).scalar() or 0
    limit, offset = max(1, min(limit, MAX_PAGE)), max(0, offset)
    rows = q.order_by(ActionLog.at.desc(), ActionLog.id.desc()).offset(offset).limit(limit).all()
    return {"actions": entries_out(s, rows), "total": total, "has_more": offset + len(rows) < total}


def _entry(s: Session, aid: int) -> ActionLog:
    e = s.get(ActionLog, aid)
    if not e:
        raise HTTPException(404, "Not found")
    return e


def _done(s: Session, e: ActionLog) -> dict:
    s.commit()
    return entries_out(s, [e])[0]


@router.post("/{aid}/undo")
def undo_action(aid: int, s: Session = Depends(db)):
    try:
        return _done(s, act.undo(s, _entry(s, aid)))
    except ActionError as err:
        raise HTTPException(err.status, str(err))


class ChangeIn(BaseModel):
    state: str


@router.post("/{aid}/change")
def change_action(aid: int, body: ChangeIn, s: Session = Depends(db)):
    try:
        return _done(s, act.change(s, _entry(s, aid), body.state))
    except ActionError as err:
        raise HTTPException(err.status, str(err))


class ExplainIn(BaseModel):
    note: str


@router.post("/{aid}/explain")
def explain_action(aid: int, body: ExplainIn, s: Session = Depends(db)):
    """Kept on the entry and passed to the nightly learning, even if the item has since gone."""
    try:
        e = _entry(s, aid)
        act.explain(s, e, body.note)
        return _done(s, e)
    except ActionError as err:
        raise HTTPException(err.status, str(err))
