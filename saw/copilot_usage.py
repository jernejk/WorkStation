"""GitHub Copilot premium credits: how many are used, how many are left, and whether the pace will last to the reset.

Reads the same per-user quota the Copilot extensions show (`copilot_internal/user`), with a read-only fine-grained
token, set in setup or Settings (or SAW_GITHUB_TOKEN). Optional: not everyone has GitHub Copilot. The seat is
organisation-billed, so the official billing endpoints return nothing for it. Calls go straight to api.github.com, not
through the Microsoft 365 proxy.
"""

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from . import appconfig
from .config import settings
from .credits import pace, record_history
from .state import get_state, set_state

log = logging.getLogger(__name__)

URL = "https://api.github.com/copilot_internal/user"
KEY = "copilot.usage"
HISTORY_KEY = "copilot.usage.history"


class TokenError(Exception):
    """GitHub wouldn't give Copilot numbers for this token; the message says what to do."""


class Unreachable(TokenError):
    """GitHub couldn't be reached: nothing wrong with the token, try again later."""


def fetch(token: str, http: httpx.Client | None = None) -> dict:
    """One call to GitHub, reduced to the numbers we show. Raises TokenError when GitHub says no."""
    own = http is None
    http = http or httpx.Client(timeout=20)
    try:
        r = http.get(URL, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "WorkStation",
        })
    except httpx.HTTPError as e:
        raise Unreachable(f"Couldn't reach GitHub ({e.__class__.__name__}). Check your connection and try again.") from e
    finally:
        if own:
            http.close()
    if r.status_code in (401, 403):
        raise TokenError("GitHub rejected the token (expired, revoked, or without the Plan permission?). Make a new one "
                         "and paste it here.")
    if r.status_code == 404:
        raise TokenError("GitHub has no Copilot details for this account. Make the token with the GitHub account that "
                         "has your Copilot seat.")
    r.raise_for_status()
    body = r.json()
    q = (body.get("quota_snapshots") or {}).get("premium_interactions") or {}
    orgs = [o.get("login") for o in body.get("organization_list") or [] if o.get("login")]
    return {
        "login": body.get("login"),
        "plan": body.get("copilot_plan"),
        "orgs": orgs,
        "unlimited": bool(q.get("unlimited")),
        "entitlement": q.get("entitlement"),
        "remaining": q.get("remaining", q.get("quota_remaining")),
        "used": q.get("credits_used"),
        "percent_remaining": q.get("percent_remaining"),
        "overage_permitted": bool(q.get("overage_permitted")),
        "overage_count": q.get("overage_count") or 0,
        "as_of": q.get("timestamp_utc"),
        "reset_date": body.get("quota_reset_date") or (body.get("quota_reset_date_utc") or "")[:10] or None,
    }


def refresh(s: Session, now: datetime | None = None, http: httpx.Client | None = None) -> dict:
    """Fetch and store a snapshot. A failure keeps the last good numbers and records the error."""
    if not settings.github_token:
        return {}
    now = now or datetime.now(timezone.utc)
    prev = get_state(s, KEY) or {}
    try:
        snap = fetch(settings.github_token, http)
    except Exception as e:
        log.warning("Copilot usage refresh failed: %s", e)
        rejected = isinstance(e, TokenError) and not isinstance(e, Unreachable)
        set_state(s, KEY, {**prev, "error": str(e)[:300], "token_rejected": rejected, "checked_at": now.isoformat()})
        return {"copilot_usage": "error"}
    _store(s, snap, now)
    return {"copilot_usage": "ok"}


def _store(s: Session, snap: dict, now: datetime) -> None:
    snap.update(fetched_at=now.isoformat(), checked_at=now.isoformat(), error=None, token_rejected=False)
    set_state(s, KEY, snap)
    if snap.get("used") is not None:
        record_history(s, HISTORY_KEY, now, snap["used"])


def connect(s: Session, token: str, now: datetime | None = None, http: httpx.Client | None = None) -> dict:
    """Setup and Settings: try a token on GitHub first, and only save it (encrypted) if it works. Raises TokenError.

    Numbers from a different GitHub account than before start a fresh history.
    """
    token = token.strip()
    if not token:
        raise TokenError("Paste the token GitHub gave you.")
    now = now or datetime.now(timezone.utc)
    snap = fetch(token, http)
    if (get_state(s, KEY) or {}).get("login") not in (None, snap.get("login")):
        set_state(s, HISTORY_KEY, {})
    appconfig.save(s, github_token=token)
    _store(s, snap, now)
    return summary(s, now)


def summary(s: Session, now: datetime | None = None) -> dict:
    """What the portal shows: the stored snapshot plus the pace through the current allowance period."""
    if not settings.github_token:
        return {"configured": False}
    snap = get_state(s, KEY) or {}
    out = {"configured": True, **snap}
    if snap.get("unlimited"):
        return out
    out.update(pace(snap.get("used"), snap.get("entitlement"), snap.get("reset_date"), get_state(s, HISTORY_KEY) or {}, now))
    return out
