"""Viva Engage: the conversations in my Engage network that matter to me.

Two feeds come through the proxy's read-only Viva Engage connector, most recent activity first, back to
where the last run stopped: my Following feed (communities I'm in, people I follow, threads I'm in) and
everything public in the network. A thread is kept when:

  me       I started it, replied, or was @mentioned or invited to it (in the Following feed, threads with
           replies the feed doesn't show are read in full to check)
  topic    it mentions one of my clients, topics or themes
  interest it mentions one of my Engage interests (Settings > Viva Engage; "Cowork" and "Agent 365" to
           start with): subjects I follow on Engage without them being a client or topic
  people   one of the people I work with most (by email and Teams) started it; a reply from them isn't
           enough, as some colleagues answer everything in the wellbeing and social communities

Kept threads are read in full and stored as conversations (source "engage"), so they turn up in
Conversations, on topic, client and person pages, in search and in Ask. Threads I'm not in are FYI:
they're never analysed for asks of me.
"""

import logging
import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from ..assign import active_clients, active_projects
from ..config import settings
from ..mcp import McpError
from ..models import Item, Thread
from ..rules import _keyword_hits, match
from ..state import get_state, set_state
from ..text import aware, iso_z, parse_dt, redact
from .base import Ctx

log = logging.getLogger(__name__)

FEEDS = (("following", "/v3/messages/following.json"), ("all", "/v3/messages.json"))
STATE = "engage.feeds"
BODY_LIMIT = 4000
WHY_ORDER = ("me", "topic", "interest", "people")
INTERESTS_KEY = "engage.interests"
DEFAULT_INTERESTS = ["Cowork", "Agent 365"]


def interests(s) -> list[str]:
    value = get_state(s, INTERESTS_KEY)
    return list(DEFAULT_INTERESTS if value is None else value)


def involves_me(meta: dict | None) -> bool:
    """For Engage items and threads: am I in it (as opposed to it being about my work)?"""
    return "me" in ((meta or {}).get("why") or [])


def bystander(source: str | None, meta: dict | None) -> bool:
    return source == "engage" and not involves_me(meta)


def _ts(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y/%m/%d %H:%M:%S %z")
    except (TypeError, ValueError):
        return aware(parse_dt(value))


def close_people(ctx: Ctx) -> set[str]:
    """The people I deal with most by email and Teams over the last 60 days."""
    counts: Counter = Counter()
    rows = (ctx.s.query(Item.sender_email, Item.participants, Item.from_me)
            .filter(Item.ts >= ctx.now - timedelta(days=60), Item.automated.is_(False), Item.source.in_(("mail", "chat"))))
    for sender, participants, from_me in rows:
        if from_me:
            for p in participants or []:
                if isinstance(p, dict) and p.get("email"):
                    counts[p["email"].lower()] += 1
        elif sender:
            counts[sender.lower()] += 2
    me = ctx.me.email.lower()
    return {e for e, n in counts.most_common(settings.engage_close_people) if n >= 6 and e != me}


class _Refs:
    """Users, groups and threads referenced by the feeds, collected as we go."""

    def __init__(self):
        self.users: dict[int, dict] = {}
        self.groups: dict[int, str] = {}
        self.threads: dict[int, dict] = {}
        self.tags: dict[int, str] = {}

    def name(self, kind: str, rid: int) -> str:
        if kind == "user":
            return "@" + ((self.users.get(rid) or {}).get("name") or "someone")
        if kind == "group":
            return self.groups.get(rid) or "a community"
        return "#" + (self.tags.get(rid) or "tag")

    def add(self, res: dict) -> None:
        for r in res.get("references") or []:
            if not isinstance(r, dict) or r.get("id") is None:
                continue
            if r.get("type") == "user":
                self.users[r["id"]] = {"name": r.get("full_name") or r.get("name"), "email": (r.get("email") or "").lower() or None}
            elif r.get("type") == "group":
                self.groups[r["id"]] = r.get("full_name") or r.get("name") or "a community"
            elif r.get("type") == "thread":
                self.threads[r["id"]] = r
            elif r.get("type") == "tag":
                self.tags[r["id"]] = r.get("name") or "tag"


TOKEN = re.compile(r"\[\[(user|tag|group):(\d+)\]\]")


def _text(m: dict, refs: "_Refs | None" = None) -> str:
    """The message as people see it: @mentions and #tags spelled out (Engage stores them as [[user:123]])."""
    body = (m.get("body") or {}).get("plain") or ""
    parsed = (m.get("body") or {}).get("parsed") or ""
    if refs is not None and TOKEN.search(parsed):
        body = TOKEN.sub(lambda t: refs.name(t.group(1), int(t.group(2))), parsed)
    extra = [a.get("content_excerpt") or a.get("name") or "" for a in m.get("attachments") or [] if isinstance(a, dict)]
    return "\n".join([m.get("title") or "", body] + extra).strip()


def _activity(msgs: list[dict], ref: dict | None) -> datetime | None:
    times = [_ts(m.get("created_at")) for m in msgs]
    times.append(_ts(((ref or {}).get("stats") or {}).get("latest_reply_at")))
    times = [t for t in times if t]
    return max(times) if times else None


def reasons(msgs: list[dict], ref: dict | None, me_id, refs: _Refs, close: set[str], topics, clients,
            likes: list[str] | tuple = ()) -> set[str]:
    why = set()
    tag = f"[[user:{me_id}]]"
    for m in msgs:
        if me_id and (m.get("sender_id") == me_id or me_id in (m.get("notified_user_ids") or [])
                      or tag in ((m.get("body") or {}).get("parsed") or "")):
            why.add("me")
    if me_id and me_id in ((ref or {}).get("invited_user_ids") or []):
        why.add("me")
    text = "\n".join(_text(x, refs) for x in msgs)
    m = match(topics, clients, text, [])  # everyone's at my own organisation on Engage: no domain evidence
    if m.topic_id or m.client_id or m.theme_ids:
        why.add("topic")
    if likes and _keyword_hits(likes, text.lower()):
        why.add("interest")
    starter = next((x for x in msgs if x.get("id") == x.get("thread_id")), None)
    if starter and (refs.users.get(starter.get("sender_id")) or {}).get("email") in close:
        why.add("people")
    return why


def _thread_messages(ctx: Ctx, tid, refs: _Refs) -> list[dict]:
    out: dict = {}
    query: dict = {}
    for _ in range(settings.engage_thread_pages):
        try:
            res = ctx.client.rest("engage", f"/v3/messages/in_thread/{tid}.json", query)
        except McpError as e:
            if not out:
                raise
            log.info("older messages of Engage thread %s: %s", tid, str(e)[:160])
            break
        refs.add(res)
        vals = [m for m in res.get("value") or [] if isinstance(m, dict) and m.get("id")]
        new = [m for m in vals if m["id"] not in out]
        out.update({m["id"]: m for m in vals})
        if not new or not (res.get("meta") or {}).get("older_available"):
            break
        query = {"older_than": min(m["id"] for m in vals)}
    return sorted(out.values(), key=lambda m: m["id"])


def _title(starter: dict | None, existing: str | None) -> str:
    if starter:
        if starter.get("title"):
            return starter["title"][:200]
        for line in ((starter.get("body") or {}).get("plain") or "").splitlines():
            if line.strip():
                line = line.strip()
                return line if len(line) <= 140 else line[:137].rstrip() + "…"
    return existing or "Viva Engage conversation"


def _store(ctx: Ctx, tid, msgs: list[dict], why: set[str], refs: _Refs, me_id) -> bool:
    key = f"engage:{tid}"
    existing = ctx.s.get(Thread, key)
    starter = next((m for m in msgs if m["id"] == tid or not m.get("replied_to_id")), None)
    title = _title(starter, existing.title if existing else None)
    gid = (starter or msgs[0]).get("group_id")
    if gid:
        place = refs.groups.get(gid) or "a community"
    else:
        owner = (refs.users.get((starter or msgs[0]).get("sender_id")) or {}).get("name")
        place = f"{owner}'s storyline" if owner else "a storyline"
    people, seen = [], set()
    for m in msgs:
        for uid in [m.get("sender_id")] + list(m.get("notified_user_ids") or []):
            u = refs.users.get(uid) or {}
            if u.get("email") and u["email"] not in seen:
                seen.add(u["email"])
                people.append({"name": u.get("name"), "email": u["email"]})
    people = people[:40]
    body = "\n".join(_text(m, refs) for m in msgs)
    if ctx.excl.drop_reason(title, body, people, "", ctx.me.email):
        ctx.bump("engage_excluded")
        return False
    order = [w for w in WHY_ORDER if w in why]
    for m in msgs:
        ts = _ts(m.get("created_at"))
        text = _text(m, refs)
        if not ts or not text:
            continue
        u = refs.users.get(m.get("sender_id")) or {}
        from_me = bool(me_id) and m.get("sender_id") == me_id
        ctx.s.merge(Item(
            id=f"engage:{m['id']}", source="engage", thread_key=key, title=title,
            sender_name=ctx.me.name if from_me else u.get("name"),
            sender_email=ctx.me.email if from_me else u.get("email"),
            from_me=from_me, participants=people, ts=ts, body=redact(text)[:BODY_LIMIT], web_url=m.get("web_url"),
            meta={"place": place, "group_id": gid, "thread_id": tid, "why": order, "kind": m.get("message_type"),
                  "likes": (m.get("liked_by") or {}).get("count") or 0},
            automated=False,
        ))
        ctx.bump("engage_messages_stored")
    ctx.touched.add(key)
    return True


def collect_engage(ctx: Ctx) -> None:
    if not settings.engage_enabled:
        return
    last = parse_dt(get_state(ctx.s, "engage.last_run"))
    if last and ctx.now - aware(last) < timedelta(minutes=settings.engage_every_minutes):
        ctx.stats["engage_skipped"] = 1
        return
    state = dict(get_state(ctx.s, STATE) or {})
    me_id = state.get("me")
    topics, clients = active_projects(ctx.s), active_clients(ctx.s)
    close = close_people(ctx)
    likes = interests(ctx.s)
    refs = _Refs()
    budget = settings.engage_threads_per_run
    done: set = set()
    for feed, path in FEEDS:
        days = settings.engage_first_days if feed == "following" else settings.engage_all_first_days
        floor = aware(parse_dt((state.get(feed) or {}).get("until"))) or ctx.now - timedelta(days=days)
        newest, complete = floor, True
        query = {"threaded": "extended", "limit": 20}
        for _ in range(settings.engage_max_pages):
            try:
                res = ctx.client.rest("engage", path, query)
            except McpError as e:
                log.warning("Engage %s feed failed: %s", feed, str(e)[:200])
                ctx.bump("engage_errors")
                complete = False
                break
            ctx.bump("engage_pages")
            me_id = me_id or (res.get("meta") or {}).get("current_user_id")
            refs.add(res)
            starters = [m for m in res.get("value") or [] if isinstance(m, dict) and m.get("thread_id")]
            extended = res.get("threaded_extended") or {}
            any_new = False
            for m in starters:
                tid = m["thread_id"]
                msgs = [m] + [x for x in extended.get(str(m["id"])) or [] if isinstance(x, dict)]
                act = _activity(msgs, refs.threads.get(tid))
                if not act or act <= floor:
                    continue
                any_new = True
                newest = max(newest, act)
                if tid in done:
                    continue
                done.add(tid)
                known = ctx.s.get(Thread, f"engage:{tid}")
                if known and known.last_ts and aware(known.last_ts) >= act:
                    continue  # nothing new since I stored it
                ref = refs.threads.get(tid)
                why = reasons(msgs, ref, me_id, refs, close, topics, clients, likes)
                # The feed shows a thread's first and latest two messages; I may have replied in between.
                hidden = ((ref or {}).get("stats") or {}).get("updates", 0) > len(msgs) - 1
                if not why and not known and not (feed == "following" and hidden):
                    ctx.bump("engage_skipped_threads")
                    continue
                if budget <= 0:
                    complete = False  # come back for the rest next run
                    continue
                budget -= 1
                try:
                    full = _thread_messages(ctx, tid, refs)
                except McpError as e:
                    log.info("Engage thread %s failed: %s", tid, str(e)[:160])
                    ctx.bump("engage_errors")
                    complete = False
                    continue
                full = full or msgs
                why |= reasons(full, ref, me_id, refs, close, topics, clients, likes)
                if known:
                    why |= set(((known.meta or {}).get("why")) or [])
                if why and _store(ctx, tid, full, why, refs, me_id):
                    ctx.bump("engage_threads_stored")
                elif not why:
                    ctx.bump("engage_skipped_threads")
            nxt = res.get("nextLink")
            older = parse_qs(urlsplit(nxt).query).get("older_than") if nxt else None
            if not any_new or not older:
                break
            query = {**query, "older_than": older[0]}
        # Out of pages on a busy feed: carry on from the newest next time (it's best effort beyond the cap).
        if complete:
            state[feed] = {"until": iso_z(newest)}
        ctx.s.flush()
    state["me"] = me_id
    set_state(ctx.s, STATE, state)
    set_state(ctx.s, "engage.last_run", iso_z(ctx.now))
