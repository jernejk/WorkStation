"""People: job title, department, company, office and manager from the directory (Office 365 Users).

Once a day, for the people I deal with most (last 30 days) and everyone in my next few days of meetings,
profiles older than people_refresh_days are looked up (up to people_per_run a run). Guests and other
organisations' people aren't in the directory; they're remembered as such so they aren't retried daily.
Stored in sync_state "people.profiles": {email: {...}}. My own manager is offered to About me as a fact (saw/manager.py).
"""

import logging
from collections import Counter
from datetime import timedelta

from sqlalchemy.orm import Session

from ..calendar_kind import is_background
from ..config import settings
from ..mcp import McpError
from ..models import Event, Item
from ..state import get_state, set_state
from ..text import aware, iso_z, parse_dt
from .base import Ctx

log = logging.getLogger(__name__)

KEY = "people.profiles"
FIELDS = ("displayName", "jobTitle", "department", "companyName", "officeLocation", "city", "country")
SELECT = ",".join(FIELDS + ("mail",))


def profiles(s: Session) -> dict[str, dict]:
    return dict(get_state(s, KEY) or {})


def _wanted(ctx: Ctx) -> list[str]:
    me = ctx.me.email.lower()
    counts: Counter = Counter()
    for sender, participants, from_me in (
        ctx.s.query(Item.sender_email, Item.participants, Item.from_me)
        .filter(Item.ts >= ctx.now - timedelta(days=30), Item.automated.is_(False), Item.source != "engage")
    ):
        if from_me:
            for p in participants or []:
                if isinstance(p, dict) and p.get("email"):
                    counts[p["email"].lower()] += 1
        elif sender:
            counts[sender.lower()] += 2
    soon = ctx.s.query(Event).filter(Event.start >= ctx.now, Event.start < ctx.now + timedelta(days=4),
                                     Event.cancelled.is_(False), Event.personal.is_(False))
    upcoming = [a.get("email", "").lower() for e in soon if not is_background(e)
                for a in (e.attendees or []) if isinstance(a, dict)]
    ordered = list(dict.fromkeys(upcoming + [e for e, _ in counts.most_common(150)]))
    return [e for e in ordered if e and "@" in e and e != me]


def lookup(client, email: str) -> dict:
    """One person's directory profile and manager. {"external": True} if they aren't in my directory."""
    try:
        p = client.rest("users", f"/codeless/v1.0/users/{email}", {"$select": SELECT})
    except McpError as e:
        if " 404 " in str(e) or "Request_ResourceNotFound" in str(e):
            return {"external": True}
        raise
    out = {k: p.get(k) for k in FIELDS if p.get(k)}
    try:
        m = client.rest("users", f"/codeless/v1.0/users/{email}/manager", {})
        if isinstance(m, dict) and m.get("displayName"):
            out["manager"] = m["displayName"]
            out["manager_email"] = (m.get("mail") or m.get("userPrincipalName") or "").lower() or None
            out["manager_title"] = m.get("jobTitle")
    except McpError:
        pass  # no manager (e.g. the top of the tree, or a service account)
    return out


def collect_people(ctx: Ctx) -> None:
    last = parse_dt(get_state(ctx.s, "people.last_run"))
    if last and ctx.now - aware(last) < timedelta(hours=settings.people_every_hours):
        return
    known = profiles(ctx.s)
    stale = ctx.now - timedelta(days=settings.people_refresh_days)
    budget = settings.people_per_run
    for email in [ctx.me.email.lower()] + _wanted(ctx):
        if budget <= 0:
            break
        have = known.get(email)
        if have and (fetched := aware(parse_dt(have.get("fetched")))) and fetched > stale:
            continue
        try:
            known[email] = {**lookup(ctx.client, email), "fetched": iso_z(ctx.now)}
        except McpError as e:
            log.info("profile %s: %s", email, str(e)[:120])
            continue
        budget -= 2
        ctx.bump("people_profiles")
    set_state(ctx.s, KEY, known)
    if budget > 0:
        set_state(ctx.s, "people.last_run", iso_z(ctx.now))
    from .. import manager

    manager.migrate(ctx.s)
    manager.offer_from_directory(ctx.s)
