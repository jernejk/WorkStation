"""Profile: review what WorkStation has learned, tell it things, and ask it to learn now."""

import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saw import knowledge
from saw.db import SessionLocal
from saw.knowledge import CATEGORIES, Fact
from saw.models import Thread
from saw.state import get_state, set_state

router = APIRouter(prefix="/api/knowledge")
_lock = threading.Lock()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _iso(dt):
    if not dt:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def fact_out(f: Fact, titles: dict[str, str]) -> dict:
    return {
        "id": f.id,
        "category": f.category,
        "subject": f.subject,
        "text": f.text,
        "status": f.status,
        "origin": f.origin,
        "confidence": round(f.confidence or 0, 2),
        "times_seen": f.times_seen,
        "evidence": [{"key": k, "title": titles.get(k)} for k in (f.evidence or []) if k in titles],
        "meta": f.meta or {},
        "created_at": _iso(f.created_at),
        "updated_at": _iso(f.updated_at),
        "confirmed_at": _iso(f.confirmed_at),
        "last_seen_at": _iso(f.last_seen_at),
    }


@router.get("")
def get_knowledge(s: Session = Depends(db)):
    facts = s.query(Fact).order_by(Fact.category, Fact.times_seen.desc(), Fact.created_at.desc()).all()
    keys = {k for f in facts for k in (f.evidence or [])}
    titles = {k: t for k, t in s.query(Thread.key, Thread.title).filter(Thread.key.in_(keys))} if keys else {}
    supersedes = {f.meta.get("supersedes") for f in facts if (f.meta or {}).get("supersedes")}
    current = {f.id: f.text for f in facts if f.id in supersedes}
    out = []
    for f in facts:
        row = fact_out(f, titles)
        if (f.meta or {}).get("supersedes") in current:
            row["replaces"] = current[f.meta["supersedes"]]
        out.append(row)
    return {"facts": out, "categories": CATEGORIES, "status": knowledge.status(s)}


class FactIn(BaseModel):
    text: str
    category: str = "other"
    subject: str | None = None


class FactPatch(BaseModel):
    text: str | None = None
    category: str | None = None
    subject: str | None = None
    status: str | None = None
    # With status "past": when it stopped being true, in my words ("June 2026", "when CFS ended").
    ended: str | None = None


@router.post("/facts")
def add_fact(body: FactIn, s: Session = Depends(db)):
    if not body.text.strip():
        raise HTTPException(422, "Say what to remember")
    f = knowledge.tell(s, body.text, body.category, (body.subject or "").strip() or None)
    s.commit()
    return fact_out(f, {})


@router.patch("/facts/{fid}")
def update_fact(fid: int, body: FactPatch, s: Session = Depends(db)):
    f = s.get(Fact, fid)
    if not f:
        raise HTTPException(404, "Not found")
    if body.status is not None and body.status not in knowledge.STATUSES:
        raise HTTPException(422, f"Unknown status: {body.status}")
    if body.category is not None and body.category not in CATEGORIES:
        raise HTTPException(422, f"Unknown category: {body.category}")
    now = datetime.now(timezone.utc)
    if body.text is not None and body.text.strip():
        f.text = body.text.strip()[:1000]
    if body.category is not None:
        f.category = body.category
    if body.subject is not None:
        f.subject = body.subject.strip() or None
    if body.status is not None:
        f.status = body.status
        meta = dict(f.meta or {})
        if body.status == "past":
            meta.pop("disputed", None)
            meta.pop("disputed_at", None)
            meta["ended_at"] = now.isoformat()
            if body.ended is not None:
                meta["ended"] = body.ended.strip()[:100] or None
            f.meta = {k: v for k, v in meta.items() if v is not None}
        elif "ended_at" in meta or "ended" in meta:
            f.meta = {k: v for k, v in meta.items() if k not in ("ended", "ended_at")}
        if body.status == "confirmed":
            f.confirmed_at = now
            # Accepting a proposed change replaces the fact it was about.
            old = s.get(Fact, (f.meta or {}).get("supersedes")) if (f.meta or {}).get("supersedes") else None
            if old and old.id != f.id:
                f.times_seen = max(f.times_seen or 1, old.times_seen or 1)
                s.delete(old)
                f.meta = {k: v for k, v in (f.meta or {}).items() if k not in ("supersedes", "reason")}
            if (f.meta or {}).get("disputed"):
                f.meta = {k: v for k, v in f.meta.items() if k not in ("disputed", "disputed_at")}
    f.updated_at = now
    s.commit()
    return {"ok": True}


@router.delete("/facts/{fid}")
def delete_fact(fid: int, s: Session = Depends(db)):
    f = s.get(Fact, fid)
    if f:
        s.delete(f)
        s.commit()
    return {"ok": True}


@router.post("/accept-all")
def accept_all(s: Session = Depends(db)):
    now = datetime.now(timezone.utc)
    rows = s.query(Fact).filter(Fact.status == "proposed").all()
    for f in rows:
        if (f.meta or {}).get("supersedes"):
            continue  # changes to confirmed facts need a look each
        f.status, f.confirmed_at, f.updated_at = "confirmed", now, now
    s.commit()
    return {"accepted": sum(1 for f in rows if f.status == "confirmed")}


def _learn_now() -> None:
    with _lock:
        s = SessionLocal()
        try:
            p = dict(get_state(s, knowledge.PROGRESS_KEY) or {})
            p["running_since"] = datetime.now(timezone.utc).isoformat()
            set_state(s, knowledge.PROGRESS_KEY, p)
            s.commit()
            for i in range(3):  # what's new, then a couple of weeks of history
                if not knowledge.reflect(s, force=(i == 0), manual=True):
                    break
                s.commit()
        finally:
            s.rollback()
            p = dict(get_state(s, knowledge.PROGRESS_KEY) or {})
            p.pop("running_since", None)
            set_state(s, knowledge.PROGRESS_KEY, p)
            s.commit()
            s.close()


@router.post("/learn")
def learn_now(s: Session = Depends(db)):
    if not knowledge.settings.llm_enabled:
        raise HTTPException(409, "Learning needs a model configured (SAW_LLM_*)")
    if _lock.locked():
        return knowledge.status(s)
    threading.Thread(target=_learn_now, daemon=True).start()
    st = knowledge.status(s)
    st["running"] = True
    return st
