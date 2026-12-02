"""Evidence that an item in Asked of me, I said I'd or Waiting on others may be finished.

For one item, the messages and meetings since it was said that could show it was done, is no longer needed, or is
waiting on something: later replies in the same conversation (from me for asks and my promises, from them for
theirs), my messages with the person named in it in other conversations, messages anywhere that mention them or what
it's about, other people saying it's done, and meetings held with them since.

Only what's already in the database: no Graph calls. `candidates` is pure, so it can be tried on real data without
changing anything (scripts/followup_check_dry_run.py).
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from .calendar_kind import is_background
from .followup import Followup, _aware
from .followup_rules import MAX_MEETING, names_in, source
from .models import Event, Item, Thread

MAX_EVIDENCE = 12  # snippets per item
MAX_PLAIN = 4  # ...of which messages from its own conversation that share no words with it
CLIP = 400  # characters per snippet
LOOKBACK = timedelta(days=30)  # how far back messages are read
BODY = 2000  # characters of each message read
ORIGIN_WINDOW = timedelta(days=2)  # how far before its likeliest message an item may first have been said
REPLY_SOON = timedelta(days=1)  # a reply in the same conversation this soon counts even if it shares no words
SMALL = 3  # in a conversation with this many others or fewer, an item that names no one is about them

STOP = {
    "about", "after", "again", "also", "and", "any", "anything", "before", "being", "both", "call", "can", "change",
    "changes", "check", "could", "directly", "does", "doing", "done", "each", "email", "from", "further", "get",
    "give", "have", "help", "into", "items", "just", "know", "later", "let", "like", "loryan", "make", "monday",
    "more", "need", "needs", "next", "once", "other", "over", "please", "prepare", "ready", "reply", "said", "send",
    "share", "show", "some", "soon", "still", "sunday", "saturday", "tuesday", "wednesday", "thursday", "friday",
    "than", "that", "their", "them", "then", "there", "these", "they", "thing", "things", "this", "today",
    "tomorrow", "try", "update", "updated", "updates", "very", "want", "week", "what", "when", "where", "which",
    "while", "will", "with", "work", "working", "would", "your", "afternoon", "morning", "evening", "based",
    "conversation", "message", "meeting", "team", "teams", "chat", "time",
    # the analysis's notes on an item ("completion is not confirmed"), not what it's about
    "completion", "confirmed", "unconfirmed", "unclear", "shown", "specified", "details", "tentative", "timing",
}
DONE = re.compile(r"\b(?:done|sorted|completed?|finished|deployed|installed|fixed|resolved|shipped|delivered|"
                  r"all good|working now|works now|is live|live now|up and running|went ahead|taken care|took care|"
                  r"(?:was|were) able to|managed to|got it (?:working|going|running)|"
                  r"no longer need\w*|not needed|don'?t need|no need|cancel+ed|called off|sent (?:it|this|that|you))\b",
                  re.I)


def stem(w: str) -> str:
    return w[:6]


def tokens(text: str | None) -> set[str]:
    return {stem(w) for w in re.findall(r"[a-z0-9][a-z0-9'’-]{2,}", (text or "").lower())}


def keywords(text: str, names: set[str]) -> set[str]:
    """What an item is about: its longer words, less common ones and the people in it."""
    out = set()
    for w in re.findall(r"[A-Za-z0-9][\w'’-]{2,}", text or ""):
        lw = re.sub(r"['’]s$", "", w.lower())
        if lw in STOP or len(lw) < 4:
            continue
        out.add(stem(lw))
    return out - names


def _first(name: str | None) -> str:
    m = re.match(r"\s*([A-Za-z][\w'’-]*)", name or "")
    return stem(m[1].lower()) if m else ""


def _clip(text: str | None, n: int = CLIP) -> str:
    body = re.sub(r"\s+", " ", text or "").strip()
    return body[:n - 1] + "…" if len(body) > n else body


def passage(text: str | None, words: set[str], n: int = CLIP) -> str:
    """The part of a message most about the item: from the sentence sharing most of its words (a "done" breaks
    ties), with the sentence before it if there's room, up to n characters. A long email's opening lines are often
    about something else."""
    body = re.sub(r"\s+", " ", text or "").strip()
    if len(body) <= n or not words:
        return _clip(body, n)
    sents = re.split(r"(?<=[.!?])\s+", body)
    hits = [len(words & tokens(x)) + (0.5 if DONE.search(x) else 0) for x in sents]
    best = max(range(len(sents)), key=lambda i: (hits[i], -i))
    if not hits[best]:
        return _clip(body, n)
    start = best - 1 if best and len(sents[best - 1]) + len(sents[best]) < n else best
    out = " ".join(sents[start:])
    return ("…" if start else "") + _clip(out, n - (1 if start else 0))


def _people(participants, *extra) -> set[str]:
    """First names (stemmed) and emails of everyone listed."""
    out: set[str] = set()
    for p in list(participants or []) + list(extra):
        if isinstance(p, dict):
            name, email = p.get("name"), p.get("email")
        else:
            name, email = (None, p) if p and "@" in str(p) else (p, None)
        if name:
            out.add(_first(name))
        if email:
            out.add(str(email).lower())
    return out - {""}


# --- reading the database --------------------------------------------------------------------------------------------

def load_pool(s: Session, since: datetime, until: datetime | None = None, created_since: datetime | None = None,
              me: dict | None = None) -> list[dict]:
    """Messages since `since` (not automated), each as a plain dict for `candidates`. `created_since` reads only
    messages collected since then."""
    q = s.query(Item.id, Item.thread_key, Item.source, Item.from_me, Item.sender_name, Item.sender_email,
                Item.participants, Item.ts, func.substr(Item.body, 1, BODY)).filter(
        Item.ts > since, Item.automated.is_(False))
    if until is not None:
        q = q.filter(Item.ts <= until)
    if created_since is not None:
        q = q.filter(Item.created_at >= created_since)
    rows = q.all()
    keys = {r[1] for r in rows}
    threads: dict[str, tuple] = {}
    keys_ = list(keys)
    for i in range(0, len(keys_), 500):
        for k, title, auto in s.query(Thread.key, Thread.title, Thread.automated).filter(Thread.key.in_(keys_[i:i + 500])):
            threads[k] = (title, auto)
    mine = _people([], (me or {}).get("email") or "") | ({_first((me or {}).get("name"))} - {""})
    out = []
    for iid, key, src, from_me, sender, sender_email, parts, ts, body in rows:
        title, auto = threads.get(key, (None, False))
        if auto:
            continue
        parts = [p for p in (parts or []) if isinstance(p, dict)]
        people = _people(parts) | (set() if from_me else _people([], {"name": sender, "email": sender_email}))
        out.append({"id": iid, "thread_key": key, "title": title, "source": src, "from_me": bool(from_me),
                    "who": "You" if from_me else (sender or sender_email or "Someone"),
                    "sender": set() if from_me else _people([], {"name": sender, "email": sender_email}),
                    "people": people - mine, "crowd": len(parts) > MAX_MEETING, "ts": _aware(ts), "body": body or "",
                    "words": tokens(body)})
    return out


def load_events(s: Session, since: datetime, until: datetime) -> list[dict]:
    out = []
    for e in (s.query(Event).filter(Event.start > since, Event.start <= until, Event.cancelled.is_(False))
              .order_by(Event.start)):
        people = [a for a in (e.attendees or []) if isinstance(a, dict)]
        if len(people) > MAX_MEETING or is_background(e):
            continue
        out.append({"id": e.id, "subject": e.subject or "(no subject)", "start": _aware(e.start),
                    "people": _people(people, {"name": e.organizer_name, "email": e.organizer_email}),
                    "names": ", ".join(a.get("name") or a.get("email") or "" for a in people[:6])})
    return out


def origin(s: Session, f: Followup, when: datetime | None, words: set[str]) -> tuple[datetime | None, str | None]:
    """When an item was first said, and the words: the earliest message on the side that said it, in the two days
    up to the message it most likely came from, that shares a word with it. The most alike message can be the one
    that did it ("Here's the page") when the conversation was analysed after that, which would hide it."""
    if not when or not words:
        return when, None
    for ts, body, from_me in (s.query(Item.ts, func.substr(Item.body, 1, BODY), Item.from_me)
                              .filter(Item.thread_key == f.thread_key, Item.ts >= when - ORIGIN_WINDOW,
                                      Item.ts <= when).order_by(Item.ts)):
        if bool(from_me) == (f.list == "mine") and words & tokens(body):
            return min(_aware(ts), when), passage(body, words, 240)
    return when, None


def target(s: Session, f: Followup, t: Thread | None, me: dict | None = None, now: datetime | None = None) -> dict:
    """What the search needs to know about one item."""
    src = source(s, f, t)
    my_first = _first((me or {}).get("name"))
    my_email = ((me or {}).get("email") or "").lower()
    names = {stem(n.lower()) for n in names_in(f.text, f.person)} - {my_first, ""}
    people = set(names)
    if f.person and "@" in f.person:
        people.add(f.person.lower())
    others = [p for p in (t.participants if t else None) or []
              if isinstance(p, dict) and (p.get("email") or "").lower() != my_email and _first(p.get("name")) != my_first]
    for p in others:
        if p.get("email") and _first(p.get("name")) in names:
            people.add(p["email"].lower())
    if not names and f.list != "theirs" and len(others) <= SMALL:
        people |= _people(others)  # "I'll send it over" in a chat with Sophie is about Sophie
    # An item that names no one: my messages elsewhere to the people in its conversation, about the same thing
    counterparts = _people(others) - {my_email} if not names and len(others) <= MAX_MEETING else set()
    people.discard(my_email)
    kw = keywords(f.text, names)
    said, said_as = origin(s, f, src["when"], kw | names)
    said = said or _aware(f.first_seen)
    p = f.proposal or {}
    met = [e for e in p.get("evidence") or [] if isinstance(e, dict) and e.get("kind") == "meeting"] \
        if p.get("verdict") == "met" else []
    return {"id": f.id, "list": f.list, "text": f.text, "thread_key": f.thread_key, "said": said,
            "said_as": said_as or src.get("quote"), "names": names, "people": people, "counterparts": counterparts,
            "keywords": kw, "met": met, "now": now or datetime.now(timezone.utc)}


# --- choosing (pure) -------------------------------------------------------------------------------------------------

def _score(tg: dict, m: dict, words: set[str]) -> tuple[str, float] | None:
    same = m["thread_key"] == tg["thread_key"]
    kw = len(tg["keywords"] & m["words"])
    named = bool(tg["names"] & m["words"])
    person = bool(tg["people"] & (m["sender"] if m["crowd"] else m["people"]))
    if not (same or kw or named or person):
        return None
    # "done" counts only near what the item is about, not anywhere in a long email
    said_done = not m["from_me"] and bool(DONE.search(m["body"])) and bool(DONE.search(passage(m["body"], words)))
    if same:
        if m["from_me"] != (tg["list"] == "theirs"):  # the side that would do it
            if kw or named:
                return "reply", 3.0 + min(kw, 3) * 0.2
            # soon after: may be it ("Here you go"); later: chat about something else
            return "reply", 2.0 if m["ts"] <= tg["said"] + REPLY_SOON else 1.2
        return ("said_done", 2.8) if said_done else ("context", 1.0)
    if said_done and (person or named) and kw:
        return "said_done", 2.6 + min(kw, 3) * 0.2
    if person:
        # the person themselves writing since is better evidence than a message they were only copied on
        base = 2.4 if kw or said_done else 2.0 if tg["people"] & m["sender"] else 1.4
        return "with_person", base + min(kw, 3) * 0.2
    acting = m["from_me"] != (tg["list"] == "theirs")
    if kw and acting and tg.get("counterparts", set()) & m["people"]:
        return "with_person", 2.2 + min(kw, 3) * 0.2  # e.g. my email to the people it was promised to
    if (named and kw) or kw >= 2:
        if said_done:
            return "said_done", 2.0
        return "mention", 1.4 + min(kw, 4) * 0.25 + (0.3 if named else 0) + (0.4 if acting else 0)
    return None


def candidates(tg: dict, pool: list[dict], events: list[dict] = (), limit: int = MAX_EVIDENCE) -> list[dict]:
    """The evidence for one item, strongest first up to `limit`, then newest first, each with an id ("<item>.<n>").
    Only a few messages from its own conversation that share no words with it, so that a long chat doesn't crowd out
    what was said elsewhere."""
    found = []
    words = tg["keywords"] | tg["names"]
    for m in pool:
        if not m["ts"] or m["ts"] <= tg["said"] or m["ts"] > tg["now"]:
            continue
        sc = _score(tg, m, words)
        if sc:
            found.append((sc[1], m["ts"], sc[0], m))
    found.sort(key=lambda x: (x[0], x[1]), reverse=True)
    kept, plain, texts = [], 0, set()
    for x in found:
        # the same email often arrives twice (sent copy, forwarded copy): keep one
        text = " ".join((x[3]["body"] or "").lower().split())[:300]
        if text in texts:
            continue
        texts.add(text)
        if x[3]["thread_key"] == tg["thread_key"] and not words & x[3]["words"]:
            plain += 1
            if plain > MAX_PLAIN:
                continue
        kept.append(x)
    found = [(sc, ts, {"kind": kind, "thread_key": m["thread_key"], "item_id": m["id"], "when": ts.isoformat(),
                       "who": m["who"], "quote": passage(m["body"], words), "title": m["title"]})
             for sc, ts, kind, m in kept[:limit]]
    seen = {e.get("event_id") for e in tg.get("met") or []}
    for e in events:
        if e["id"] in seen or not (tg["said"] < e["start"] <= tg["now"]) or not (tg["people"] & e["people"]):
            continue
        found.append((2.4, e["start"], {"kind": "meeting", "thread_key": None, "event_id": e["id"],
                                        "when": e["start"].isoformat(), "who": e["names"], "quote": e["subject"],
                                        "title": e["subject"]}))
    for e in tg.get("met") or []:
        when = datetime.fromisoformat(e["when"]) if e.get("when") else tg["said"]
        found.append((2.6, _aware(when), {**e, "kind": "meeting"}))
    found.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best = sorted(found[:limit], key=lambda x: x[1], reverse=True)
    return [{"id": f"{tg['id']}.{i + 1}", **ev} for i, (_, _, ev) in enumerate(best)]


def evidence_hash(evidence: list[dict], extra: list = ()) -> str:
    keys = sorted(str(e.get("item_id") or e.get("event_id") or e.get("quote")) for e in evidence)
    return hashlib.sha1("|".join(keys + [f"dup:{x}" for x in sorted(map(str, extra))]).encode()).hexdigest()[:16]
