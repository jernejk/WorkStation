"""Ask endpoints: chat sessions with WorkStation, answers streamed as SSE."""

import json
import logging
import queue
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saw.attachments import question_content
from saw import ask
from saw.backup import BackupError
from saw.db import SessionLocal
from saw.knowledge import profile_text
from saw.state import get_state

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ask")

_lock = threading.Lock()
_answering: set[int] = set()  # the questions (AskMessage ids) being answered now
_restoring = False


@contextmanager
def paused():
    """While a restore replaces the database: an answer to an earlier question must not land in a restored conversation."""
    global _restoring
    with _lock:
        if _answering:
            raise BackupError("Ask is still answering a question. Try again when it has finished.")
        _restoring = True
    try:
        yield
    finally:
        _restoring = False


def _not_restoring():
    if _restoring:
        raise HTTPException(409, "WorkStation is restoring a backup. Ask again when it has finished.")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class SessionIn(BaseModel):
    title: str | None = None
    thread_key: str | None = None
    project_id: int | None = None
    client_id: int | None = None


class MessageIn(BaseModel):
    content: str
    attachment_ids: list[int] = []


class RenameIn(BaseModel):
    title: str


class AttachmentIn(BaseModel):
    name: str
    data: str  # base64


@router.post("/attachments")
def add_attachment(body: AttachmentIn, s: Session = Depends(db)):
    """Read a file for an upcoming question. It joins a conversation when the question is sent."""
    import base64
    import binascii

    from saw.attachments import extract

    name = (body.name or "file").replace("\\", "/").rsplit("/", 1)[-1][:300]
    try:
        data = base64.b64decode(body.data.split(",", 1)[-1], validate=True)
        got = extract(name, data)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(400, str(e) or "Couldn't read that file")
    except Exception as e:  # a malformed document
        raise HTTPException(400, f"{name} couldn't be read: {str(e)[:200]}")
    a = ask.AskAttachment(name=name, size=len(data), kind=got["kind"], text=got.get("text"), image=got.get("image"),
                          note=got.get("note"))
    s.add(a)
    s.commit()
    return {"id": a.id, "name": a.name, "size": a.size, "kind": a.kind, "chars": len(a.text or ""), "note": a.note}


def _get(s: Session, sid: int) -> ask.AskSession:
    a = s.get(ask.AskSession, sid)
    if not a:
        raise HTTPException(404, "Conversation not found")
    return a


@router.get("/sessions")
def list_sessions(project_id: int | None = None, client_id: int | None = None, s: Session = Depends(db)):
    q = s.query(ask.AskSession)
    if project_id:
        q = q.filter(ask.AskSession.project_id == project_id)
    if client_id:
        q = q.filter(ask.AskSession.client_id == client_id)
    rows = q.order_by(ask.AskSession.updated_at.desc(), ask.AskSession.id.desc()).limit(100).all()
    return [ask.session_out(a) for a in rows]


@router.post("/sessions")
def create_session(body: SessionIn, s: Session = Depends(db)):
    title = (body.title or "").strip()
    if not title and body.thread_key:
        from saw.models import Thread

        t = s.get(Thread, body.thread_key)
        title = f"About: {t.title}" if t and t.title else ""
    a = ask.AskSession(title=(title or "New conversation")[:200], thread_key=body.thread_key or None,
                       project_id=body.project_id or None, client_id=(None if body.project_id else body.client_id) or None)
    s.add(a)
    s.commit()
    return ask.session_out(a)


@router.get("/sessions/{sid}")
def get_session(sid: int, s: Session = Depends(db)):
    a = _get(s, sid)
    msgs = s.query(ask.AskMessage).filter(ask.AskMessage.session_id == sid).order_by(ask.AskMessage.id).all()
    return {"session": ask.session_out(a), "messages": [ask.message_out(m) for m in msgs],
            "answering": bool(msgs) and msgs[-1].id in _answering}


@router.patch("/sessions/{sid}")
def rename_session(sid: int, body: RenameIn, s: Session = Depends(db)):
    """Rename a conversation. A name you give is kept: WorkStation won't rename it after that."""
    a = _get(s, sid)
    title = " ".join(body.title.split())[:200]
    if not title:
        raise HTTPException(422, "Give the conversation a name")
    a.title, a.title_by = title, "user"
    s.commit()
    return ask.session_out(a)


@router.delete("/sessions/{sid}")
def delete_session(sid: int, s: Session = Depends(db)):
    a = s.get(ask.AskSession, sid)
    if a:
        s.query(ask.AskMessage).filter(ask.AskMessage.session_id == sid).delete()
        s.query(ask.AskAttachment).filter(ask.AskAttachment.session_id == sid).delete()
        s.delete(a)
        s.commit()
    return {"ok": True}


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _answer(sid: int, message_id: int, question: str, q: "queue.Queue[tuple[str, object] | None]",
            file_ids: list[int] | None = None) -> None:
    s = SessionLocal()
    try:
        a = s.get(ask.AskSession, sid)
        history = ask.history_for(s, sid)
        if history and history[-1]["role"] == "user" and history[-1]["content"].startswith(question):
            history = history[:-1]
        files = [f for f in (s.get(ask.AskAttachment, i) for i in file_ids or []) if f]
        if files:
            q.put(("status", {"text": f"Reading {len(files)} attached file{'s' if len(files) > 1 else ''}…"}))
        system = ask.system_prompt(get_state(s, "me"), profile_text(s))
        extra = "\n\n".join(x for x in (ask.thread_context(s, a.thread_key if a else None),
                                          ask.topic_context(s, a.project_id if a else None, a.client_id if a else None)) if x)
        if extra:
            system += "\n\n" + extra
        answer, steps = ask.run_agent(s, system, history, question_content(question, files),
                                      on_status=lambda m: q.put(("status", {"text": m})),
                                      on_wait=lambda m: q.put(("waiting", {"text": m})))
        msg = ask.AskMessage(session_id=sid, role="assistant", content=answer, steps=steps)
        s.add(msg)
        if a:
            a.updated_at = datetime.now(timezone.utc)
        s.commit()
        q.put(("message", ask.message_out(msg)))
        if a and ask.name_session(s, a):
            q.put(("session", ask.session_out(a)))
    except Exception as e:
        s.rollback()
        log.warning("Ask couldn't answer in conversation %s: %s", sid, str(e)[:300] or e.__class__.__name__)
        text = f"The AI model didn't answer: {e}." if isinstance(e, httpx.HTTPError) else str(e)[:500] or e.__class__.__name__
        q.put(("error", {"message": text}))
    finally:
        s.close()
        with _lock:
            _answering.discard(message_id)
        q.put(None)


def _unanswered(s: Session, sid: int, question: str, files: list) -> ask.AskMessage | None:
    """The same question (words and files) when it's the last thing said here, so it never got an answer."""
    last = s.query(ask.AskMessage).filter(ask.AskMessage.session_id == sid).order_by(ask.AskMessage.id.desc()).first()
    same = last and last.role == "user" and last.content == question and (
        [a["id"] for a in last.attachments or []] == [f.id for f in files])
    return last if same else None


@router.post("/sessions/{sid}/messages")
def post_message(sid: int, body: MessageIn, s: Session = Depends(db)):
    _not_restoring()
    a = _get(s, sid)
    question = body.content.strip()
    if not question:
        raise HTTPException(400, "Message is empty")
    first = s.query(ask.AskMessage).filter(ask.AskMessage.session_id == sid).count() == 0
    files = [f for f in (s.get(ask.AskAttachment, i) for i in body.attachment_ids[:10]) if f and f.session_id in (None, sid)]
    for f in files:
        f.session_id = sid
    # Asked again after it failed: the question is already in the conversation, so it isn't added twice.
    user_msg = _unanswered(s, sid, question, files)
    if not user_msg:
        user_msg = ask.AskMessage(session_id=sid, role="user", content=question, steps=[],
                                  attachments=[{"id": f.id, "name": f.name, "kind": f.kind} for f in files])
        s.add(user_msg)
    if first and a.title_by == "auto" and (not a.title or a.title == "New conversation"):
        one_line = " ".join(question.split())
        a.title = one_line if len(one_line) <= 60 else one_line[:59].rstrip() + "…"
    a.updated_at = datetime.now(timezone.utc)
    s.commit()
    session_payload, user_payload = ask.session_out(a), ask.message_out(user_msg)
    with _lock:
        _not_restoring()
        if user_msg.id in _answering:
            raise HTTPException(409, "WorkStation is still working on that question. The answer shows here when it's ready.")
        _answering.add(user_msg.id)

    q: "queue.Queue[tuple[str, object] | None]" = queue.Queue()
    threading.Thread(target=_answer, args=(sid, user_msg.id, question, q, [f.id for f in files]), daemon=True).start()

    def stream():
        yield _sse("session", session_payload)
        yield _sse("user", user_payload)
        while True:
            try:
                ev = q.get(timeout=15)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            if ev is None:
                break
            yield _sse(*ev)
        yield _sse("done", {})

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
