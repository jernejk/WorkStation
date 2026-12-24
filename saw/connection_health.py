"""Whether collection is working, for the banner on every page and the tray notification (GH#27).

A collection run fails as a whole when the Logic App's connections to Microsoft 365 have lost their sign-in (the
connector answers 401, and Azure shows the connection as "Failed to refresh access token"). Nothing was saying so: a
red dot by Last run, and the error in Settings → History and runs. ``health`` looks at the runs since the last one that
worked:
  - signin   the last two or more runs failed with a sign-in error. One could be a blip.
  - failing  three or more runs failed some other way, and nothing has worked for an hour (no network, the Logic App
             gone, ...).
Nothing to say: None. Only run outcomes are read; nothing new is stored.
"""

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import graph_auth
from .config import settings
from .models import Run
from .state import get_state

SIGNIN = re.compile(r"\b401\b|failed to refresh access token|unauthori[sz]ed|invalidauthenticationtoken|\bAADSTS\d+", re.I)
SIGNIN_AFTER = 2  # failed runs in a row
FAILING_AFTER = 3
FAILING_FOR = timedelta(hours=1)
# Where the Logic App's API connections are: its resource group, when setup made it (api/setup.py TARGET), otherwise
# every API connection the person can see.
TARGET = "setup.target"
PORTAL = "https://portal.azure.com/#browse/Microsoft.Web%2Fconnections"


def portal(s: Session) -> str:
    t = get_state(s, TARGET) or {}
    if t.get("subscription") and t.get("resource_group"):
        return f"https://portal.azure.com/#resource/subscriptions/{t['subscription']}/resourceGroups/{t['resource_group']}/overview"
    return PORTAL


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _iso(dt: datetime | None) -> str | None:
    return _aware(dt).isoformat() if dt else None


def short(error: str | None) -> str:
    """The run's error, first line, without the connector's request ids."""
    text = (error or "").strip().splitlines()[0] if error else ""
    text = re.sub(r",?\s*'?clientRequestId'?:\s*'[^']*'", "", text)
    return text[:240]


def health(s: Session, now: datetime | None = None) -> dict | None:
    """What to tell the person about collection, or None when there's nothing to say."""
    if not settings.m365_connected:
        return None  # not set up yet: setup says what to do
    now = now or datetime.now(timezone.utc)
    done = s.query(Run).filter(Run.status.in_(("ok", "partial", "error")))
    connection = get_state(s, graph_auth.CONNECTION) or {}
    if connection.get("since"):
        # Failures on the other connection (or before a new sign-in) don't describe this one.
        done = done.filter(Run.finished_at >= datetime.fromisoformat(connection["since"]))
    latest = done.order_by(Run.finished_at.desc(), Run.id.desc()).first()
    if settings.direct_outlook and latest and graph_auth.EXPIRED in (latest.error or ""):
        good = done.filter(Run.status == "ok").order_by(Run.finished_at.desc()).first()
        return {"kind": "signin", "direct": True, "failed_runs": 1, "since": _iso(latest.requested_at),
                "last_success": _iso(good.finished_at) if good else None, "error": graph_auth.EXPIRED, "portal": None}
    if latest is None or latest.status != "error":
        return None
    good = done.filter(Run.status != "error").order_by(Run.finished_at.desc()).first()
    failed = done.filter(Run.status == "error")
    if good is not None:
        failed = failed.filter(Run.finished_at > good.finished_at)
    count = failed.count()
    first = failed.order_by(Run.finished_at, Run.id).first()
    last_success = _aware(good.finished_at) if good else None
    if not settings.direct_outlook and SIGNIN.search(latest.error or "") and count >= SIGNIN_AFTER:
        kind = "signin"
    elif count >= FAILING_AFTER and (last_success is None or now - last_success >= FAILING_FOR):
        kind = "failing"
    else:
        return None
    return {
        "kind": kind,
        "failed_runs": count,
        "since": _iso(first.requested_at or first.finished_at),
        "last_success": _iso(last_success),
        "error": short(latest.error),
        "portal": portal(s) if kind == "signin" else None,
    }


def notification(h: dict) -> tuple[str, str]:
    """(title, message) for the tray."""
    if h.get("direct"):
        return ("WorkStation: Outlook needs you to sign in again",
                "Nothing new has been collected since your Microsoft sign-in stopped working. "
                "Open WorkStation and choose Sign in again.")
    if h["kind"] == "signin":
        return ("WorkStation: Microsoft 365 needs signing in again",
                "Nothing new has been collected since your Microsoft 365 connections lost their sign-in. "
                "Open WorkStation to see how to fix it.")
    return ("WorkStation isn't collecting", "Collection has failed several times in a row. Open WorkStation to see why.")
