"""Microsoft 365 Copilot Cowork credits, reported by the WorkStation Edge extension.

Cowork's back end only accepts tokens for Microsoft's own pre-approved apps (AADSTS65002 for anything else, including
the Logic App connectors), so WorkStation can't ask it directly. The extension (extension/) asks from inside the Copilot
page, the same way "... > Usage details" does: GET /v1/cost gives your own credits ("Me") and the shared policy you
draw from ("Group": its name, total used and limit); /v1/cost/insights gives your credits per day. Only those numbers
are posted here. If the usage call hasn't run, the extension falls back to the group total Cowork caches in the
browser, which leaves "Me" as it was.

Microsoft's per-day figures can stop while the totals keep going up (from mid-October 2026 its own Usage chart showed
nothing), so WorkStation also keeps my total at each day's last report and works out the days Microsoft leaves out
(``my_days``).
"""

import io
import json
import os
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from .config import settings
from .credits import pace, record_history
from .state import get_state, set_state

KEY = "cowork.usage"
HISTORY_KEY = "cowork.usage.history"
ME_DAILY_KEY = "cowork.me.daily"
# My running total at the last report of each day (local date), to work out days Microsoft doesn't break down.
ME_TOTALS_KEY = "cowork.me.totals"
DAILY_DAYS = 120
# Under this, a gap between my total and Microsoft's days is rounding, not use.
SLACK = 1.0
# Shipped with WorkStation (Docker image and desktop app), so anyone can download it from Settings.
EXTENSION_DIR = Path(__file__).resolve().parent.parent / "extension"


def extension_version() -> str | None:
    try:
        return json.loads((EXTENSION_DIR / "manifest.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


HELLO_KEY = "extension.hello"  # the extension says hello when it's loaded and when Edge starts (1.7.0 on)
# Set by the desktop app: opens Edge's Extensions page in a profile and copies the folder (setup's "Set up" button).
SET_UP = None


def hello(s: Session, body: dict, now: datetime | None = None) -> dict:
    seen = {"version": str(body.get("extension_version") or "")[:16] or None,
            "at": (now or datetime.now(timezone.utc)).isoformat()}
    set_state(s, HELLO_KEY, seen)
    return seen


def extension_status(s: Session) -> dict:
    """Whether the extension is loaded somewhere: it said hello (1.7.0 on) or reported credits (any version)."""
    seen = get_state(s, HELLO_KEY)
    snap = get_state(s, KEY) or {}
    if not seen and snap.get("received_at"):
        seen = {"version": snap.get("extension_version"), "at": snap["received_at"]}
    return {"seen": seen, "latest": extension_version(), "folder": os.environ.get("SAW_EXTENSION_FOLDER") or None,
            "can_set_up": SET_UP is not None}


def extension_zip() -> bytes:
    """The extension folder as a zip, ready to unzip and load in Edge (or upload to Edge Add-ons)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(EXTENSION_DIR.iterdir()):
            if f.is_file():
                z.write(f, f.name)
    return buf.getvalue()


def _older(reported: str | None, latest: str | None) -> bool:
    """True if the extension that reported is older than the one WorkStation ships (before 1.3.0 it didn't say)."""
    if not latest:
        return False
    try:
        return tuple(map(int, (reported or "0").split("."))) < tuple(map(int, latest.split(".")))
    except ValueError:
        return False


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise ValueError("credit numbers must be non-negative numbers")
    return float(v)


def _limit(v) -> int | None:
    """Cowork uses -1 for 'no individual limit'."""
    if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0):
        return None
    return round(_num(v))


def _local_day(when: datetime) -> str:
    return when.astimezone(ZoneInfo(settings.timezone)).date().isoformat()


def _record_total(s: Session, when: datetime, total: int) -> None:
    totals = dict(get_state(s, ME_TOTALS_KEY) or {})
    totals[_local_day(when)] = total
    keep = sorted(totals)[-DAILY_DAYS:]
    set_state(s, ME_TOTALS_KEY, {d: totals[d] for d in keep})


def my_days(microsoft: dict, totals: dict, start: str) -> tuple[list[dict], list[dict]]:
    """My credits per day this period: Microsoft's figure where it has one, otherwise worked out from my running total.

    Between two reports, the rise in my total that Microsoft's days don't account for is used on the days it has no
    figure for: all of it on that day if there's one, or, across several, as one block over them all (``unsplit``),
    since nothing says how it divides. The total resets with the allowance, so it counts from 0 the day before ``start``.
    Use after the last report of a day lands on the next day with a report.
    """
    ms = {d: v for d, v in microsoft.items() if d >= start}
    days = {d: {"date": d, "credits": v, "source": "microsoft"} for d, v in ms.items()}
    unsplit: list[dict] = []
    points = sorted((d, v) for d, v in totals.items() if d >= start)
    if start and points:
        points.insert(0, ((date.fromisoformat(start) - timedelta(days=1)).isoformat(), 0))
    for (d0, t0), (d1, t1) in zip(points, points[1:]):
        span = [(date.fromisoformat(d0) + timedelta(days=i)).isoformat() for i in range(1, (date.fromisoformat(d1) - date.fromisoformat(d0)).days + 1)]
        rest = round(t1 - t0 - sum(ms.get(d, 0) for d in span), 2)
        if rest <= SLACK:
            continue
        missing = [d for d in span if d not in ms]
        if len(missing) == 1:
            days[missing[0]] = {"date": missing[0], "credits": rest, "source": "worked_out"}
        elif missing:
            unsplit.append({"from": missing[0], "to": missing[-1], "days": len(missing), "credits": rest})
        else:
            # Microsoft has every day but they add up to less: the difference goes on the last one.
            last = days[d1]
            days[d1] = {**last, "credits": round(last["credits"] + rest, 2), "source": "worked_out"}
    return [days[d] for d in sorted(days)], unsplit


def ingest(s: Session, body: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    prev = get_state(s, KEY) or {}
    if not get_state(s, ME_TOTALS_KEY) and (prev.get("me") or {}).get("consumed") is not None and prev.get("me_received_at"):
        # Before WorkStation kept my totals: start from the last one it had.
        _record_total(s, datetime.fromisoformat(prev["me_received_at"]), prev["me"]["consumed"])
    policy = body.get("policy")
    if not isinstance(policy, dict):
        raise ValueError("missing the group policy numbers")
    group = {
        "name": str(policy.get("name") or "")[:80] or (prev.get("group") or {}).get("name"),
        "consumed": round(_num(policy.get("consumed"))),
        "limit": _limit(policy.get("limit")),
    }
    if not group["limit"]:
        raise ValueError("missing the group limit")
    group["remaining"] = max(0, group["limit"] - group["consumed"])
    reset = str(body.get("resetOn") or "")[:10] or prev.get("reset_date")
    if reset:
        date.fromisoformat(reset)

    cached_only = bool(body.get("cached_only"))
    me = prev.get("me")
    if not cached_only and isinstance(body.get("user"), dict):
        me = {"consumed": round(_num(body["user"].get("consumed"))), "limit": _limit(body["user"].get("limit"))}
        _record_total(s, now, me["consumed"])
        daily = body.get("daily") or {}
        if isinstance(daily, dict) and daily:
            merged = dict(get_state(s, ME_DAILY_KEY) or {})
            for d, v in daily.items():
                date.fromisoformat(str(d))
                merged[str(d)] = round(_num(v), 2)
            keep = sorted(merged)[-DAILY_DAYS:]
            set_state(s, ME_DAILY_KEY, {d: merged[d] for d in keep})

    snap = {
        "group": group,
        "me": me,
        "reset_date": reset,
        "as_of": str(body.get("as_of") or "")[:40] or None,
        "tenant_id": str(body.get("tenant_id") or "")[:64] or prev.get("tenant_id"),
        "received_at": now.isoformat(),
        "me_received_at": now.isoformat() if (me and not cached_only) else prev.get("me_received_at"),
        "extension_version": str(body.get("extension_version") or "")[:16] or None,
    }
    set_state(s, KEY, snap)
    record_history(s, HISTORY_KEY, now, group["consumed"])
    return snap


def summary(s: Session, now: datetime | None = None) -> dict:
    latest = extension_version()
    # Set by the desktop app, which keeps an up-to-date copy of the extension there to load in Edge.
    folder = os.environ.get("SAW_EXTENSION_FOLDER") or None
    snap = get_state(s, KEY)
    if not snap or not snap.get("group"):
        return {"reported": False, "extension_latest": latest, "extension_folder": folder}
    g = snap["group"]
    out = {"reported": True, **snap, "extension_latest": latest, "extension_folder": folder,
           "extension_outdated": _older(snap.get("extension_version"), latest)}
    out.update(pace(g["consumed"], g["limit"], snap.get("reset_date"), get_state(s, HISTORY_KEY) or {}, now))
    start = out.get("period_start", "")
    totals = get_state(s, ME_TOTALS_KEY) or {}
    if not totals and (snap.get("me") or {}).get("consumed") is not None and snap.get("me_received_at"):
        totals = {_local_day(datetime.fromisoformat(snap["me_received_at"])): snap["me"]["consumed"]}  # until the next report
    out["me_daily"], out["me_unsplit"] = my_days(get_state(s, ME_DAILY_KEY) or {}, totals, start)
    me = snap.get("me")
    if me and g["consumed"]:
        out["me_share"] = round(100 * min(me["consumed"], g["consumed"]) / g["consumed"], 1)
    return out
