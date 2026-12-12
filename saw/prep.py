"""Meeting prep: a brief for one meeting, from everything WorkStation already knows.

Gathers the meeting (agenda, who's coming), each person (directory title and manager, what we've had going
lately), the topic's open loops, tasks and recent decisions, earlier meetings in the series (with recaps),
and the documents and notes that matter (including ones I've had open in the browser). The model turns it
into a short brief: what it's for, where things stand, who's who, open loops, talking points, watch-outs
and what to have open. Cached per meeting until I ask again.
"""

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_
from sqlalchemy.orm import Session

from .calendar_kind import is_background
from .collect.people import lookup, profiles
from . import llm_usage
from .config import settings
from .followup import open_lists
from .knowledge import profile_text
from .mcp import McpClient, McpError
from .models import BrowsePage, Client, Event, File, Item, Note, Project, SyncState, Task, Thread
from .state import get_state, set_state
from .text import aware, iso_z

log = logging.getLogger(__name__)

SOURCE_VERSION = 7  # both kinds of brief must pass the same ownership checks when built and when read
MAX_PEOPLE = 12
LOOKUPS = 8
CLOSED = ("done", "dismissed", "acknowledged")

SYSTEM = """You are WorkStation, preparing {given} for a meeting. You get the meeting, the people, the
conversations, tasks, decisions, earlier meetings in the series, and documents and notes, each with an
id (c1, f1, n1, e1...). Write a brief {given} can read in two minutes, just before the meeting.

Rules:
- Specific and grounded: names, dates, numbers, what was actually said or decided. No filler, no generic
  meeting advice. If something isn't in the material, don't invent it; leave it out.
- Who's who: for each person, their role (title, organisation) and what's live between them and {given}.
  Skip people with nothing useful to say about them. Mark anyone {given} hasn't dealt with before.
- Open loops: things still open that are likely to come up: asked of {given}, promised by {given}, or
  waiting on others. Say who owns each.
- Talking points: what {given} should raise, ask or decide, in priority order. At most 6.
- For each talking point and each thing to do before the meeting, cite the id of the conversation,
  document, note or earlier meeting that supports it. Use only ids in this material. If you have no
  direct source, use null. Put the id in "ref", never in the text. Do not supply links.
- Watch-outs: risks, tensions, sensitivities or anything that changed since last time. Can be empty.
- Documents: the few worth having open, and why. Use the ids.
- {english}. Plain, direct sentences.

Respond with JSON only:
{{"headline": "one sentence: what this meeting is for and what {given} needs from it",
  "context": "2-4 sentences: where things stand going in",
  "people": [{{"name": "...", "role": "title, organisation", "note": "what's live with them", "new": false}}],
  "open_loops": [{{"text": "...", "owner": "me | them | a name", "ref": "c1"}}],
  "talking_points": [{{"text": "...", "ref": "c1"}}],
  "watch_outs": ["..."],
  "documents": [{{"ref": "f1", "why": "..."}}],
  "before": [{{"text": "anything to do or read before it starts", "ref": "f1"}}]}}"""


def _key(event_id: str) -> str:
    return "prep:sha256:" + hashlib.sha256(event_id.encode("utf-8")).hexdigest()


def _legacy_key(event_id: str) -> str:
    return f"prep:{event_id}"[:512]


def current_brief(saved: dict) -> bool:
    # Old model prose can repeat material from an unrelated meeting even if its link is removed.
    return saved.get("source_version") == SOURCE_VERSION


def get_prep(s: Session, event_id: str) -> dict | None:
    saved = get_state(s, _key(event_id))
    if saved is None:
        saved = get_state(s, _legacy_key(event_id))
    # Long event ids can share a legacy key. Never open another meeting's sources.
    if not isinstance(saved, dict) or saved.get("event_id") != event_id or not current_brief(saved):
        return None
    # A brief built while the meeting had another client or series may cite that client's meetings.
    event = s.get(Event, event_id)
    if event is not None and (saved.get("client_id"), saved.get("series_master_id")) != (event.client_id, event.series_master_id):
        return None
    # Earlier meetings and their recaps can be refiled after the brief was saved.
    for src in (saved.get("sources") or {}).values():
        if isinstance(src, dict) and src.get("type") == "meeting" and event is not None:
            previous = s.get(Event, src["event_id"]) if src.get("event_id") else None
            recap = s.get(Thread, src["key"]) if src.get("key") else None
            if not _same_owner(s, event, previous, recap):
                return None
    return saved


def _owners(s: Session, *rows) -> set[tuple[str, int]]:
    """Who the rows are filed under: a client, directly or through its topic, or else the topic itself."""
    out = set()
    for row in rows:
        if row is None:
            continue
        if row.client_id is not None:
            out.add(("client", row.client_id))
        if row.project_id is not None:
            topic = s.get(Project, row.project_id)
            out.add(("client", topic.client_id) if topic is not None and topic.client_id is not None else ("topic", row.project_id))
    return out


def _same_owner(s: Session, event: Event, previous: Event | None, recap: Thread | None) -> bool:
    """An earlier meeting may be cited only if nothing files it, or its recap, anywhere the meeting isn't."""
    theirs = _owners(s, previous, recap)
    if not theirs:
        return True
    mine = _owners(s, event)
    return bool(mine) and len(mine | theirs) == 1


def _clip(text: str | None, n: int) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()[:n]


def _local(dt: datetime | None) -> str:
    if not dt:
        return "?"
    return aware(dt).astimezone(ZoneInfo(settings.timezone)).strftime("%a %d %b %Y %I:%M %p")


def _people_profiles(s: Session, emails: list[str], client: McpClient | None) -> dict[str, dict]:
    known = profiles(s)
    if client:
        missing = [e for e in emails if e not in known][:LOOKUPS]
        for e in missing:
            try:
                known[e] = {**lookup(client, e), "fetched": iso_z(datetime.now(timezone.utc))}
            except McpError as err:
                log.info("prep profile %s: %s", e, str(err)[:100])
        if missing:
            set_state(s, "people.profiles", known)
    return known


def gather(s: Session, e: Event, me_email: str, client: McpClient | None = None) -> tuple[str, dict]:
    """The material for the brief, as prompt text, and the id -> source map."""
    text, refs, _ = _gather(s, e, me_email, client)
    return text, refs


def _earlier_meetings(s: Session, event: Event):
    """Use the calendar series or an exact subject within an assigned client."""
    matches = []
    if event.series_master_id:
        matches.append(Event.series_master_id == event.series_master_id)
    if event.client_id is not None and event.subject:
        matches.append((Event.client_id == event.client_id) & (Event.subject == event.subject))
    if not matches:
        return

    earlier = s.query(Event).filter(or_(*matches), Event.start < event.start,
                                    Event.cancelled.is_(False), Event.personal.is_(False))
    count = 0
    for previous in earlier.order_by(Event.start.desc()).yield_per(25):
        if event.series_master_id and previous.series_master_id and previous.series_master_id != event.series_master_id:
            continue
        # A known owner on the invitation or its recap outranks a matching title or series.
        if not _same_owner(s, event, previous, s.get(Thread, f"event:{previous.ical_uid or previous.id}")):
            continue
        if not is_background(previous):
            yield previous
            count += 1
            if count == 3:
                break


def _gather(s: Session, e: Event, me_email: str, client: McpClient | None) -> tuple[str, dict, dict]:
    """Keep the structured facts alongside the prompt so the plain brief needs no model or second query."""
    plain = _clean({}, {})
    plain["invitation"] = e.web_link
    plain["context"] = _clip(e.body_preview, 1200)
    plain["earlier"] = []
    now = datetime.now(timezone.utc)
    me = me_email.lower()
    refs: dict[str, dict] = {}
    topic = s.get(Project, e.project_id) if e.project_id else None
    client_row = s.get(Client, e.client_id) if e.client_id else None
    attendees = [a for a in (e.attendees or []) if isinstance(a, dict) and (a.get("email") or "").lower() != me]
    emails = list(dict.fromkeys(a["email"].lower() for a in attendees if a.get("email")))[:MAX_PEOPLE]
    if e.organizer_email and e.organizer_email.lower() not in emails and e.organizer_email.lower() != me:
        emails.insert(0, e.organizer_email.lower())
    known = _people_profiles(s, emails, client)

    parts = [
        f"Now: {_local(now)} (say \"today\" or \"tomorrow\" relative to this, not to the meeting)",
        f"Meeting: {e.subject or '(no subject)'}",
        f"When: {_local(e.start)} to {_local(e.end)}" + (" (online)" if e.join_url else "") + (f" at {e.location}" if e.location else ""),
        f"Organiser: {e.organizer_name or '?'}" + (" (me)" if (e.organizer_email or "").lower() == me else ""),
        f"Client: {client_row.name if client_row else 'none'}; topic: {f'{topic.name} ({topic.kind})' if topic else 'none'}",
    ]
    if e.body_preview:
        parts.append("Invitation text / agenda: " + _clip(e.body_preview, 1200))

    # People, and what's been going on with each lately.
    since = now - timedelta(days=60)
    items = (s.query(Item.thread_key, Item.sender_email, Item.participants, Item.from_me, Item.ts)
             .filter(Item.ts >= since, Item.automated.is_(False)).all())
    threads_by_person: dict[str, dict[str, datetime]] = {x: {} for x in emails}
    for key, sender, participants, from_me, ts in items:
        involved = {(sender or "").lower()} if not from_me else set()
        involved |= {(p.get("email") or "").lower() for p in (participants or []) if isinstance(p, dict)}
        for x in emails:
            if x in involved:
                prev = threads_by_person[x].get(key)
                threads_by_person[x][key] = max(prev, ts) if prev else ts
    all_keys = {k for d in threads_by_person.values() for k in d}
    topic_threads = []
    if topic or client_row:
        tq = s.query(Thread).filter(Thread.last_ts >= now - timedelta(days=45), Thread.automated.is_(False))
        tq = tq.filter(Thread.project_id == topic.id) if topic else tq.filter(Thread.client_id == client_row.id)
        topic_threads = tq.order_by(Thread.last_ts.desc()).limit(15).all()
    threads = {t.key: t for t in s.query(Thread).filter(Thread.key.in_(list(all_keys) or ["-"]))} if all_keys else {}
    threads.update({t.key: t for t in topic_threads})
    # A recap can also arrive via a shared attendee or topic. Apply the same boundary there.
    earlier = list(_earlier_meetings(s, e))
    recaps = {f"event:{pe.ical_uid or pe.id}" for pe in earlier}
    threads = {k: t for k, t in threads.items() if t.source != "recap" or k in recaps}
    cid = {k: f"c{i + 1}" for i, k in enumerate(threads)}
    for k, t in threads.items():
        refs[cid[k]] = {"type": "conversation", "key": k, "title": t.title}

    people = []
    for x in emails:
        prof = known.get(x) or {}
        fallback = e.organizer_name if x == (e.organizer_email or "").lower() else None
        name = prof.get("displayName") or next((a.get("name") for a in attendees if (a.get("email") or "").lower() == x), None) or fallback or x
        role = ", ".join(v for v in (prof.get("jobTitle"), prof.get("department"), prof.get("companyName")) if v) or (
            "outside my organisation" if prof.get("external") else "")
        mgr = f"; manager {prof['manager']}" if prof.get("manager") else ""
        recent = sorted(threads_by_person.get(x, {}).items(), key=lambda kv: kv[1], reverse=True)[:4]
        with_them = "; ".join(f"[{cid[k]}] {threads[k].title} ({aware(ts).date()})" for k, ts in recent if k in threads)
        resp = next((a.get("response") for a in attendees if (a.get("email") or "").lower() == x), None)
        plain["people"].append({"name": name or x, "role": role, "note": "", "new": False})
        people.append(f"- {name} <{x}> {role}{mgr}" + (f" | RSVP {resp}" if resp else "")
                      + (f" | recent with me: {with_them}" if with_them else " | no recent conversations with me"))
    for a in attendees:
        if (a.get("email") or "").lower() not in emails and (a.get("name") or a.get("email")):
            plain["people"].append({"name": a.get("name") or a["email"], "role": "", "note": "", "new": False})
    parts.append("People:\n" + ("\n".join(people) or "just me"))

    conv = []
    lists = open_lists(s, list(threads.values()))  # leaves out what I've marked done, no longer needed or on hold
    for k, t in sorted(threads.items(), key=lambda pair: aware(pair[1].last_ts) or since, reverse=True):
        loops = []
        for label, arr in (("asked of me", lists[k]["asks"]), ("I said I'd", lists[k]["mine"]),
                           ("they said they'd", lists[k]["theirs"])):
            texts = [a.get("text") for a in arr if a.get("text")]
            if texts:
                loops.append(f"{label}: " + "; ".join(texts[:3]))
        if t.status not in CLOSED and not t.automated:
            for kind, owner in (("asks", "You"), ("mine", "You"), ("theirs", "Others")):
                for a in lists[k][kind]:
                    if a.get("text"):
                        plain["open_loops"].append({"text": a["text"], "owner": a.get("who") or owner, "ref": cid[k]})
        if t.decisions:
            loops.append("decided: " + "; ".join(d for d in t.decisions[:3] if isinstance(d, str)))
        conv.append(f"[{cid[k]}] {t.title} | {t.source} | status {t.status} | last {aware(t.last_ts).date() if t.last_ts else '?'}\n"
                    f"  {_clip(t.summary, 450)}" + (f"\n  {_clip(' | '.join(loops), 450)}" if loops else ""))
    parts.append("Conversations:\n" + ("\n".join(conv) or "none"))

    # Tasks on the topic or client.
    if topic or client_row:
        tq = s.query(Task).filter(Task.status != "completed")
        tq = tq.filter(Task.project_id == topic.id) if topic else tq.filter(Task.client_id == client_row.id)
        tasks = [f"- {t.title}" + (f" (due {aware(t.due_at).date()})" if t.due_at else "") + f" [{t.source}]" for t in tq.limit(10)]
        if tasks:
            parts.append("My open tasks here:\n" + "\n".join(tasks))

    if earlier:
        lines = []
        for i, pe in enumerate(earlier):
            rid = f"e{i + 1}"
            recap = s.get(Thread, f"event:{pe.ical_uid or pe.id}")
            refs[rid] = {"type": "meeting", "title": pe.subject, "start": iso_z(aware(pe.start)),
                         "url": pe.web_link, "key": recap.key if recap else None, "event_id": pe.id}
            plain["earlier"].append({"ref": rid, "summary": _clip(recap.summary, 500) if recap else ""})
            lines.append(f"[{rid}] {_local(pe.start)}" + (f": recap: {_clip(recap.summary, 500)}" if recap and recap.summary else ""))
        if lines:
            parts.append("Earlier meetings in this series:\n" + "\n".join(lines))

    # Documents: filed or shared for the topic/client, and ones I've had open lately; and my notes.
    docs = []
    if topic or client_row:
        fq = s.query(File).filter(File.is_folder.is_(False))
        fq = fq.filter(File.project_id == topic.id) if topic else fq.filter(File.client_id == client_row.id)
        for f in fq.order_by(File.modified_at.desc().nullslast()).limit(8):
            fid = f"f{len(docs) + 1}"
            refs[fid] = {"type": "file", "name": f.name, "url": f.web_url}
            docs.append(f"[{fid}] {f.name} | {f.origin} | modified {aware(f.modified_at).date() if f.modified_at else '?'} by {f.modified_by or '?'}")
        bq = s.query(BrowsePage).filter(BrowsePage.kind == "doc", BrowsePage.last_seen >= now - timedelta(days=30))
        bq = bq.filter(BrowsePage.project_id == topic.id) if topic else bq.filter(BrowsePage.client_id == client_row.id)
        for b in bq.order_by(BrowsePage.last_seen.desc()).limit(6):
            fid = f"f{len(docs) + 1}"
            refs[fid] = {"type": "file", "name": b.name or b.title, "url": b.url}
            docs.append(f"[{fid}] {b.name or b.title} | I had it open {aware(b.last_seen).date()} ({b.visits} visits)")
        nq = s.query(Note)
        nq = nq.filter(Note.project_id == topic.id) if topic else nq.filter(Note.client_id == client_row.id)
        for i, n in enumerate(nq.order_by(Note.modified_at.desc()).limit(4)):
            nid = f"n{i + 1}"
            refs[nid] = {"type": "note", "name": n.title, "url": n.web_url}
            docs.append(f"[{nid}] OneNote: {n.notebook} > {n.section} > {n.title} ({aware(n.modified_at).date() if n.modified_at else '?'}): "
                        f"{_clip(n.text, 500)}")
    parts.append("Documents and notes:\n" + ("\n".join(docs) or "none found"))
    seen = set()
    for rid, src in refs.items():
        if src["type"] in ("file", "note"):
            key = src.get("url") or rid
            if key not in seen:
                plain["documents"].append({"ref": rid, "why": ""})
                seen.add(key)
    return "\n\n".join(parts), refs, plain


def prepare(s: Session, event_id: str, client: McpClient | None = None, complete=None) -> dict:
    from .analyse import complete_json

    e = s.get(Event, event_id)
    if not e:
        raise LookupError("Meeting not found")
    me = get_state(s, "me") or {}
    material, refs, brief = _gather(s, e, me.get("email") or "", client)
    use_model = settings.llm_enabled or complete is not None
    if use_model:
        given = me.get("given") or "the user"
        known = profile_text(s, ("role", "work", "client", "person", "preference"), limit=30, chars=2000)
        system = SYSTEM.format(english=settings.english, given=given) + (f"\n\nWhat you know about {given}:\n{known}" if known else "")
        with llm_usage.task("prep"):
            data = (complete or complete_json)(system, material)
        brief = _clean(data, refs)
    out = {
        "event_id": e.id,
        "subject": e.subject,
        "start": iso_z(aware(e.start)),
        "generated_at": iso_z(datetime.now(timezone.utc)),
        "model": use_model,
        "source_version": SOURCE_VERSION,
        "client_id": e.client_id,
        "series_master_id": e.series_master_id,
        "brief": brief,
        "sources": {k: v for k, v in refs.items()},
        "counts": {t: sum(1 for r in refs.values() if r["type"] == t) for t in ("conversation", "file", "note", "meeting")},
    }
    # Retire only this meeting's old brief so the index cannot show its stale timestamp.
    legacy = s.get(SyncState, _legacy_key(e.id))
    if legacy and isinstance(legacy.value, dict) and legacy.value.get("event_id") == e.id:
        s.delete(legacy)
    set_state(s, _key(e.id), out)
    return out


def _points(rows, refs: dict, limit: int) -> list:
    """Only a reference from this prompt can supply a link. Older strings remain unsourced suggestions."""
    out = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, str) and row.strip():
            out.append(row.strip()[:500])
        elif isinstance(row, dict) and isinstance(row.get("text"), str) and row["text"].strip():
            ref = row.get("ref")
            source = refs.get(ref) if isinstance(ref, str) else None
            linked = source and (
                (source["type"] in ("conversation", "meeting") and source.get("key"))
                or (source["type"] in ("file", "note", "meeting") and source.get("url")))
            out.append({"text": row["text"].strip()[:500], "ref": ref if linked else None})
        if len(out) == limit:
            break
    return out


def _clean(data: dict, refs: dict) -> dict:
    def strs(v, n=8):
        return [str(x)[:500] for x in (v or []) if isinstance(x, (str, int, float)) and str(x).strip()][:n]

    def objs(v, n=12):
        return [x for x in (v or []) if isinstance(x, dict)][:n]

    return {
        "headline": str(data.get("headline") or "")[:500],
        "context": str(data.get("context") or "")[:1500],
        "people": [{"name": str(p.get("name") or "")[:120], "role": str(p.get("role") or "")[:200],
                    "note": str(p.get("note") or "")[:400], "new": bool(p.get("new"))} for p in objs(data.get("people"), 15)],
        "open_loops": [{"text": str(o.get("text") or "")[:400], "owner": str(o.get("owner") or "")[:60],
                        "ref": o.get("ref") if isinstance(o.get("ref"), str) and o["ref"] in refs else None} for o in objs(data.get("open_loops"))],
        "talking_points": _points(data.get("talking_points"), refs, 6),
        "watch_outs": strs(data.get("watch_outs"), 5),
        "documents": [{"ref": d["ref"], "why": str(d.get("why") or "")[:300]} for d in objs(data.get("documents"), 8)
                      if isinstance(d.get("ref"), str) and d["ref"] in refs],
        "before": _points(data.get("before"), refs, 5),
    }
