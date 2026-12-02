"""Azure usage: what this month is costing in the subscription WorkStation runs in, against its monthly credit.

Visual Studio subscriptions come with a monthly credit (A$80, say); go over it and Azure turns the subscription
off until the next month, and WorkStation's proxy and model with it. Every few hours, with WorkStation's own Azure
sign-in (setup_azure), this reads the month's actual cost by resource group, Azure's forecast for the month,
and any monthly budget (whose amount is taken as the credit, since there's no API for a Visual Studio credit).
Stored in sync_state "azure.usage"; the subscription and credit chosen on Token burn in "azure.usage.settings".
"""

import logging
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from . import setup_azure as az
from .config import settings
from .state import get_state, set_state

log = logging.getLogger(__name__)

KEY = "azure.usage"
SETTINGS = "azure.usage.settings"
TARGET = "setup.target"
EVERY = timedelta(hours=6)
COST_API = "2023-11-01"


def chosen(s: Session) -> dict:
    """The subscription and credit to use: as set in Settings, else the subscription the proxy was deployed to."""
    mine = dict(get_state(s, SETTINGS) or {})
    if not mine.get("subscription"):
        mine["subscription"] = (get_state(s, TARGET) or {}).get("subscription")
    return mine


def _rows(r: dict) -> list[dict]:
    p = r.get("properties") or {}
    cols = [c["name"] for c in p.get("columns") or []]
    return [dict(zip(cols, row)) for row in p.get("rows") or []]


def _station_groups(s: Session, sub: str) -> list[str]:
    """WorkStation's resource groups: where the proxy went, and where the AI model's Foundry resource is."""
    rg = (get_state(s, TARGET) or {}).get("resource_group")
    groups = {rg} if rg else {"WorkStation", "StationAtWork"}  # setup's default resource group, before and after the rename
    host = urlparse(settings.llm_base_url or "").hostname or ""
    if host:
        try:
            accounts = az.arm("GET", f"/subscriptions/{sub}/providers/Microsoft.CognitiveServices/accounts", "2023-05-01").get("value", [])
        except az.SetupError:
            accounts = []
        for a in accounts:
            ends = [(a.get("properties") or {}).get("endpoint") or ""] + list(((a.get("properties") or {}).get("endpoints") or {}).values())
            if a.get("name", "").lower() == host.split(".")[0].lower() or any(host in (e or "") for e in ends):
                groups.add(a["id"].split("/")[4])
    return sorted(g.lower() for g in groups if g)


def fetch(s: Session, sub: str, today: date) -> dict:
    scope = f"/subscriptions/{sub}"
    month_start = today.replace(day=1)
    month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    cost = az.arm("POST", f"{scope}/providers/Microsoft.CostManagement/query", COST_API, {
        "type": "ActualCost", "timeframe": "MonthToDate",
        "dataset": {"granularity": "None", "aggregation": {"totalCost": {"name": "Cost", "function": "Sum"}},
                    "grouping": [{"type": "Dimension", "name": "ResourceGroupName"}]},
    })
    groups = sorted(({"name": r.get("ResourceGroupName") or "(none)", "cost": round(float(r.get("Cost") or 0), 2)} for r in _rows(cost)),
                    key=lambda g: -g["cost"])
    currency = next((r.get("Currency") for r in _rows(cost) if r.get("Currency")), None)
    forecast = None
    try:
        f = az.arm("POST", f"{scope}/providers/Microsoft.CostManagement/forecast", COST_API, {
            "type": "ActualCost", "timeframe": "Custom",
            "timePeriod": {"from": month_start.isoformat(), "to": month_end.isoformat()},
            "dataset": {"granularity": "Daily", "aggregation": {"totalCost": {"name": "Cost", "function": "Sum"}}},
            "includeActualCost": True, "includeFreshPartialCost": False,
        })
        rows = _rows(f)
        if rows:
            forecast = round(sum(float(r.get("Cost") or 0) for r in rows), 2)
    except az.SetupError as e:
        log.info("no Azure forecast: %s", e)
    budget = None
    try:
        for b in az.arm("GET", f"{scope}/providers/Microsoft.Consumption/budgets", "2023-05-01").get("value", []):
            p = b.get("properties") or {}
            if p.get("timeGrain") in ("Monthly", "BillingMonth") and p.get("amount"):
                spent = (p.get("currentSpend") or {}).get("amount")
                budget = {"name": b.get("name"), "amount": float(p["amount"]),
                          "spent": round(float(spent), 2) if spent is not None else None}
                break
    except az.SetupError as e:
        log.info("no Azure budgets: %s", e)
    name = None
    try:
        name = az.arm("GET", scope, "2022-12-01").get("displayName")
    except az.SetupError:
        pass
    return {"subscription": sub, "subscription_name": name, "currency": currency, "groups": groups,
            "station_groups": _station_groups(s, sub), "forecast": forecast, "budget": budget}


def refresh(s: Session, now: datetime | None = None, force: bool = False) -> dict:
    now = now or datetime.now(timezone.utc)
    have = get_state(s, KEY) or {}
    sub = chosen(s).get("subscription")
    if not sub or not az.signed_in():
        return {}
    if not force and have.get("subscription") == sub and have.get("fetched_at") and \
            now - datetime.fromisoformat(have["fetched_at"]) < EVERY:
        return {}
    try:
        out = fetch(s, sub, now.astimezone().date())
        out["fetched_at"] = now.isoformat()
    except az.SetupError as e:
        out = {**have, "subscription": sub, "error": str(e)[:300], "fetched_at": now.isoformat()}
    set_state(s, KEY, out)
    return {"azure_usage": "error" if out.get("error") else "ok"}


def summary(s: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    mine = chosen(s)
    u = dict(get_state(s, KEY) or {})
    out: dict = {"signed_in": az.signed_in(), "subscription": mine.get("subscription"), "credit_set": mine.get("credit")}
    if not u or u.get("subscription") != mine.get("subscription") or "groups" not in u:
        return {**out, "error": u.get("error")} if u.get("subscription") == mine.get("subscription") else out
    total = round(sum(g["cost"] for g in u["groups"]), 2)
    spent = max(total, (u.get("budget") or {}).get("spent") or 0)
    station = round(sum(g["cost"] for g in u["groups"] if g["name"].lower() in u["station_groups"]), 2)
    credit = mine.get("credit") or (u.get("budget") or {}).get("amount")
    today = now.astimezone().date()
    start = today.replace(day=1)
    reset = (start + timedelta(days=32)).replace(day=1)
    days = (reset - start).days
    gone = (today - start).days + 1
    forecast = max(spent, u.get("forecast") or round(spent / gone * days, 2))
    out.update({
        "subscription_name": u.get("subscription_name"), "currency": u.get("currency") or "", "fetched_at": u.get("fetched_at"),
        "error": u.get("error"), "groups": u["groups"], "station_groups": u["station_groups"], "budget": u.get("budget"),
        "used": spent, "station": station, "other": round(spent - station, 2), "forecast": forecast, "credit": credit,
        "period_start": start.isoformat(), "reset_date": reset.isoformat(), "percent_of_period": round(100 * gone / days, 1),
    })
    if credit:
        out.update({"total": credit, "remaining": round(max(0.0, credit - spent), 2), "percent_used": round(100 * spent / credit, 1),
                    "on_track": forecast <= credit})
        if forecast > credit and spent < credit:
            per_day = max((forecast - spent) / max(1, days - gone), 0.01)
            out["runs_out_on"] = (today + timedelta(days=int((credit - spent) / per_day) + 1)).isoformat()
    return out
