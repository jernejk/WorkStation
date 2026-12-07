"""Persistent negative topic membership. Source records and other topics are unchanged."""

from sqlalchemy import exists

from .models import TopicExclusion


def allowed(q, column, project_id: int, kind: str):
    return q.filter(~exists().where(TopicExclusion.project_id == project_id,
                                    TopicExclusion.kind == kind, TopicExclusion.key == column))


def exclusions(s, kind: str) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for key, pid in s.query(TopicExclusion.key, TopicExclusion.project_id).filter(TopicExclusion.kind == kind):
        out.setdefault(key, set()).add(pid)
    return out


def clear(s, kind: str, key: str, project_id: int) -> None:
    """An explicit assignment to this topic supersedes its earlier removal."""
    s.query(TopicExclusion).filter_by(kind=kind, key=key, project_id=project_id).delete(synchronize_session=False)


def excluded_urls(s, project_id: int) -> set[str]:
    from .models import File

    return {url for (url,) in s.query(File.web_url).join(TopicExclusion, TopicExclusion.key == File.id)
            .filter(TopicExclusion.kind == "file", TopicExclusion.project_id == project_id) if url}


CLIENT_LOCK = "topic_exclusion_client_lock"


def keep_client(row) -> None:
    if not row.client_locked:
        row.meta = {**(row.meta or {}), CLIENT_LOCK: {"client_id": row.client_id}}
        row.client_locked = True


def clear_owned_client_lock(row) -> None:
    meta = dict(row.meta or {})
    saved = meta.pop(CLIENT_LOCK, None)
    if isinstance(saved, dict):
        if row.client_locked and row.client_id == saved.get("client_id"):
            row.client_locked = False
        row.meta = meta


def release_client_lock(s, row) -> None:
    from .models import Project

    remains = (s.query(TopicExclusion).join(Project, Project.id == TopicExclusion.project_id)
               .filter(TopicExclusion.kind == "thread", TopicExclusion.key == row.key, Project.kind != "theme").first())
    if not remains:
        clear_owned_client_lock(row)
