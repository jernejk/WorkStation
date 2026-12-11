"""Remove conversations that the exclusion rules say should never have been collected.

Runs when someone is marked personal and once at start-up, so rule changes (and chats collected before Teams
honoured the rules) are cleaned out of the local database.
"""

import logging
from collections import defaultdict

from sqlalchemy.orm import Session

from .models import FileShare, Item, Thread
from .rules import Exclusions
from .state import get_state

log = logging.getLogger(__name__)


def other_participants(s: Session, thread_key: str, me_email: str) -> list[str]:
    me = (me_email or "").lower()
    seen: set[str] = set()
    for participants, sender in s.query(Item.participants, Item.sender_email).filter(Item.thread_key == thread_key):
        for p in participants or []:
            if isinstance(p, dict) and p.get("email"):
                seen.add(p["email"].lower())
        if sender:
            seen.add(sender.lower())
    seen.discard(me)
    return sorted(e for e in seen if "@" in e)


def delete_threads(s: Session, keys: set[str]) -> int:
    from .schedule import ScheduledItem

    if not keys:
        return 0
    keys_l = list(keys)
    for i in range(0, len(keys_l), 500):
        chunk = keys_l[i : i + 500]
        s.query(Item).filter(Item.thread_key.in_(chunk)).delete(synchronize_session=False)
        s.query(FileShare).filter(FileShare.thread_key.in_(chunk)).delete(synchronize_session=False)
        # Reminders keep the conversation's title and my note: they go with it (a block stays on the calendar).
        s.query(ScheduledItem).filter(ScheduledItem.thread_key.in_(chunk)).delete(synchronize_session=False)
        s.query(Thread).filter(Thread.key.in_(chunk)).delete(synchronize_session=False)
    return len(keys)


def excluded_threads(s: Session, excl: Exclusions, me_email: str | None = None) -> dict[str, str]:
    """Conversations the rules exclude, with the reason."""
    me_email = me_email or (get_state(s, "me") or {}).get("email") or ""
    if not me_email:
        return {}
    people: dict[str, set[str]] = defaultdict(set)
    for key, participants, sender in s.query(Item.thread_key, Item.participants, Item.sender_email):
        bucket = people[key]
        for p in participants or []:
            if isinstance(p, dict) and p.get("email"):
                bucket.add(p["email"].lower())
        if sender:
            bucket.add(sender.lower())
    out = {}
    for key, emails in people.items():
        reason = excl.drop_reason("", "", [{"email": e} for e in emails], "", me_email)
        if reason:
            out[key] = reason
    return out


def purge_excluded(s: Session, excl: Exclusions, me_email: str | None = None) -> int:
    """Delete every conversation whose participants the rules exclude (personal, excluded domains or addresses)."""
    n = delete_threads(s, set(excluded_threads(s, excl, me_email)))
    if n:
        log.info("removed %d excluded conversations", n)
    return n
