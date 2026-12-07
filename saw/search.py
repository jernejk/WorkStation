"""Search across everything collected: conversations (messages and summaries), meetings, files (stored ones
and documents I've opened in my work browser), my OneNote pages and people.

Postgres full-text search does the work (stemmed English, ranked, highlighted). The query language is
deliberately small: words (all must match, the last one as a prefix while typing), "quoted phrases",
OR between terms, and -word to exclude. SQLite (tests) falls back to substring matching.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from .models import BrowsePage, Event, File, Item, Note, Thread
from .topic_exclusions import allowed, excluded_urls

HL_START, HL_STOP = "\u0002", "\u0003"  # highlight markers; the UI turns them into <mark>, never HTML
ITEM_DOC = "coalesce(i.title,'') || ' ' || coalesce(i.body,'') || ' ' || coalesce(i.sender_name,'')"
THREAD_DOC = "coalesce(t.title,'') || ' ' || coalesce(t.summary,'')"
EVENT_DOC = "coalesce(e.subject,'') || ' ' || coalesce(e.body_preview,'') || ' ' || coalesce(e.organizer_name,'')"
NOTE_DOC = "coalesce(n.title,'') || ' ' || coalesce(n.notebook,'') || ' ' || coalesce(n.section,'') || ' ' || coalesce(n.text,'')"
# File names split on _ . - so "Kestrel_Cowork_v2.pptx" matches "cowork"; where it lives counts too.
FILE_DOC = "translate(f.name || ' ' || coalesce(f.location,''), '_.-/', '    ')"
OPENED_DOC = "translate(coalesce(b.name, b.title, ''), '_.-', '   ')"
SIDE_LIMIT = 10
INDEXES = [
    f"CREATE INDEX IF NOT EXISTS ix_item_fts ON item USING GIN (to_tsvector('english', {ITEM_DOC.replace('i.', '')}))",
    f"CREATE INDEX IF NOT EXISTS ix_thread_fts ON thread USING GIN (to_tsvector('english', {THREAD_DOC.replace('t.', '')}))",
]
SUMMARY_BOOST = 1.5  # a match in the AI summary means the conversation is *about* it
HEADLINE = (
    f"StartSel={HL_START}, StopSel={HL_STOP}, MaxWords=32, MinWords=12, ShortWord=2, "
    "MaxFragments=2, FragmentDelimiter=\" … \""
)


@dataclass
class Parsed:
    tsquery: str = ""
    include: list[str] = field(default_factory=list)  # plain terms, for the fallback and people
    exclude: list[str] = field(default_factory=list)


TOKEN_RE = re.compile(r'(-?)"([^"]*)"?|(\S+)')


def _words(s: str) -> list[str]:
    return re.findall(r"\w+", s.lower())


def parse(q: str) -> Parsed:
    """Turn the search box into a safe to_tsquery() string (only \\w characters reach Postgres)."""
    out = Parsed()
    terms: list[str] = []
    pending_or = False
    tokens = list(TOKEN_RE.finditer(q or ""))
    typing = bool(q) and not q[-1].isspace() and not q.rstrip().endswith('"')
    for n, m in enumerate(tokens):
        neg, phrase, word = m.group(1) == "-" or (m.group(3) or "").startswith("-"), m.group(2), m.group(3)
        if word is not None and word.upper() == "OR":
            pending_or = bool(terms)
            continue
        if phrase is not None:
            parts = _words(phrase)
        else:
            parts = _words(word.lstrip("-"))
        if not parts:
            continue
        last = n == len(tokens) - 1
        if len(parts) > 1:
            term = "(" + " <-> ".join(parts) + ")"
        else:
            term = parts[0] + (":*" if last and typing and phrase is None and not neg else "")
        if neg:
            out.exclude.extend(parts)
            term = "!" + term
        else:
            out.include.append(" ".join(parts))
        if pending_or and terms:
            terms[-1] = f"({terms[-1]} | {term})"
        else:
            terms.append(term)
        pending_or = False
    positive = [t for t in terms if not t.startswith("!")]
    out.tsquery = " & ".join(terms) if positive else ""
    return out


def _since(days: int | None) -> datetime | None:
    return datetime.now(timezone.utc) - timedelta(days=days) if days else None


def search(
    s: Session,
    q: str,
    *,
    source: str | None = None,
    days: int | None = None,
    project_id: int | None = None,
    person: str | None = None,
    sort: str = "relevance",
    include_automated: bool = False,
    limit: int = 30,
    theme_id: int | None = None,
    client_id: int | None = None,
) -> dict:
    """project_id is the main topic (0 = none); theme_id matches theme tags; client_id the client."""
    p = parse(q)
    empty = {"conversations": [], "meetings": [], "files": [], "opened": [], "notes": [], "people": [],
             "total_conversations": 0, "copilot": []}
    if not p.tsquery and not person:
        return empty
    scope = {"theme_id": theme_id, "client_id": client_id}
    run = _pg if s.bind.dialect.name == "postgresql" else _fallback
    result = run(s, p, source, days, project_id, person, sort, include_automated, limit, **scope)
    if project_id or theme_id:
        urls = excluded_urls(s, theme_id or project_id)
        result["opened"] = [b for b in result["opened"] if b.url not in urls]
    return result


# ---------------------------------------------------------------- Postgres


def _pg(s, p, source, days, project_id, person, sort, include_automated, limit, theme_id=None, client_id=None) -> dict:
    since = _since(days)
    params: dict = {"tsq": p.tsquery or "", "since": since, "source": source, "pid": project_id,
                    "person": (person or "").lower() or None, "limit": limit, "cid": client_id,
                    "theme": f"[{int(theme_id)}]" if theme_id else None}
    params["excluded_pid"] = theme_id or project_id
    has_q = bool(p.tsquery)
    thread_filters = []
    if not include_automated:
        thread_filters.append("NOT t.automated")
    if project_id is not None:
        thread_filters.append("t.project_id = :pid" if project_id else "t.project_id IS NULL")
    if client_id:
        thread_filters.append("t.client_id = :cid")
    if theme_id:
        thread_filters.append("t.theme_ids::jsonb @> CAST(:theme AS jsonb)")
    if project_id or theme_id:
        thread_filters.append("NOT EXISTS (SELECT 1 FROM topic_exclusion x WHERE x.kind = 'thread' AND x.key = t.key AND x.project_id = :excluded_pid)")
    tf = (" AND " + " AND ".join(thread_filters)) if thread_filters else ""
    # Only bind what's set: Postgres can't type a bare NULL parameter in ":x IS NULL".
    item_filters = ["TRUE"]
    if since:
        item_filters.append("i.ts >= :since")
    if source:
        item_filters.append("i.source = :source")
    if person:
        item_filters.append("lower(i.sender_email) = :person")
    since_t = " AND t.last_ts >= :since" if since else ""
    source_t = " AND t.source = :source" if source else ""
    since_e = " AND e.start >= :since" if since else ""
    since_f = " AND f.modified_at >= :since" if since else ""
    file_exclusions = (" AND NOT EXISTS (SELECT 1 FROM topic_exclusion x WHERE x.kind = 'file' AND x.key = f.id AND x.project_id = :excluded_pid)"
                       if project_id or theme_id else "")
    match = f"to_tsvector('english', {ITEM_DOC}) @@ q.q" if has_q else "TRUE"
    rank = f"ts_rank_cd(to_tsvector('english', {ITEM_DOC}), q.q, 32)" if has_q else "0"

    item_sql = f"""
        WITH q AS (SELECT to_tsquery('english', :tsq) AS q),
        hits AS (
            SELECT i.thread_key, i.id, i.ts, {rank} AS rank,
                   row_number() OVER (PARTITION BY i.thread_key ORDER BY {rank} DESC, i.ts DESC) AS rn,
                   count(*) OVER (PARTITION BY i.thread_key) AS n
            FROM item i JOIN thread t ON t.key = i.thread_key, q
            WHERE {match} AND {' AND '.join(item_filters)}{tf}
        )
        SELECT thread_key, id, ts, rank, n FROM hits WHERE rn = 1
    """
    best: dict[str, dict] = {}
    for key, iid, ts, r, n in s.execute(text(item_sql), params):
        best[key] = {"item": iid, "item_ts": ts, "rank": float(r), "hits": int(n), "match": "message"}

    if has_q and not person:
        sum_sql = f"""
            WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
            SELECT t.key, ts_rank_cd(to_tsvector('english', {THREAD_DOC}), q.q, 32) AS rank
            FROM thread t, q
            WHERE to_tsvector('english', {THREAD_DOC}) @@ q.q{since_t}{source_t}{tf}
        """
        for key, r in s.execute(text(sum_sql), params):
            boosted = float(r) * SUMMARY_BOOST
            if key not in best:
                best[key] = {"item": None, "item_ts": None, "rank": boosted, "hits": 0, "match": "summary"}
            elif boosted > best[key]["rank"]:
                # Ranks higher, but still shown by the matching message (and who sent it), as the fallback does.
                best[key]["rank"] = boosted

    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_(list(best)))} if best else {}
    order = _order(best, threads, sort)
    top = order[:limit]

    snippets: dict[str, str] = {}
    if has_q and top:
        ids = [best[k]["item"] for k in top if best[k]["match"] == "message" and best[k]["item"]]
        if ids:
            rows = s.execute(text(f"""
                WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
                SELECT i.thread_key, ts_headline('english', coalesce(nullif(i.body, ''), i.title, ''), q.q, :opts)
                FROM item i, q WHERE i.id = ANY(:ids)
            """), {**params, "ids": ids, "opts": HEADLINE})
            snippets.update(dict(rows.all()))
        keys = [k for k in top if best[k]["match"] == "summary"]
        if keys:
            rows = s.execute(text("""
                WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
                SELECT t.key, ts_headline('english', coalesce(t.summary, t.title, ''), q.q, :opts)
                FROM thread t, q WHERE t.key = ANY(:keys)
            """), {**params, "keys": keys, "opts": HEADLINE})
            snippets.update(dict(rows.all()))

    senders = _senders(s, [best[k]["item"] for k in top if best[k]["item"]])
    conversations = [
        {"key": k, "snippet": snippets.get(k) or (threads[k].summary or ""), "match": best[k]["match"],
         "hits": best[k]["hits"], "rank": round(best[k]["rank"], 4), "item_ts": _iso(best[k]["item_ts"]),
         "item_sender": senders.get(best[k]["item"])}
        for k in top
    ]

    meetings, files, opened, notes, people = [], [], [], [], []
    if has_q and not person:
        ev_sql = f"""
            WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
            SELECT e.id, ts_rank_cd(to_tsvector('english', {EVENT_DOC}), q.q, 32) AS rank,
                   ts_headline('english', coalesce(nullif(e.body_preview, ''), e.subject, ''), q.q, :opts)
            FROM event e, q
            WHERE NOT e.personal AND NOT e.cancelled AND to_tsvector('english', {EVENT_DOC}) @@ q.q{since_e}
              {"AND e.project_id = :pid" if project_id else "AND e.project_id IS NULL" if project_id == 0 else ""}
            ORDER BY {"e.start DESC" if sort == "recent" else "rank DESC, e.start DESC"} LIMIT 10
        """
        if source in (None, "event"):
            ev_rows = s.execute(text(ev_sql), {**params, "opts": HEADLINE}).all()
            evs = {e.id: e for e in s.query(Event).filter(Event.id.in_([r[0] for r in ev_rows]))}
            meetings = [{"id": r[0], "snippet": r[2], "event": evs[r[0]]} for r in ev_rows if r[0] in evs]
        if source in (None, "file"):
            f_sql = f"""
                WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
                SELECT f.id FROM file f, q
                WHERE NOT f.is_folder AND to_tsvector('english', {FILE_DOC}) @@ q.q{since_f}{_scope_sql("f", project_id, client_id)}{file_exclusions}
                ORDER BY f.modified_at DESC NULLS LAST LIMIT {SIDE_LIMIT}
            """
            fids = [r[0] for r in s.execute(text(f_sql), params)]
            fs = {f.id: f for f in s.query(File).filter(File.id.in_(fids))}
            files = [fs[i] for i in fids if i in fs]
            since_b = " AND b.last_seen >= :since" if since else ""
            b_sql = f"""
                WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
                SELECT b.id FROM browse_page b, q
                WHERE b.kind = 'doc' AND to_tsvector('english', {OPENED_DOC}) @@ q.q{since_b}{_scope_sql("b", project_id, client_id)}
                ORDER BY b.last_seen DESC LIMIT {SIDE_LIMIT}
            """
            bids = [r[0] for r in s.execute(text(b_sql), params)]
            bs = {b.id: b for b in s.query(BrowsePage).filter(BrowsePage.id.in_(bids))}
            opened = [bs[i] for i in bids if i in bs]
        if source in (None, "note"):
            since_n = " AND n.modified_at >= :since" if since else ""
            n_sql = f"""
                WITH q AS (SELECT to_tsquery('english', :tsq) AS q)
                SELECT n.id, ts_headline('english', coalesce(nullif(n.text, ''), n.title, ''), q.q, :opts)
                FROM note n, q
                WHERE to_tsvector('english', {NOTE_DOC}) @@ q.q{since_n}{_scope_sql("n", project_id, client_id)}
                ORDER BY {"n.modified_at DESC NULLS LAST" if sort == "recent" else
                          f"ts_rank_cd(to_tsvector('english', {NOTE_DOC}), q.q, 32) DESC, n.modified_at DESC NULLS LAST"}
                LIMIT {SIDE_LIMIT}
            """
            rows = s.execute(text(n_sql), {**params, "opts": HEADLINE}).all()
            ns = {n.id: n for n in s.query(Note).filter(Note.id.in_([r[0] for r in rows]))}
            notes = [{"note": ns[r[0]], "snippet": r[1]} for r in rows if r[0] in ns]
        people = _people(s, p)
    return {"conversations": conversations, "threads": threads, "meetings": meetings, "files": files,
            "opened": opened, "notes": notes, "people": people, "total_conversations": len(best),
            "copilot": _copilot(s, p, source, since, project_id, client_id) if has_q and not person else []}


def _copilot(s, p, source, since, project_id, client_id) -> list[dict]:
    """My Copilot Chat conversations and Cowork tasks whose title, summary or Cowork project match."""
    from .copilot_sessions import out
    from .models import CopilotSession

    if source not in (None, "copilot") or not p.include:
        return []
    q = _scoped(s.query(CopilotSession), CopilotSession, project_id, client_id)
    if since:
        q = q.filter(CopilotSession.updated_at >= since)
    for term in p.include:
        like = f"%{term}%"
        q = q.filter(or_(CopilotSession.title.ilike(like), CopilotSession.summary.ilike(like), CopilotSession.agent.ilike(like)))
    for term in p.exclude:
        q = q.filter(~CopilotSession.title.ilike(f"%{term}%"))
    names = _names(s)
    return [out(r, names) for r in q.order_by(CopilotSession.updated_at.desc().nullslast()).limit(SIDE_LIMIT)]


def _names(s):
    """Topic and client names, shaped like api.main._project_names (a dict with .clients)."""
    from .models import Client, Project

    class Names(dict):
        clients: dict

    n = Names({p.id: p.name for p in s.query(Project.id, Project.name)})
    n.clients = {c.id: c.name for c in s.query(Client.id, Client.name)}
    return n


def _scope_sql(alias: str, project_id: int | None, client_id: int | None) -> str:
    """Topic and client filters for files, opened documents and notes (bound as :pid and :cid)."""
    out = ""
    if project_id is not None:
        out += f" AND {alias}.project_id = :pid" if project_id else f" AND {alias}.project_id IS NULL"
    if client_id:
        out += f" AND {alias}.client_id = :cid"
    return out


# ---------------------------------------------------------------- SQLite fallback (tests)


def _fallback(s, p, source, days, project_id, person, sort, include_automated, limit, theme_id=None,
              client_id=None) -> dict:
    q = s.query(Item, Thread).join(Thread, Thread.key == Item.thread_key)
    since = _since(days)
    if since:
        q = q.filter(Item.ts >= since)
    if source:
        q = q.filter(Item.source == source)
    if person:
        q = q.filter(Item.sender_email == person.lower())
    if not include_automated:
        q = q.filter(Thread.automated.is_(False))
    if project_id is not None:
        q = q.filter(Thread.project_id == project_id if project_id else Thread.project_id.is_(None))
    if client_id:
        q = q.filter(Thread.client_id == client_id)
    if project_id or theme_id:
        q = allowed(q, Thread.key, theme_id or project_id, "thread")
    for term in p.include:
        like = f"%{term}%"
        q = q.filter(or_(Item.title.ilike(like), Item.body.ilike(like), Item.sender_name.ilike(like),
                         Thread.summary.ilike(like)))
    for term in p.exclude:
        like = f"%{term}%"
        q = q.filter(~Item.body.ilike(like), ~Item.title.ilike(like))
    best: dict[str, dict] = {}
    threads: dict[str, Thread] = {}
    for it, th in q.all():
        if theme_id and theme_id not in (th.theme_ids or []):
            continue
        threads[th.key] = th
        text_ = f"{it.title or ''} {it.body or ''}".lower()
        r = sum(text_.count(t) for t in p.include)
        in_summary = any(t in (th.summary or "").lower() for t in p.include)
        cur = best.setdefault(th.key, {"item": it.id, "item_ts": it.ts, "rank": -1, "hits": 0, "match": "message",
                                       "_text": it.body or it.title or ""})
        cur["hits"] += 1
        if r > cur["rank"]:
            cur.update(item=it.id, item_ts=it.ts, rank=float(r), _text=it.body or it.title or "")
        if in_summary and r == 0:
            cur["match"] = "summary"
            cur["_text"] = th.summary or ""
    order = _order(best, threads, sort)[:limit]
    senders = _senders(s, [best[k]["item"] for k in order])
    conversations = [
        {"key": k, "snippet": _mark(best[k]["_text"], p.include), "match": best[k]["match"], "hits": best[k]["hits"],
         "rank": best[k]["rank"], "item_ts": _iso(best[k]["item_ts"]), "item_sender": senders.get(best[k]["item"])}
        for k in order
    ]
    meetings, files, opened, notes, people = [], [], [], [], []
    if p.include and not person:
        eq = s.query(Event).filter(Event.personal.is_(False), Event.cancelled.is_(False))
        fq = _scoped(s.query(File).filter(File.is_folder.is_(False)), File, project_id, client_id)
        if project_id or theme_id:
            fq = allowed(fq, File.id, theme_id or project_id, "file")
        bq = _scoped(s.query(BrowsePage).filter(BrowsePage.kind == "doc"), BrowsePage, project_id, client_id)
        nq = _scoped(s.query(Note), Note, project_id, client_id)
        if since:
            fq, bq, nq = fq.filter(File.modified_at >= since), bq.filter(BrowsePage.last_seen >= since), nq.filter(Note.modified_at >= since)
        for term in p.include:
            like = f"%{term}%"
            eq = eq.filter(Event.subject.ilike(like))
            fq = fq.filter(or_(File.name.ilike(like), File.location.ilike(like)))
            bq = bq.filter(or_(BrowsePage.name.ilike(like), BrowsePage.title.ilike(like)))
            nq = nq.filter(or_(Note.title.ilike(like), Note.text.ilike(like), Note.notebook.ilike(like), Note.section.ilike(like)))
        if source in (None, "event"):
            meetings = [{"id": e.id, "snippet": _mark(e.subject or "", p.include), "event": e}
                        for e in eq.order_by(Event.start.desc()).limit(10)]
        if source in (None, "file"):
            files = fq.order_by(File.modified_at.desc()).limit(SIDE_LIMIT).all()
            opened = bq.order_by(BrowsePage.last_seen.desc()).limit(SIDE_LIMIT).all()
        if source in (None, "note"):
            notes = [{"note": n, "snippet": _mark(n.text or n.title or "", p.include)}
                     for n in nq.order_by(Note.modified_at.desc()).limit(SIDE_LIMIT)]
        people = _people(s, p)
    return {"conversations": conversations, "threads": threads, "meetings": meetings, "files": files,
            "opened": opened, "notes": notes, "people": people, "total_conversations": len(best),
            "copilot": _copilot(s, p, source, since, project_id, client_id) if p.include and not person else []}


def _scoped(q, model, project_id: int | None, client_id: int | None):
    if project_id is not None:
        q = q.filter(model.project_id == project_id if project_id else model.project_id.is_(None))
    if client_id:
        q = q.filter(model.client_id == client_id)
    return q


# ---------------------------------------------------------------- shared


def _order(best: dict, threads: dict, sort: str) -> list[str]:
    def recency(k):
        t = threads.get(k)
        ts = best[k]["item_ts"] or (t.last_ts if t else None)
        return _aware(ts) or datetime.min.replace(tzinfo=timezone.utc)

    keys = [k for k in best if k in threads]
    if sort == "recent":
        return sorted(keys, key=recency, reverse=True)
    return sorted(keys, key=lambda k: (best[k]["rank"], recency(k)), reverse=True)


def _senders(s: Session, ids: list[str]) -> dict[str, str]:
    ids = [i for i in ids if i]
    if not ids:
        return {}
    return {i.id: ("You" if i.from_me else i.sender_name) for i in s.query(Item).filter(Item.id.in_(ids))}


def _people(s: Session, p: Parsed) -> list[dict]:
    """People whose name or address matches every plain word, by how often they've written."""
    words = [w for t in p.include for w in t.split()]
    if not words:
        return []
    from sqlalchemy import func

    q = s.query(Item.sender_name, Item.sender_email, func.count(Item.id), func.max(Item.ts)).filter(
        Item.from_me.is_(False), Item.automated.is_(False), Item.sender_email.isnot(None))
    for w in words:
        q = q.filter(or_(Item.sender_name.ilike(f"%{w}%"), Item.sender_email.ilike(f"{w}%"),
                         Item.sender_email.ilike(f"%.{w}%")))
    rows = q.group_by(Item.sender_name, Item.sender_email).order_by(func.count(Item.id).desc()).limit(40).all()
    merged: dict[str, dict] = {}
    for name, email, n, last in rows:
        m = merged.setdefault(email.lower(), {"name": name, "email": email.lower(), "count": 0, "last_ts": None})
        m["count"] += n
        m["last_ts"] = max(filter(None, [_aware(m["last_ts"]), _aware(last)]), default=None)
    out = sorted(merged.values(), key=lambda m: -m["count"])[:6]
    for m in out:
        m["last_ts"] = _iso(m["last_ts"])
    return out


def _mark(text_: str, terms: list[str], ctx: int = 110) -> str:
    """Fallback highlighter: a window around the first hit, with every term wrapped in markers."""
    flat = re.sub(r"\s+", " ", text_ or "").strip()
    if not terms:
        return flat[: ctx * 2]
    low = flat.lower()
    first = min([i for i in (low.find(t) for t in terms) if i >= 0], default=0)
    a, b = max(0, first - ctx), min(len(flat), first + ctx)
    window = ("…" if a else "") + flat[a:b] + ("…" if b < len(flat) else "")
    pattern = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.I)
    return pattern.sub(lambda m: f"{HL_START}{m.group(0)}{HL_STOP}", window)


def _aware(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(dt) -> str | None:
    return _aware(dt).isoformat() if dt else None
