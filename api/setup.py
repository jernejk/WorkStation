"""First-run setup (the wizard) and Settings for the proxy URL, GitHub token and Edge profiles."""

import html
import json
import logging
import re
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StrictInt
from sqlalchemy.orm import Session

from saw import appconfig, graph_auth, model_keeper, setup_model
from saw import setup_azure as az
from saw.config import settings
from saw.db import SessionLocal
from saw.state import get_state, set_state

router = APIRouter()
log = logging.getLogger(__name__)
TARGET = "setup.target"  # the subscription, resource group and region the proxy went into


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _target(s: Session) -> dict:
    t = get_state(s, TARGET) or {}
    if not t.get("subscription") or not t.get("resource_group"):
        raise HTTPException(400, "Deploy the proxy first.")
    return t


def _azure(fn, *args):
    try:
        return fn(*args)
    except az.SetupError as e:
        raise HTTPException(400, str(e)) from e


def edge_profiles(root: Path) -> list[dict]:
    """Edge's profiles, from its Local State file: folder, the name shown in Edge, and the account signed in to it."""
    try:
        cache = json.loads((root / "Local State").read_text(encoding="utf-8"))["profile"]["info_cache"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out = [{"dir": d, "name": p.get("name") or d, "user": p.get("user_name") or None} for d, p in cache.items()
           if (root / d / "History").is_file()]
    return sorted(out, key=lambda p: (p["dir"] != "Default", p["name"].lower()))


@router.get("/api/setup")
def setup_status(s: Session = Depends(db)):
    return {
        "needed": not settings.m365_connected,
        "model_enabled": settings.llm_enabled,
        "azure": az.public_state(),
        "target": get_state(s, TARGET),
        "app": appconfig.view(s),
    }


class OutlookIn(BaseModel):
    client_id: str = ""
    tenant: str = ""
    enable: Literal["email_drafts", "schedule_calendar_blocks"] | None = None


@router.post("/api/setup/outlook/signin")
def outlook_signin(body: OutlookIn):
    return graph_auth.signin(body.client_id, body.tenant, body.enable)


@router.post("/api/setup/outlook/cancel")
def outlook_cancel():
    graph_auth.cancel()
    return {"ok": True}


@router.post("/api/setup/outlook/{action}")
def outlook_connection(action: Literal["direct", "proxy", "disconnect"], s: Session = Depends(db)):
    try:
        if action == "disconnect":
            graph_auth.disconnect(s)
        else:
            graph_auth.select(s, action == "direct")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.commit()
    appconfig.load(s)
    return appconfig.view(s)


@router.post("/api/setup/azure/signin")
def azure_signin():
    return az.start_signin()


@router.get("/api/azure-usage")
def azure_usage(s: Session = Depends(db)):
    from saw.azure_usage import summary

    return summary(s)


class AzureUsageIn(BaseModel):
    subscription: str | None = None
    credit: float | None = None


@router.put("/api/azure-usage")
def azure_usage_settings(body: AzureUsageIn, s: Session = Depends(db)):
    """Choose the subscription and/or the monthly credit (0 clears it, to use the budget's amount), then refresh."""
    from saw import azure_usage as au

    mine = dict(get_state(s, au.SETTINGS) or {})
    if body.subscription is not None:
        mine["subscription"] = body.subscription.strip() or None
    if body.credit is not None:
        mine["credit"] = round(body.credit, 2) if body.credit > 0 else None
    set_state(s, au.SETTINGS, mine)
    s.commit()
    return azure_usage_refresh(s)


@router.post("/api/azure-usage/refresh")
def azure_usage_refresh(s: Session = Depends(db)):
    from saw import azure_usage as au

    au.refresh(s, force=True)
    s.commit()
    return au.summary(s)


@router.get("/api/llm/usage")
def llm_usage_totals(days: int = 7, s: Session = Depends(db)):
    """AI model calls and tokens per task (analysis, Ask, drafts…), and how many went on the cheaper Flex tier.
    Counts only, kept 14 days."""
    from saw import llm_usage as lu

    saved = lu.save(s)
    s.commit()
    return {"flex": settings._subscription is None and settings.llm_flex, "model": settings.active_model, "days": max(1, min(days, lu.KEEP_DAYS)),
            "tasks": lu.totals(saved, last=max(1, min(days, lu.KEEP_DAYS)))}


@router.get("/api/setup/azure/subscriptions")
def azure_subscriptions():
    """Listed in the background, every directory at once; call again until ``status`` is "done"."""
    return az.subscriptions_status()


@router.get("/api/setup/azure/regions")
def azure_regions(subscription: str, near: str | None = None):
    """The regions this subscription can put the proxy in, and the one nearest ``near`` (the time zone's guess)."""
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", subscription):
        raise HTTPException(400, "That isn't a subscription ID.")
    return _azure(az.proxy_regions, subscription, near)


class DeployIn(BaseModel):
    subscription: str
    resource_group: str = "WorkStation"
    location: str = "australiaeast"


@router.post("/api/setup/deploy")
def deploy(body: DeployIn, s: Session = Depends(db)):
    rg = body.resource_group.strip()
    if not rg or len(rg) > 90 or any(c in rg for c in "/\\?#%&"):
        raise HTTPException(400, "That isn't a valid resource group name.")
    set_state(s, TARGET, {"subscription": body.subscription, "resource_group": rg, "location": body.location})
    s.commit()
    return az.start_deploy(body.subscription, rg, body.location)


@router.get("/api/setup/connections")
def setup_connections(s: Session = Depends(db)):
    t = _target(s)
    return {"connections": _azure(az.connections, t["subscription"], t["resource_group"])}


@router.post("/api/setup/connections/{name}/consent")
def connection_consent(name: str, request: Request, s: Session = Depends(db)):
    if name not in az.connection_names():
        raise HTTPException(404, "No such connection")
    t = _target(s)
    redirect = f"{str(request.base_url).rstrip('/')}/api/setup/consent/{name}"
    started = time.monotonic()
    link = _azure(az.consent_link, t["subscription"], t["resource_group"], name, redirect)
    log.info("sign-in link for %s in %.1fs", name, time.monotonic() - started)
    return {"link": link}


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
        "<body style='font-family:Segoe UI,sans-serif;max-width:34rem;margin:4rem auto;line-height:1.5'>"
        f"<h2>{html.escape(title)}</h2>{body}</body>"
    )


@router.get("/api/setup/consent/{name}", response_class=HTMLResponse)
def consent_return(name: str, code: str | None = None, error: str | None = None, s: Session = Depends(db)):
    """Where the connection's sign-in sends the browser back to."""
    label = az.LABELS.get(name, name)
    t = get_state(s, TARGET) or {}
    if name not in az.connection_names() or not t:
        return _page("Not part of this setup", "<p>Close this tab and go back to WorkStation.</p>")
    connected = _page(f"{label} is connected", "<p>Close this tab and carry on in WorkStation.</p>"
                      "<script>setTimeout(() => window.close(), 1500)</script>")
    sub, rg = t["subscription"], t["resource_group"]
    if not code:
        if not error and az.connected_after_signin(sub, rg, name):
            return connected
        return _page(f"{label} wasn't connected", f"<p>{html.escape(error or 'The sign-in was cancelled.')}</p>"
                     "<p>Close this tab and try again from WorkStation.</p>")
    try:
        az.confirm(sub, rg, name, code)
    except az.SetupError as e:
        if az.connected_after_signin(sub, rg, name, wait=2):
            return connected  # e.g. the same sign-in came back twice and the first one already confirmed it
        portal = html.escape(f"https://portal.azure.com/#resource/subscriptions/{sub}/resourceGroups/"
                             f"{rg}/providers/Microsoft.Web/connections/{name}/edit")
        return _page(f"{label} wasn't connected", f"<p>{html.escape(str(e))}</p><p>Sign it in from the Azure portal instead: "
                     f"<a href='{portal}'>Edit API connection</a>, then Authorize and Save.</p>")
    return connected


@router.post("/api/setup/finish")
def setup_finish(s: Session = Depends(db)):
    """Saves the proxy's URL (encrypted) once its connections are signed in."""
    t = _target(s)
    url = _azure(az.callback_url, t["subscription"], t["resource_group"])
    appconfig.save(s, proxy_url=url)
    graph_auth.select(s, False)
    s.commit()
    appconfig.load(s)
    return appconfig.view(s)


@router.get("/api/setup/edge-profiles")
def setup_edge_profiles():
    return {"profiles": edge_profiles(Path(settings.browser_dir)), "selected": list(settings.browser_profiles or [])}


class AppIn(BaseModel):
    proxy_url: str | None = None
    github_token: str | None = None
    browser_profiles: list[str] | None = None
    work_start_hour: float | None = None  # on the hour or half hour
    work_end_hour: float | None = None
    work_days: list[int] | None = None
    english: str | None = None
    auto_update: bool | None = None
    done_check: str | None = None  # cautious, balanced or keen
    email_drafts: bool | None = None
    teams_post: bool | None = None
    collect_interval_minutes: StrictInt | None = None
    # Settings → Scheduling (saw/schedule.py)
    schedule_suggested_dates: bool | None = None
    schedule_time_estimates: bool | None = None
    schedule_reminder_notifications: bool | None = None
    schedule_reminder_time: str | None = None  # "09:00"
    schedule_calendar_blocks: bool | None = None
    schedule_other_availability: bool | None = None
    schedule_block_title_detail: bool | None = None
    schedule_block_details: bool | None = None
    schedule_block_minutes: StrictInt | None = None
    schedule_block_horizon_days: StrictInt | None = None


@router.get("/api/settings/app")
def app_get(s: Session = Depends(db)):
    return appconfig.view(s)


@router.put("/api/settings/app")
def app_put(body: AppIn, s: Session = Depends(db)):
    try:
        out = appconfig.save(s, **body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.commit()
    return out


@router.delete("/api/settings/app/{field}")
def app_reset(field: str, s: Session = Depends(db)):
    if field not in appconfig.FIELDS:
        raise HTTPException(404, "No such setting")
    out = appconfig.reset(s, field)
    s.commit()
    return out


# ---------------------------------------------------------------- the AI model (#109)


class ModelWhere(BaseModel):
    subscription: str | None = None  # default: the proxy's
    location: str | None = None


def _where(s: Session, body: ModelWhere | None) -> tuple[str, str, str]:
    t = _target(s)
    return (body and body.subscription) or t["subscription"], t["resource_group"], (body and body.location) or t["location"]


@router.get("/api/setup/model")
def model_status(s: Session = Depends(db)):
    return setup_model.status(s)


@router.post("/api/setup/model/check")
def model_check(body: ModelWhere | None = None, s: Session = Depends(db)):
    """What this subscription allows: its quota tier and the best model with quota."""
    sub, _, location = _where(s, body)
    return _azure(setup_model.check, sub, location)


@router.post("/api/setup/model/create")
def model_create(body: ModelWhere | None = None, s: Session = Depends(db)):
    sub, rg, location = _where(s, body)
    return setup_model.start_create(sub, rg, location, (az.state.get("account") or {}).get("oid"))


@router.post("/api/setup/model/recheck")
def model_recheck():
    """Settings → AI model, after signing in to Azure again: run the daily check now, in the background."""
    return setup_model._run("check", model_keeper.keep)
