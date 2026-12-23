"""Which task each AI model call is for, whether it can wait (Flex), and the tokens it used.

Every call goes through ``analyse.complete_json`` (or Ask's ``call_model``). They read the task from ``task()``, a
context set by whoever starts the work:

    with llm_usage.task("analysis", background=True):
        complete_json(system, user)

``background`` is work nobody is waiting for: the analysis, follow-up check, learning and topic suggestions a
collection run does. It's sent on Azure's Flex tier (``service_tier: "flex"``), half the price of the default tier for
the same model; if Flex is busy, slow or not offered for the model, the call is made again on the default tier.
Anything someone clicked (Ask, drafts, meeting prep, Start my day, Check what I've done, Find topics now, Learn now)
stays on the default tier. ``SAW_LLM_FLEX=false`` (``settings.llm_flex``) turns Flex off.

``patience`` is how many seconds a call may go on trying again when the model's busy, instead of the usual limits
(``llm_call``). ``on_wait`` is told what to show while it waits, then None when it asks again.

Tokens are counted per UTC day and task, in memory, and saved to sync_state ``llm.usage`` (14 days) after each run and
when read: ``GET /api/llm/usage``, and collect-diagnostics.ps1. Counts only; no prompts or answers.
"""

from __future__ import annotations

import contextvars
import threading
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .state import get_state, set_state

KEY = "llm.usage"
KEEP_DAYS = 14
FIELDS = ("calls", "input", "cached", "output", "flex", "fell_back", "failed")


@dataclass(frozen=True)
class Task:
    name: str = "other"
    background: bool = False
    patience: float | None = None
    on_wait: Callable[[str | None], None] | None = None


_current: contextvars.ContextVar[Task] = contextvars.ContextVar("llm_task", default=Task())
_lock = threading.Lock()
_pending: dict[tuple[str, str], dict[str, int]] = {}


@contextmanager
def task(name: str, background: bool = False, patience: float | None = None,
         on_wait: Callable[[str | None], None] | None = None):
    """Label the model calls made inside: which task they're for, and whether they can wait (Flex)."""
    token = _current.set(Task(name, background, patience, on_wait))
    try:
        yield
    finally:
        _current.reset(token)


def current() -> Task:
    return _current.get()


def _day(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date().isoformat()


def record(name: str, usage: dict | None, flex: bool = False, fell_back: bool = False, failed: bool = False,
           now: datetime | None = None) -> None:
    """Count one call: its tokens from the Responses API ``usage``, whether Flex served it, and whether it fell back."""
    u = usage or {}
    add = {
        "calls": 1,
        "input": int(u.get("input_tokens") or 0),
        "cached": int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0),
        "output": int(u.get("output_tokens") or 0),
        "flex": int(bool(flex)),
        "fell_back": int(bool(fell_back)),
        "failed": int(bool(failed)),
    }
    with _lock:
        row = _pending.setdefault((_day(now), name or "other"), dict.fromkeys(FIELDS, 0))
        for k, v in add.items():
            row[k] += v


def save(s: Session, now: datetime | None = None) -> dict:
    """Add what's been counted to sync_state, keeping 14 days. Returns the saved days."""
    with _lock:
        pending = dict(_pending)
        _pending.clear()
    days = dict(get_state(s, KEY) or {})
    for (day, name), add in pending.items():
        row = dict((days.setdefault(day, {})).get(name) or dict.fromkeys(FIELDS, 0))
        for k in FIELDS:
            row[k] = int(row.get(k) or 0) + add.get(k, 0)
        days[day] = {**days[day], name: row}
    cutoff = _day((now or datetime.now(timezone.utc)) - timedelta(days=KEEP_DAYS))
    days = {d: v for d, v in days.items() if d > cutoff}
    if pending:
        set_state(s, KEY, days)
    return days


def totals(days: dict, last: int = 7, now: datetime | None = None) -> dict[str, dict[str, int]]:
    """Per task over the last ``last`` days."""
    cutoff = _day((now or datetime.now(timezone.utc)) - timedelta(days=last))
    out: dict[str, dict[str, int]] = {}
    for day, tasks in days.items():
        if day <= cutoff:
            continue
        for name, row in tasks.items():
            t = out.setdefault(name, dict.fromkeys(FIELDS, 0))
            for k in FIELDS:
                t[k] += int(row.get(k) or 0)
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["input"]))
