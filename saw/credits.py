"""Shared arithmetic for monthly credit allowances (GitHub Copilot, Microsoft 365 Copilot Cowork)."""

import calendar
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from .state import get_state, set_state

HISTORY_DAYS = 120


def record_history(s: Session, key: str, now: datetime, used: int) -> None:
    """Keep the latest 'used' figure for each day, for the per-day chart."""
    hist = dict(get_state(s, key) or {})
    hist[now.date().isoformat()] = used
    cutoff = (now.date() - timedelta(days=HISTORY_DAYS)).isoformat()
    set_state(s, key, {d: v for d, v in sorted(hist.items()) if d >= cutoff})


def _month_before(d: date) -> date:
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def pace(used, entitlement, reset_date: str | None, history: dict, now: datetime | None = None) -> dict:
    """How far through the month and the allowance we are, and when it runs out at the current rate."""
    if not entitlement or used is None or not reset_date:
        return {}
    now = now or datetime.now(timezone.utc)
    reset_d = date.fromisoformat(reset_date[:10])
    start_d = _month_before(reset_d)
    start = datetime.combine(start_d, datetime.min.time(), timezone.utc)
    end = datetime.combine(reset_d, datetime.min.time(), timezone.utc)
    period_days = (end - start).total_seconds() / 86400
    elapsed = max(0.0, min(period_days, (now - start).total_seconds() / 86400))
    out = {
        "period_start": start_d.isoformat(),
        "days_left": max(0, round((end - now).total_seconds() / 86400, 1)),
        "percent_used": round(100 * used / entitlement, 1),
        "percent_of_period": round(100 * elapsed / period_days, 1) if period_days else None,
    }
    # A day in, the rate means something; before that it's noise.
    if elapsed >= 1:
        rate = used / elapsed
        projected = round(rate * period_days)
        out.update(per_day=round(rate), projected=projected, on_track=projected <= entitlement)
        if rate and used < entitlement and projected > entitlement:
            out["runs_out_on"] = (start + timedelta(days=entitlement / rate)).date().isoformat()
        elif used >= entitlement:
            out["runs_out_on"] = now.date().isoformat()
    out["history"] = [{"date": d, "used": v} for d, v in sorted(history.items()) if d >= start_d.isoformat()]
    return out
