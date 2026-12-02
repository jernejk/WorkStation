"""First-visit intros and "what changed" notes (#111): which pages someone has had explained, at which version.

The first time a page is opened, its help (frontend/src/lib/help.ts) opens by itself; after an update, a page whose
help lists a change newer than the version they last had it explained at opens again with what's new. People who used
WorkStation before this existed (0.6.0 and earlier) know the pages already, so only changes after that are shown.
"""

from sqlalchemy.orm import Session

from . import APP_VERSION
from .models import Item, Run
from .state import get_state, set_state

KEY = "ui.intros"
KNOWN_BEFORE = "0.6.0"  # the last version without intros


def current(s: Session) -> dict:
    st = get_state(s, KEY)
    if st is None:
        used = bool(s.query(Run.id).first() or s.query(Item.id).first())
        st = {"since": KNOWN_BEFORE if used else None, "seen": {}}
        set_state(s, KEY, st)
    return {"since": st.get("since"), "seen": st.get("seen") or {}, "current": APP_VERSION}


def seen(s: Session, path: str) -> dict:
    out = current(s)
    st = {"since": out["since"], "seen": {**out["seen"], path[:200]: APP_VERSION}}
    set_state(s, KEY, st)
    return {**st, "current": APP_VERSION}


def reset(s: Session) -> dict:
    """Help → Show page intros again."""
    set_state(s, KEY, {"since": None, "seen": {}})
    return current(s)
