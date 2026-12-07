"""Client, topic and theme assignment, and thread roll-up. (Topics live in the project table.)"""

from collections import Counter

from sqlalchemy.orm import Session

from .models import Client, Event, Item, Project, Task, Thread
from .rules import match
from .text import aware


def active_projects(s: Session) -> list[Project]:
    """Active, accepted topics (suggestions don't match anything until you say yes)."""
    return s.query(Project).filter(Project.active.is_(True), Project.suggested.is_(False)).all()


def active_clients(s: Session) -> list[Client]:
    return s.query(Client).filter(Client.active.is_(True)).all()


def assign_items(s: Session, items: list[Item], projects: list[Project], clients: list[Client] | None = None) -> None:
    clients = active_clients(s) if clients is None else clients
    for it in items:
        emails = [p.get("email") for p in it.participants or [] if p.get("email")]
        if it.sender_email:
            emails.append(it.sender_email)
        m = match(projects, clients, f"{it.title or ''}\n{(it.body or '')[:3000]}", emails)
        it.project_id, it.client_id, it.theme_ids = m.topic_id, m.client_id, m.theme_ids


def assign_events(s: Session, projects: list[Project], events: list[Event] | None = None,
                  clients: list[Client] | None = None) -> None:
    clients = active_clients(s) if clients is None else clients
    rows = events if events is not None else s.query(Event).all()
    for ev in rows:
        if ev.personal:
            ev.project_id = ev.client_id = None
            continue
        emails = [a.get("email") for a in ev.attendees or [] if a.get("email")]
        m = match(projects, clients, f"{ev.subject or ''}\n{ev.body_preview or ''}", emails)
        ev.project_id, ev.client_id = m.topic_id, m.client_id


def rebuild_threads(s: Session, keys: set[str]) -> None:
    topic_client = {pid: cid for pid, cid in s.query(Project.id, Project.client_id)} if keys else {}
    from .topic_exclusions import exclusions

    removed = exclusions(s, "thread") if keys else {}
    projects, clients = (active_projects(s), active_clients(s)) if removed else ([], [])
    for key in keys:
        items = s.query(Item).filter(Item.thread_key == key).order_by(Item.ts).all()
        th = s.get(Thread, key)
        if not items:
            if th:
                s.delete(th)
            continue
        if not th:
            th = Thread(key=key, source=items[0].source)
            s.add(th)
        last = items[-1]
        th.source = "recap" if key.startswith("event:") else items[0].source
        # Name the thread after its latest real message, not an auto-reply or RSVP.
        named = next((i for i in reversed(items) if not i.automated and i.title), None)
        th.title = (named or last).title or items[0].title
        th.first_ts = items[0].ts
        th.last_ts = last.ts
        th.item_count = len(items)
        th.last_from_me = last.from_me
        th.last_sender = last.sender_name
        seen, parts = set(), []
        for it in items:
            for p in it.participants or []:
                e = p.get("email")
                if e and e not in seen:
                    seen.add(e)
                    parts.append(p)
        th.participants = parts[:40]
        th.web_url = last.web_url
        th.automated = all(i.automated for i in items)
        if th.source == "engage":
            why = {w for i in items for w in (i.meta or {}).get("why") or []}
            th.meta = {**(th.meta or {}), "place": (last.meta or {}).get("place"), "why": [w for w in ("me", "topic", "interest", "people") if w in why]}
            if "me" not in why and th.status == "unknown":
                th.status = "fyi"  # about my work, not for me to act on (and maybe too old to analyse)
        # Client first, then a main topic that fits it (a topic of another client only if pinned).
        if th.project_locked:
            pinned_client = topic_client.get(th.project_id)
            if not th.client_locked:
                votes = Counter(i.client_id for i in items if i.client_id)
                th.client_id = pinned_client or (votes.most_common(1)[0][0] if votes else None)
        else:
            if not th.client_locked:
                votes = Counter(i.client_id for i in items if i.client_id)
                th.client_id = votes.most_common(1)[0][0] if votes else None
            candidates = [i.project_id for i in items]
            if key in removed:
                eligible = [p for p in projects if p.id not in removed[key]]
                candidates = [match(eligible, clients, f"{i.title or ''}\n{(i.body or '')[:3000]}",
                                    [p.get("email") for p in i.participants or [] if p.get("email")]
                                    + ([i.sender_email] if i.sender_email else [])).topic_id for i in items]
            votes = Counter(pid for pid in candidates if pid and pid not in removed.get(key, set())
                            and (not th.client_id or topic_client.get(pid) in (None, th.client_id)))
            th.project_id = votes.most_common(1)[0][0] if votes else None
            if th.project_id and not th.client_id and not th.client_locked:
                th.client_id = topic_client.get(th.project_id)
        auto_themes = {tid for i in items for tid in (i.theme_ids or [])}
        mine = (th.meta or {}).get("themes") or {}
        th.theme_ids = sorted((auto_themes | set(mine.get("add") or [])) - set(mine.get("remove") or [])
                              - removed.get(key, set()))
        # A status you set (dismissed, done...) holds until someone else writes again,
        # then it's unlocked so analysis re-evaluates it.
        if th.status_locked and th.status_locked_at:
            locked_at = aware(th.status_locked_at)
            if any(not i.from_me and i.ts and aware(i.ts) > locked_at for i in items):
                th.status_locked = False
                th.status_locked_at = None


def reassign_all(s: Session) -> None:
    """Re-run matching after clients or topics change."""
    projects, clients = active_projects(s), active_clients(s)
    items = s.query(Item).all()
    assign_items(s, items, projects, clients)
    assign_events(s, projects, clients=clients)
    for t in s.query(Task):
        m = match(projects, clients, f"{t.title}\n{t.container or ''}\n{(t.notes or '')[:2000]}", [])
        t.project_id, t.client_id = m.topic_id, m.client_id
    s.flush()
    rebuild_threads(s, {k for (k,) in s.query(Thread.key).all()} | {i.thread_key for i in items})
    from .filetags import tag_files  # after the threads: shared files follow their conversations

    tag_files(s)
