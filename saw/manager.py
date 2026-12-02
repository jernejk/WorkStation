"""My manager (#100): one person, from the directory's manager field unless I pick someone in Settings.

Organisations differ in whether they have one reporting line or two, and in where (if anywhere) a second one is kept,
so WorkStation keeps one: my manager. The directory's (Office 365 Users, saw/collect/people.py) is offered to About me
as a fact to confirm; picking someone in Settings overrides it and is confirmed straight away, and clearing the pick
goes back to the directory's.

The pick is kept in sync_state "me.manager" ({"name", "email", "title"}). Its fact is a role fact with
meta {"directory": "manager", "source": "settings"}; the directory's has "source": "directory".

``migrate`` (once) tidies up after the two-lead version: it removes the "Team lead (day-to-day)" facts, and renames
"People lead (line manager): X" facts to "Manager: X".
"""

import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .state import get_state, set_state

KEY = "me.manager"
MIGRATED = "manager.migrated"
KIND = "manager"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def fact_text(m: dict) -> str:
    return f"Manager: {m['name']}" + (f", {m['title']}" if m.get("title") else "")


def _clean(person: dict) -> dict:
    name = re.sub(r"\s+", " ", str(person.get("name") or "")).strip()[:120]
    email = str(person.get("email") or "").strip().lower()[:320] or None
    title = re.sub(r"\s+", " ", str(person.get("title") or "")).strip()[:120] or None
    if not name:
        raise ValueError("Choose a person, or give their name.")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError(f"“{email}” isn't an email address.")
    return {"name": name, "email": email, "title": title}


def _my_email(s: Session) -> str:
    return ((get_state(s, "me") or {}).get("email") or "").lower()


def from_directory(s: Session) -> dict | None:
    from .collect.people import profiles

    mine = profiles(s).get(_my_email(s)) or {}
    if not mine.get("manager"):
        return None
    return {"name": mine["manager"], "email": mine.get("manager_email"), "title": mine.get("manager_title")}


def picked(s: Session) -> dict | None:
    return get_state(s, KEY) or None


def current(s: Session) -> dict | None:
    return picked(s) or from_directory(s)


def view(s: Session) -> dict:
    p, d = picked(s), from_directory(s)
    return {"picked": p, "directory": d, "current": p or d, "source": "settings" if p else "directory" if d else None}


def _facts(s: Session) -> list:
    from .knowledge import Fact

    return [f for f in s.query(Fact).filter(Fact.category == "role") if (f.meta or {}).get("directory") == KIND]


def pick(s: Session, person: dict) -> dict:
    """I say who my manager is. Confirmed at once; a manager I'd confirmed before becomes a past fact."""
    from .knowledge import Fact

    m = _clean(person)
    now = _now()
    for f in _facts(s):
        if f.status == "confirmed" and f.subject != m["name"]:
            f.status, f.updated_at = "past", now
            f.meta = {**(f.meta or {}), "ended_at": now.isoformat()}
        elif f.status != "past":
            s.delete(f)
    s.add(Fact(category="role", subject=m["name"], text=fact_text(m), status="confirmed", origin="told", confidence=1.0,
               evidence=[], meta={"directory": KIND, "source": "settings"}, confirmed_at=now, updated_at=now, last_seen_at=now))
    set_state(s, KEY, m)
    s.flush()
    return view(s)


def clear(s: Session) -> dict:
    """Back to the directory's manager: my pick's fact goes, and if the directory's was confirmed before I picked
    someone, it's confirmed again (otherwise it's offered on the next run)."""
    for f in _facts(s):
        if (f.meta or {}).get("source") == "settings" and f.status != "past":
            s.delete(f)
    if d := from_directory(s):
        back = next((f for f in _facts(s) if f.status == "past" and f.subject == d["name"]
                     and (f.meta or {}).get("source") == "directory"), None)
        if back:
            back.status, back.updated_at = "confirmed", _now()
            back.meta = {k: v for k, v in (back.meta or {}).items() if k not in ("ended", "ended_at")}
    set_state(s, KEY, None)
    s.flush()
    return view(s)


def offer_from_directory(s: Session) -> None:
    """Offer the directory's manager to About me, once; a change in the directory is offered as a replacement.
    Nothing is offered while I've picked someone myself."""
    from .knowledge import Fact, find_similar

    m = from_directory(s)
    if not m or picked(s):
        return
    current = _facts(s)
    if any(f.subject == m["name"] and f.status in ("proposed", "confirmed", "rejected") for f in current):
        return
    text = fact_text(m)
    if find_similar(s, text):
        return
    old = next((f for f in current if f.status == "confirmed"), None)
    s.add(Fact(category="role", subject=m["name"], text=text, status="proposed", origin="learned", confidence=0.95,
               evidence=[], meta={"directory": KIND, "source": "directory",
                                  **({"supersedes": old.id, "reason": "changed in the directory"} if old else {})}))


def migrate(s: Session) -> None:
    """Once: drop the team-lead facts and turn "People lead" facts into "Manager" ones."""
    if get_state(s, MIGRATED):
        return
    from .knowledge import Fact

    for f in s.query(Fact).filter(Fact.category == "role").all():
        kind = (f.meta or {}).get("directory")
        if kind == "team_lead":
            s.delete(f)
        elif kind == "people_lead":
            f.meta = {**(f.meta or {}), "directory": KIND, "source": "directory"}
            f.text = re.sub(r"^People lead \(line manager\):\s*", "Manager: ", f.text or "")
    set_state(s, MIGRATED, _now().isoformat())
    s.flush()
