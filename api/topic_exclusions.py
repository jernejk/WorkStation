"""Remove a conversation or document from one topic without deleting its source."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from saw.assign import active_clients, active_projects, assign_items, rebuild_threads
from saw.db import SessionLocal
from saw.filetags import tag_files
from saw.models import File, Item, Project, Thread, TopicExclusion
from saw.topic_exclusions import keep_client, release_client_lock

router = APIRouter(prefix="/api/projects")


def db():
    with SessionLocal() as s:
        yield s


def topic(s, pid):
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Topic not found")
    return p


class Removal(BaseModel):
    kind: Literal["thread", "file"]
    key: str = Field(min_length=1, max_length=512)
    restore: bool = False


@router.get("/{pid}/removed")
def removed_items(pid: int, s=Depends(db)):
    topic(s, pid)
    rows = s.query(TopicExclusion).filter(TopicExclusion.project_id == pid).all()
    out = []
    for row in rows:
        source = s.get(Thread if row.kind == "thread" else File, row.key)
        title = (source.title if row.kind == "thread" else source.name) if source else None
        out.append({"kind": row.kind, "key": row.key,
                    "title": title or ("Unavailable conversation" if row.kind == "thread" else "Unavailable document")})
    return sorted(out, key=lambda r: (r["title"].lower(), r["kind"], r["key"]))


@router.post("/{pid}/removed")
def remove_item(pid: int, body: Removal, s=Depends(db)):
    p = topic(s, pid)
    source = s.get(Thread if body.kind == "thread" else File, body.key)
    if not source and not body.restore:
        raise HTTPException(404, "Conversation not found" if body.kind == "thread" else "Document not found")
    values = {"project_id": pid, "kind": body.kind, "key": body.key}
    if body.restore:
        s.query(TopicExclusion).filter_by(**values).delete(synchronize_session=False)
    else:
        insert = pg_insert if s.bind.dialect.name == "postgresql" else sqlite_insert
        s.execute(insert(TopicExclusion).values(**values).on_conflict_do_nothing())
    s.flush()
    if source:
        client = source.client_id
        if body.kind == "thread":
            if not body.restore and p.kind != "theme":
                keep_client(source)
            if not body.restore and p.kind == "theme":
                meta = dict(source.meta or {})
                mine = dict(meta.get("themes") or {})
                meta["themes"] = {k: [i for i in mine.get(k, []) if i != pid] for k in ("add", "remove")}
                source.meta = meta
            if body.restore:
                release_client_lock(s, source)
            if not body.restore and source.project_id == pid:
                source.project_id, source.project_locked = None, False
            items = s.query(Item).filter(Item.thread_key == source.key).all()
            if items:
                if body.restore:
                    assign_items(s, items, active_projects(s), active_clients(s))
                    s.flush()
                rebuild_threads(s, {source.key})
            elif not body.restore:
                source.theme_ids = [i for i in source.theme_ids or [] if i != pid]
        else:
            if not body.restore and source.project_id == pid:
                source.project_id, source.topic_locked = None, False
            tag_files(s, [source], prune=False)
        if not body.restore:
            source.client_id = client
    s.commit()
    return {"ok": True}
