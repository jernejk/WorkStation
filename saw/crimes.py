"""Name crimes: product names written incorrectly in content we have already collected.

The dictionary comes from https://www.letmecorrectthatforyou.com (fetched at most once a
day, cached in SyncState) with a bundled copy in saw/data/lmctfy.json as the fallback.
Only the owner's "direct blast radius" is scanned: item bodies and titles, non-personal
event subjects and file names. Nothing new is fetched from Microsoft 365.
"""

import hashlib
import html
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from .config import settings
from .db import Base
from .models import Event, File, Item
from .rules import Exclusions, load_exclusions
from .state import get_state, set_state

log = logging.getLogger(__name__)

SITE_URL = "https://www.letmecorrectthatforyou.com"
BUNDLED = Path(__file__).parent / "data" / "lmctfy.json"
DICT_KEY = "crimes.dictionary"
SCAN_KEY = "crimes.scanned_until"
REFRESH = timedelta(hours=24)
SCAN_OVERLAP = timedelta(minutes=5)
FETCH_TIMEOUT = 15
# Bump when matching rules change so the next scan is a full rescan.
# 2: skip my own content and automated/system senders.
RULES_VERSION = 2
SNIPPET_CONTEXT = 60
# A variant wrapped in quotes is being mentioned ("the repeated 'PowerBI' hurt"), not used.
QUOTES = set("\"'\u201c\u201d\u2018\u2019\u00ab\u00bb")

# Variants the site doesn't list but that turn up in the wild. Keyed by the correct term.
EXTRA_VARIANTS: dict[str, list[str]] = {
    "Copilot": ["Co Pilot", "Co-Pilot", "CoPilot"],
    "Cowork": ["Co Work", "Co-Work", "CoWork", "Co-work"],
    "Agent 365": ["Agent365", "Agent-365"],
    "SharePoint": ["Share-Point"],
    "OneDrive": ["One-Drive"],
    "Teams": [],
    # "Workstation", "workstation" and "Work station" are ordinary words, so only these count.
    "WorkStation": ["Work Station", "Work-Station"],
}
# Anchors used for correct terms that aren't on the site.
EXTRA_ANCHORS = {"Copilot": "copilot", "Cowork": "cowork", "Agent 365": "agent365", "SharePoint": "sharepoint",
                 "OneDrive": "onedrive", "Teams": "teams", "WorkStation": "workstation"}

# Too ambiguous to count: legitimate words, legacy names, or commentary rather than a variant.
DISABLED_VARIANTS = {"Team site", "Autopilot", "Azure AD"}

ARTICLE_RE = re.compile(
    r'<article\b(?=[^>]*\bclass="(?:[^"]*\s)?correction(?:\s[^"]*)?")[^>]*\bid="([^"]+)"[^>]*\bdata-title="([^"]*)"[^>]*>(.*?)</article>',
    re.S | re.I,
)
ARTICLE_ALT_RE = re.compile(  # data-title before id
    r'<article\b(?=[^>]*\bclass="(?:[^"]*\s)?correction(?:\s[^"]*)?")[^>]*\bdata-title="([^"]*)"[^>]*\bid="([^"]+)"[^>]*>(.*?)</article>',
    re.S | re.I,
)
LI_RE = re.compile(r"<li\b[^>]*>(.*?)</li>", re.S | re.I)
WHY_RE = re.compile(r'aria-labelledby="[^"]*-why"[^>]*>.*?<p\b[^>]*>(.*?)</p>', re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")

# Things that are never prose: blanked out (same length) before matching so offsets stay valid.
NOISE_RES = [
    re.compile(r"`[^`\n]*`"),
    re.compile(r"https?://\S+|www\.\S+", re.I),
    re.compile(r"\S+@\S+"),
    re.compile(r"\b[\w.-]+\.(?:com|net|org|io|au|aspx|pptx|docx|xlsx|png|pdf)\b", re.I),
    re.compile(r"[A-Za-z]:\\\S+"),
    re.compile(r"\S*/\S+/\S+"),
    re.compile(r"(?<!\w)[@#][\w.-]+"),
]


class NameCrime(Base):
    __tablename__ = "name_crime"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_kind: Mapped[str] = mapped_column(String(8), index=True)  # item | event | file
    source_id: Mapped[str] = mapped_column(String(512), index=True)
    source: Mapped[str] = mapped_column(String(8), index=True)  # mail | chat | recap | event | file
    field: Mapped[str] = mapped_column(String(8))  # body | title | subject | name
    position: Mapped[int] = mapped_column(Integer, default=0)
    thread_key: Mapped[str | None] = mapped_column(String(512), index=True)
    project_id: Mapped[int | None] = mapped_column(Integer, index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    author_name: Mapped[str | None] = mapped_column(String(320))
    author_email: Mapped[str | None] = mapped_column(String(320), index=True)
    author_domain: Mapped[str | None] = mapped_column(String(255))
    author_class: Mapped[str] = mapped_column(String(16), index=True)
    product: Mapped[str] = mapped_column(String(120), index=True)
    anchor: Mapped[str] = mapped_column(String(120))
    variant: Mapped[str] = mapped_column(String(120))
    snippet: Mapped[str] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------- dictionary


def parse_site(page: str) -> list[dict]:
    """Pull {anchor, correct, wrong[], why} entries out of the site's HTML."""
    found = [(m.group(1), m.group(2), m.group(3)) for m in ARTICLE_RE.finditer(page)]
    if not found:
        found = [(m.group(2), m.group(1), m.group(3)) for m in ARTICLE_ALT_RE.finditer(page)]
    out = []
    for anchor, title, inner in found:
        wrong = [html.unescape(TAG_RE.sub("", li)).strip() for li in LI_RE.findall(inner)]
        why = WHY_RE.search(inner)
        out.append({
            "anchor": html.unescape(anchor).strip(),
            "correct": html.unescape(title).strip(),
            "wrong": [w for w in wrong if w],
            "why": html.unescape(TAG_RE.sub("", why.group(1))).strip() if why else "",
        })
    return out


def bundled_entries() -> list[dict]:
    return json.loads(BUNDLED.read_text(encoding="utf-8"))


def _fetch_site() -> list[dict]:
    r = httpx.get(SITE_URL, timeout=FETCH_TIMEOUT, follow_redirects=True,
                  headers={"User-Agent": "WorkStation/name-crimes"})
    r.raise_for_status()
    entries = parse_site(r.text)
    if not entries:
        raise ValueError("no corrections found on the page")
    return entries


def load_dictionary(s: Session, allow_fetch: bool = True, force: bool = False) -> tuple[list[dict], dict]:
    """Entries plus {source: live|cached|bundled, fetched_at}. Fetches at most once per 24 h."""
    st = get_state(s, DICT_KEY) or {}
    now = datetime.now(timezone.utc)
    fetched_at = _dt(st.get("fetched_at"))
    attempted_at = _dt(st.get("attempted_at"))
    due = force or not attempted_at or now - attempted_at >= REFRESH
    if allow_fetch and due:
        try:
            entries = _fetch_site()
            set_state(s, DICT_KEY, {"fetched_at": now.isoformat(), "attempted_at": now.isoformat(), "entries": entries})
            return entries, {"source": "live", "fetched_at": now.isoformat()}
        except Exception as e:
            log.warning("name crimes: dictionary fetch failed (%s)", e)
            set_state(s, DICT_KEY, {**st, "attempted_at": now.isoformat()})
    return _stored(st)


def dictionary_info(s: Session) -> tuple[list[dict], dict]:
    """The dictionary currently in use, without touching the network."""
    return _stored(get_state(s, DICT_KEY) or {})


def _stored(st: dict) -> tuple[list[dict], dict]:
    fetched_at = _dt(st.get("fetched_at"))
    if st.get("entries") and fetched_at:
        fresh = datetime.now(timezone.utc) - fetched_at < REFRESH
        return st["entries"], {"source": "live" if fresh else "cached", "fetched_at": fetched_at.isoformat()}
    return bundled_entries(), {"source": "bundled", "fetched_at": None}


def _aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _dt(v) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- matching


@dataclass(frozen=True)
class Rule:
    variant: str
    product: str
    anchor: str


@dataclass
class Match:
    variant: str
    product: str
    anchor: str
    start: int
    end: int


def variant_enabled(variant: str, correct: str) -> bool:
    if not variant or variant == correct:
        return False
    if "(" in variant or ")" in variant:  # commentary, e.g. "Fabric (yeah, I'll fight you on this one)"
        return False
    if variant in DISABLED_VARIANTS:
        return False
    # All-lowercase forms ("copilot", "entraid") are mostly URLs, code and identifiers.
    if variant == variant.lower():
        return False
    return True


def build_rules(entries: list[dict]) -> list[Rule]:
    rules: dict[str, Rule] = {}
    products = {}
    for e in entries:
        correct = (e.get("correct") or "").strip()
        if not correct:
            continue
        products[correct] = e.get("anchor") or EXTRA_ANCHORS.get(correct) or correct.lower().replace(" ", "")
        for w in e.get("wrong") or []:
            w = re.sub(r"\s+", " ", w.strip())
            if variant_enabled(w, correct):
                rules.setdefault(w, Rule(w, correct, products[correct]))
    for correct, extras in EXTRA_VARIANTS.items():
        anchor = products.get(correct) or EXTRA_ANCHORS.get(correct) or correct.lower().replace(" ", "")
        for w in extras:
            if variant_enabled(w, correct):
                rules.setdefault(w, Rule(w, correct, anchor))
    return sorted(rules.values(), key=lambda r: (-len(r.variant), r.variant))


def compile_rules(rules: list[Rule]) -> re.Pattern | None:
    if not rules:
        return None
    alts = [re.escape(r.variant).replace(r"\ ", r"[ \t]+") for r in rules]
    return re.compile(r"(?<![\w@./-])(" + "|".join(alts) + r")(?![\w-])")


def rules_hash(rules: list[Rule]) -> str:
    raw = json.dumps([RULES_VERSION] + [[r.variant, r.product, r.anchor] for r in rules])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


class Matcher:
    def __init__(self, entries: list[dict]):
        self.rules = build_rules(entries)
        self.by_variant = {r.variant: r for r in self.rules}
        self.pattern = compile_rules(self.rules)
        self.hash = rules_hash(self.rules)

    def find(self, text: str | None) -> list[Match]:
        if not text or not self.pattern:
            return []
        clean = blank_noise(text)
        out = []
        for m in self.pattern.finditer(clean):
            written = text[m.start():m.end()]
            before = text[m.start() - 1] if m.start() else ""
            after = text[m.end()] if m.end() < len(text) else ""
            if before in QUOTES and after in QUOTES:
                continue
            rule = self.by_variant.get(re.sub(r"[ \t]+", " ", written))
            if rule:
                out.append(Match(written, rule.product, rule.anchor, m.start(), m.end()))
        return out


def blank_noise(text: str) -> str:
    for rx in NOISE_RES:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    return text


def snippet(text: str, start: int, end: int, ctx: int = SNIPPET_CONTEXT) -> str:
    a, b = max(0, start - ctx), min(len(text), end + ctx)
    out = re.sub(r"\s+", " ", text[a:b]).strip()
    return ("…" if a > 0 else "") + out + ("…" if b < len(text) else "")


# ---------------------------------------------------------------- authors


def internal_domains(me_email: str | None = None) -> set[str]:
    """My organisation's domains (saw/org.py) and my own."""
    doms = {d.strip().lower().lstrip("@") for d in settings.internal_domains if d and d.strip()}
    if me_email and "@" in me_email:
        doms.add(me_email.rsplit("@", 1)[1].lower())
    return doms


def classify_author(email: str | None, from_me: bool = False, me_email: str | None = None,
                    internal: set[str] | None = None) -> tuple[str, str | None]:
    """(author_class, domain): me | microsoft | internal | partner | customer | unknown."""
    email = (email or "").strip().lower()
    domain = email.rsplit("@", 1)[1] if "@" in email else None
    if from_me or (email and me_email and email == me_email.lower()):
        return "me", domain
    if not domain:
        return "unknown", None
    if domain == "microsoft.com" or domain.endswith(".microsoft.com"):
        return "microsoft", domain
    internal = internal if internal is not None else internal_domains(me_email)
    if any(domain == d or domain.endswith("." + d) for d in internal):
        return "internal", domain
    if any(domain == d or domain.endswith("." + d) for p in settings.partners for d in p.get("domains") or []):
        return "partner", domain
    return "customer", domain


# ---------------------------------------------------------------- scanning


def _me(s: Session) -> tuple[str | None, str | None]:
    me = get_state(s, "me") or {}
    return (me.get("email") or "").lower() or None, me.get("name") or None


# System mailboxes (myScheduling.sysadmin@..., no-reply@...) send templated text nobody chose to write.
SYSTEM_SENDER_RE = re.compile(
    r"(?:^|[._+-])(?:no-?reply|do-?not-?reply|sysadmin|system|notifications?|alerts?|mailer(?:-daemon)?"
    r"|postmaster|bounces?|automated)(?:[._+-][^@]*)?@",
    re.I,
)


def is_system_sender(email: str | None) -> bool:
    return bool(email) and bool(SYSTEM_SENDER_RE.search(email))


def _skip_author(author: dict, email: str | None, title: str | None, excl: Exclusions) -> bool:
    """My own words (including what I forward or paste) and machine-sent mail aren't crimes."""
    return author["author_class"] == "me" or is_system_sender(email) or excl.is_automated(email or "", title or "")


def _scan_hash(matcher: "Matcher", excl: Exclusions, me_email: str | None) -> str:
    """Rescan everything when the dictionary, the automated-sender rules or my identity change."""
    raw = json.dumps([matcher.hash, me_email, [p.pattern for p in excl.automated_sender],
                      [p.pattern for p in excl.automated_subject]])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _crimes_for(matcher: Matcher, text: str | None, field: str, base: dict) -> list[NameCrime]:
    return [
        NameCrime(**base, field=field, position=m.start, product=m.product, anchor=m.anchor, variant=m.variant,
                  snippet=snippet(text, m.start, m.end))
        for m in matcher.find(text)
    ]


def _author(email, name, from_me, me_email, me_name, internal) -> dict:
    cls, domain = classify_author(email, from_me, me_email, internal)
    if cls == "me":
        email = email or me_email
        name = name or me_name
        domain = domain or (me_email.rsplit("@", 1)[1] if me_email and "@" in me_email else None)
    return {"author_name": name, "author_email": (email or "").lower() or None, "author_domain": domain,
            "author_class": cls}


def _file_text(name: str) -> str:
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name or "")
    return stem.replace("_", " ")


def scan_crimes(s: Session, full: bool = False, allow_fetch: bool = True, excl: Exclusions | None = None) -> dict:
    """Scan new/changed content for name crimes. Full rescan when the dictionary or rules change."""
    entries, meta = load_dictionary(s, allow_fetch=allow_fetch)
    matcher = Matcher(entries)
    excl = excl or load_exclusions()
    st = get_state(s, SCAN_KEY) or {}
    me_email, me_name = _me(s)
    scan_hash = _scan_hash(matcher, excl, me_email)
    if st.get("hash") != scan_hash:
        full = True
    internal = internal_domains(me_email)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    w_item = epoch if full else (_dt(st.get("item")) or epoch)
    w_event = epoch if full else (_dt(st.get("event")) or epoch)
    w_file = epoch if full else (_dt(st.get("file")) or epoch)

    if full:
        s.query(NameCrime).delete(synchronize_session=False)
        s.flush()
    found = 0
    before = s.query(NameCrime).count()
    scanned = {"item": 0, "event": 0, "file": 0}
    max_item, max_event, max_file = w_item, w_event, w_file

    # Items: bodies of non-automated items; titles once per thread (replies repeat them).
    titled = set()
    if not full:
        titled = {k for (k,) in s.query(NameCrime.thread_key).filter(NameCrime.field == "title").distinct()}
    q = s.query(Item)
    if not full:
        # Overlap the watermark: created_at is the writing transaction's start (Postgres) or whole seconds
        # (SQLite), so items can land at or just before it. Rescanned items have their old rows replaced.
        q = q.filter(Item.created_at >= w_item - SCAN_OVERLAP)
    for it in q.order_by(Item.ts).all():
        scanned["item"] += 1
        max_item = max(max_item, _aware(it.created_at) or max_item)
        if not full:
            old = s.query(NameCrime).filter(NameCrime.source_kind == "item", NameCrime.source_id == it.id)
            if any(f == "title" for (f,) in old.with_entities(NameCrime.field)):
                titled.discard(it.thread_key)
            old.delete(synchronize_session=False)
        author = _author(it.sender_email, it.sender_name, it.from_me, me_email, me_name, internal)
        if it.automated or _skip_author(author, it.sender_email, it.title, excl):
            continue
        base = {"source_kind": "item", "source_id": it.id, "source": it.source, "thread_key": it.thread_key,
                "project_id": it.project_id, "ts": it.ts, "web_url": it.web_url, **author}
        rows = []
        if it.body:
            rows += _crimes_for(matcher, it.body, "body", base)
        # Recap titles are the meeting subject, which the event scan already covers.
        if it.source != "recap" and it.title and it.thread_key not in titled:
            trows = _crimes_for(matcher, it.title, "title", base)
            if trows:
                titled.add(it.thread_key)
                rows += trows
        s.add_all(rows)
        found += len(rows)

    q = s.query(Event)
    if not full:
        q = q.filter(Event.seen_at >= w_event - SCAN_OVERLAP)
    for ev in q.all():
        scanned["event"] += 1
        max_event = max(max_event, _aware(ev.seen_at) or max_event)
        if not full:
            s.query(NameCrime).filter(NameCrime.source_kind == "event", NameCrime.source_id == ev.id).delete(
                synchronize_session=False)
        if ev.personal or not ev.subject:
            continue
        author = _author(ev.organizer_email, ev.organizer_name, False, me_email, me_name, internal)
        if _skip_author(author, ev.organizer_email, None, excl):
            continue
        base = {"source_kind": "event", "source_id": ev.id, "source": "event",
                "thread_key": f"event:{ev.ical_uid or ev.id}", "project_id": ev.project_id, "ts": ev.start,
                "web_url": ev.web_link, **author}
        rows = _crimes_for(matcher, ev.subject, "subject", base)
        s.add_all(rows)
        found += len(rows)

    q = s.query(File)
    if not full:
        q = q.filter(File.seen_at >= w_file - SCAN_OVERLAP)
    for f in q.all():
        scanned["file"] += 1
        max_file = max(max_file, _aware(f.seen_at) or max_file)
        if not full:
            s.query(NameCrime).filter(NameCrime.source_kind == "file", NameCrime.source_id == f.id).delete(
                synchronize_session=False)
        if not f.name:
            continue
        author = _author(f.modified_by_email, f.modified_by, False, me_email, me_name, internal)
        if _skip_author(author, f.modified_by_email, None, excl):
            continue
        name_text = _file_text(f.name)
        base = {"source_kind": "file", "source_id": f.id, "source": "file", "thread_key": None,
                "project_id": f.project_id, "ts": f.modified_at or f.seen_at or datetime.now(timezone.utc),
                "web_url": f.web_url, **author}
        rows = _crimes_for(matcher, name_text, "name", base)
        for r in rows:
            r.snippet = f.name
        s.add_all(rows)
        found += len(rows)

    set_state(s, SCAN_KEY, {"hash": scan_hash, "item": max_item.isoformat(), "event": max_event.isoformat(),
                            "file": max_file.isoformat()})
    s.flush()
    total = s.query(NameCrime).count()
    # Net new: boundary items get rescanned, so rows re-found aren't "found" again.
    return {"crimes_found": max(0, total - before) if not full else found, "full": full, "scanned": scanned,
            "dictionary": meta["source"], "terms": len({r.product for r in matcher.rules}), "total": total}
