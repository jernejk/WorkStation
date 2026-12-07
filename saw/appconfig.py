"""Settings changed in the app (Settings, or the first-run setup) over .env: the proxy URL, the GitHub token, the
Edge profiles, my working hours, the English the AI writes in, whether updates install by themselves, how keen the
done-check is, whether email drafts are saved in Outlook, whether Teams replies can be posted and whether the daily
usage summary is sent, and the automatic collection interval. Like
``llmconfig``: .env gives the defaults, saved values win, ``load`` puts the effective values on
``settings``. The proxy URL and token are secrets (``saw.secret``) and never go back to the browser.
"""

import logging
import re
import time
from pathlib import Path

from sqlalchemy.orm import Session

from . import secret
from .config import ENGLISH, device_english, settings
from .state import get_state, set_state

log = logging.getLogger(__name__)

KEY = "app.config"
SECRETS = ("proxy_url", "github_token")
HOURS = ("work_start_hour", "work_end_hour", "work_days")
FIELDS = (*SECRETS, "browser_profiles", *HOURS, "english", "auto_update", "done_check", "email_drafts", "teams_post", "telemetry", "collect_interval_minutes")
ENV = {f: getattr(settings, f) for f in FIELDS}
ENGLISHES = sorted({*ENGLISH.values(), "British English"})
DONE_CHECKS = ("cautious", "balanced", "keen")  # saw/followup_check.py LEVELS
COLLECT_INTERVALS = (15, 30, 60, 120, 240)


def _installer_off() -> bool:
    """The installer was run with /TELEMETRY=off: it left "off" in the data folder (the working directory)."""
    try:
        return Path(settings.telemetry_file).read_text(encoding="utf-8").strip().lower() == "off"
    except OSError:
        return False


def effective(s: Session) -> tuple[dict, dict]:
    saved = get_state(s, KEY) or {}
    values, sources = {}, {}
    for f in FIELDS:
        values[f], sources[f] = ENV[f], "env"
        if f == "telemetry" and f not in saved and ENV[f] and _installer_off():
            values[f], sources[f] = False, "installer"
        if f not in saved:
            continue
        if f in SECRETS:
            try:
                values[f], sources[f] = secret.unprotect(saved[f]) if saved[f] else "", "saved"
            except ValueError as e:
                log.warning("the saved %s can't be used (%s); using .env's", f, e)
        else:
            values[f], sources[f] = saved[f], "saved"
    return values, sources


def load(s: Session) -> None:
    values, _ = effective(s)
    for f in FIELDS:
        setattr(settings, f, values[f])


_last_check = 0.0


def refresh(s: Session, every: float = 60) -> None:
    global _last_check
    if time.monotonic() - _last_check < every:
        return
    _last_check = time.monotonic()
    load(s)


def _hint(v: str) -> str | None:
    return f"…{v[-4:]}" if len(v) >= 12 else None


def view(s: Session) -> dict:
    values, sources = effective(s)
    proxy = values["proxy_url"]
    host = re.match(r"https?://([^/?#]+)", proxy or "")
    return {
        "proxy_set": bool(proxy),
        "proxy_host": host.group(1) if host else None,
        "github_token_set": bool(values["github_token"]),
        "github_token_hint": _hint(values["github_token"]),
        "browser_profiles": list(values["browser_profiles"] or []),
        "work_hours": {"start": values["work_start_hour"], "end": values["work_end_hour"], "days": list(values["work_days"])},
        "english": values["english"],
        "english_device": device_english(),
        "english_options": ENGLISHES,
        "auto_update": bool(values["auto_update"]),
        "done_check": values["done_check"] if values["done_check"] in DONE_CHECKS else "balanced",
        "email_drafts": bool(values["email_drafts"]),
        "teams_post": bool(values["teams_post"]),
        "telemetry": bool(values["telemetry"]),
        "collect_interval_minutes": values["collect_interval_minutes"],
        "collect_interval_options": list(COLLECT_INTERVALS),
        "sources": sources,
        "encrypted": secret.encrypted(),
    }


def _check_hours(start, end, days) -> None:
    if not all(_half_hour(x) for x in (start, end)) or not 0 <= start < end <= 24:
        raise ValueError("Working hours need a start before the end, between midnight and midnight, on the hour or half hour.")
    if not days or any(not isinstance(d, int) or not 0 <= d <= 6 for d in days):
        raise ValueError("Choose at least one working day.")


def _half_hour(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and float(x * 2).is_integer()


def _hour(x: float) -> float | int:
    """8.0 is stored as 8, as before half hours; 8.5 stays 8.5."""
    return int(x) if float(x).is_integer() else float(x)


def save(s: Session, **changes) -> dict:
    """Only the fields given; a secret given as "" clears it (back to none, not to .env's)."""
    saved = dict(get_state(s, KEY) or {})
    if any(changes.get(f) is not None for f in HOURS):
        current, _ = effective(s)
        start, end, days = (changes[f] if changes.get(f) is not None else current[f] for f in HOURS)
        days = sorted(set(days))
        _check_hours(start, end, days)
        saved.update(work_start_hour=_hour(start), work_end_hour=_hour(end), work_days=days)
    if changes.get("english") is not None:
        english = changes["english"].strip()
        if english and english not in ENGLISHES:
            raise ValueError(f"WorkStation can write in {', '.join(ENGLISHES)}.")
        saved["english"] = english or device_english()
    for f, v in changes.items():
        if f in HOURS or f == "english":
            continue
        if f not in FIELDS or v is None:
            continue
        if f == "collect_interval_minutes":
            if type(v) is not int or v not in COLLECT_INTERVALS:
                raise ValueError("Choose 15 minutes, 30 minutes, 1 hour, 2 hours or 4 hours.")
            saved[f] = v
            continue
        if f == "proxy_url":
            v = v.strip()
            if v and not re.match(r"^https://[^\s/]+\.logic\.azure\.com(:\d+)?/", v):
                raise ValueError("That isn't a Logic App trigger URL (https://….logic.azure.com/…)")
        if f == "github_token":
            v = v.strip()
        if f == "browser_profiles":
            v = [p for p in dict.fromkeys(str(x).strip() for x in v) if p and "/" not in p and "\\" not in p and ".." not in p][:10]
            saved[f] = v
            continue
        if f in ("auto_update", "email_drafts", "teams_post", "telemetry"):
            saved[f] = bool(v)
            continue
        if f == "done_check":
            if v not in DONE_CHECKS:
                raise ValueError(f"How keen can be {', '.join(DONE_CHECKS)}.")
            saved[f] = v
            continue
        saved[f] = secret.protect(v) if v else ""
    set_state(s, KEY, saved)
    s.flush()
    load(s)
    return view(s)


def reset(s: Session, field: str) -> dict:
    """Back to .env's value for one field."""
    saved = dict(get_state(s, KEY) or {})
    saved.pop(field, None)
    set_state(s, KEY, saved)
    s.flush()
    load(s)
    return view(s)
