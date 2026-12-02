"""What's new: after an update, the highlights of every version since the one this person had, and the oath.

The version they had comes from WorkStation's own record of the last version it showed this for (sync_state "whats_new"),
or, the first time, from a note the installer leaves (upgraded-from.txt in the data folder: the version that was in
Settings > Apps before it upgraded). A fresh install has neither, and isn't shown anything: setup comes first.
Highlights are in saw/data/whats_new.md; the "entirely true historical facts" in saw/data/station_facts.txt, shown
once each per person, in their own order, before any repeats. The facts and the tips (station_tips.txt) also keep
people company while WorkStation works on something (the frontend's Waiting). A version can have a short feature video
(#204, recorded by scripts/demo/record.py), played at the top of the dialog and again from About.
"""

import random
import re
from datetime import date, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from . import APP_VERSION
from .config import settings
from .models import Item, Run
from .state import get_state, set_state
from .updates import is_newer, version_key

KEY = "whats_new"
DATA = Path(__file__).resolve().parent / "data"
CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
OPEN_SECTIONS = 3  # the newest versions shown open; older ones fold under "and N earlier stops" (the frontend)

# What the conductor says about the ticket, by how many stops (versions) have gone by since it was issued, this one
# included. The last row whose number is reached is used. Only stops count: a new series (0.7.1 to 0.8.0) is still
# one stop, and an old version is only old if newer ones went by (#182). Filled in: {current}, {since}, {stops},
# {ago} ("3 weeks ago") and {month} ("October").
TICKET_LINES = [
    # (stops, heading, remark)
    (1, "All aboard {current}", ""),
    (2, "Welcome back aboard {current}", "You've missed a stop or two. Here's what went past the window."),
    (4, "All aboard {current}. Ticket, please", "The conductor squints. This ticket's from {since}, {ago}. Where have you been?"),
    (8, "All aboard {current}. Is this ticket real?",
     "A {since} ticket? These haven't been issued since {month}. Is this a museum piece? Hop on anyway."),
]


def _note() -> Path:
    return Path(settings.upgrade_note_file)


def _read_note() -> str | None:
    try:
        v = _note().read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    return v if version_key(v) else None


VIDEO = re.compile(r"^\s*Video:\s*([0-9A-Za-z][0-9A-Za-z._-]*\.webm)\s*$", re.I)


def highlights() -> list[dict]:
    """[{version, items: [markdown], video}] from numbered releases only; never promote drafts to this version. A
    version's feature video (#204) is a "Video: <file>.webm" line under its heading, the file in frontend/public/whats-new."""
    text = (DATA / "whats_new.md").read_text(encoding="utf-8")
    out: list[dict] = []
    for part in re.split(r"\n(?=## )", text)[1:]:
        head, *body = part.split("\n")
        items = [m.group(1).strip() for line in body if (m := re.match(r"\s*-\s+(.*)", line))]
        video = next((m.group(1) for line in body if (m := VIDEO.match(line))), None)
        out.append({"version": head[3:].strip(), "items": items, "video": f"/whats-new/{video}" if video else None})
    return [s for s in out if version_key(s["version"])]


def latest_video() -> dict | None:
    """The newest feature video up to this version, for About → Version and updates: {version, url}."""
    have = [h for h in highlights() if h["video"] and not is_newer(h["version"], APP_VERSION)]
    if not have:
        return None
    newest = max(have, key=lambda h: version_key(h["version"]))
    return {"version": newest["version"], "url": newest["video"]}


def published() -> list[tuple[str, date | None]]:
    """Every numbered version in CHANGELOG.md with its date, whether or not it has highlights."""
    try:
        text = CHANGELOG.read_text(encoding="utf-8")
    except OSError:
        return [(h["version"], None) for h in highlights()]
    out: dict[str, date | None] = {}
    for m in re.finditer(r"^##\s+(.+?)(?:\s+[–-]\s+(.+?))?\s*$", text, re.M):
        v = m.group(1)
        if version_key(v) and out.get(v) is None:
            out[v] = _day(m.group(2))
    return list(out.items())


def _day(text: str | None) -> date | None:
    for fmt in ("%d %B %Y", "%B %Y"):
        try:
            return datetime.strptime((text or "").strip(), fmt).date()
        except ValueError:
            pass
    return None


def _ago(days: int | None) -> str:
    if days is None:
        return "a while back"
    if days < 2:
        return "only yesterday" if days == 1 else "only today"
    if days < 14:
        return f"{days} days ago"
    if days < 60:
        return f"{days // 7} weeks ago"
    return f"{days // 30} months ago"


def away(since: str | None, today: date | None = None) -> dict:
    """How long their ticket has been out of date: the versions since theirs (this one included, newest first), how
    many days ago theirs came out, and what the conductor makes of it."""
    pub = published()
    versions = [v for v, _ in pub if since and is_newer(v, since) and not is_newer(v, APP_VERSION)]
    if APP_VERSION not in versions:
        versions.append(APP_VERSION)
    versions.sort(key=version_key, reverse=True)
    issued = dict(pub).get(since) if since else None
    today = today or date.today()
    days = (today - issued).days if issued else None
    stops = len(versions)
    _, heading, remark = [row for row in TICKET_LINES if stops >= row[0]][-1]
    month = f"{issued:%B}{'' if issued.year == today.year else f' {issued.year}'}" if issued else "who knows when"
    fill = {"current": APP_VERSION, "since": since, "stops": stops, "ago": _ago(days), "month": month}
    return {"stops": stops, "versions": versions, "days": days, "heading": heading.format(**fill),
            "remark": remark.format(**fill)}


def facts() -> list[str]:
    return _lines("station_facts.txt")


def tips() -> list[str]:
    return _lines("station_tips.txt")


def _lines(name: str) -> list[str]:
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    return [x.strip() for x in lines if x.strip() and not x.lstrip().startswith("#")]


def _fact_for_this_version(st: dict) -> str | None:
    """The same fact for this version however often the dialog loads; each new version, the next one in this person's
    own shuffled order, so nobody sees a repeat until they've seen them all (and the new ones added since)."""
    pool = facts()
    held = st.get("fact") or {}
    if held.get("version") == APP_VERSION and held.get("text") in pool:
        return held["text"]
    queue = [f for f in st.get("fact_queue") or [] if f in pool]
    shown = set(st.get("facts_shown") or [])
    fresh = [f for f in pool if f not in shown and f not in queue]
    random.shuffle(fresh)
    queue = fresh + queue  # anything added since comes first
    if not queue:  # seen them all: start again, not with the one just shown
        queue = [f for f in pool if f != held.get("text")] or pool
        random.shuffle(queue)
        shown = set()
    if not queue:
        return None
    text = queue.pop(0)
    st.update(fact={"version": APP_VERSION, "text": text}, fact_queue=queue, facts_shown=sorted(shown | {text}))
    return text


def on_start(s: Session) -> None:
    """At start-up, the first time this runs at all: a fresh install has nothing to catch up on."""
    if get_state(s, KEY) is not None or _read_note():
        return
    if s.query(Run.id).first() or s.query(Item.id).first():
        return  # used before this existed, without the installer's note: show this version's highlights
    set_state(s, KEY, {"seen": APP_VERSION, "pledges": 0, "objections": 0})


def pending(s: Session) -> dict | None:
    st = dict(get_state(s, KEY) or {})
    since = st.get("seen") or _read_note()
    if st.get("seen") == APP_VERSION or (since and not is_newer(APP_VERSION, since)):
        return None
    sections = [h for h in highlights() if is_newer(h["version"], since or "0") and not is_newer(h["version"], APP_VERSION)]
    if not since:
        sections = [h for h in sections if h["version"] == APP_VERSION]
    sections = [h for h in sections if h["items"]]
    if not sections:
        return None
    sections.sort(key=lambda h: version_key(h["version"]), reverse=True)
    fact = _fact_for_this_version(st)
    set_state(s, KEY, st)
    video = next(({"version": h["version"], "url": h["video"]} for h in sections if h["video"]), None)
    return {
        "current": APP_VERSION,
        "since": since,
        "sections": sections,
        "open_sections": OPEN_SECTIONS,
        "away": away(since),
        "fact": fact,
        "video": video,  # the newest of the versions shown that has one; earlier ones are on About
        "pledges": int(st.get("pledges") or 0),
        "objections": int(st.get("objections") or 0),
    }


def acknowledge(s: Session, objected: bool = False) -> dict:
    """The oath is sworn (perhaps on their behalf): don't show this version's again."""
    st = dict(get_state(s, KEY) or {})
    st["seen"] = APP_VERSION
    st["pledges"] = int(st.get("pledges") or 0) + 1
    st["objections"] = int(st.get("objections") or 0) + (1 if objected else 0)
    set_state(s, KEY, st)
    try:
        _note().unlink(missing_ok=True)
    except OSError:
        pass
    return {"pledges": st["pledges"], "objections": st["objections"]}
