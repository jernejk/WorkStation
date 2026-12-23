"""Keeps the AI model current, by itself: once a day, in the run, the model in use is made the one it should be.

The model it should be is the one Loryan names for everyone (``ai_model`` in latest.json, saw/updates.py), or, when
he hasn't, the best in ``setup_model.PREFERENCE`` with quota. Which model to look after:

- One WorkStation created or adopted before (``MANAGED``), while Settings still points at its resource.
- Otherwise a model on an Azure AI resource (``<name>.services.ai.azure.com``, ``.openai.azure.com`` or
  ``.cognitiveservices.azure.com``) that the Azure sign-in from setup can see: it's adopted (``adopted: true``).
- A model anywhere else, or a resource the sign-in can't see, is the person's own choice and left alone (checked
  again weekly in case that changes).
- No model at all, once setup is done: one is created as setup does.

To move: deploy the wanted model on the same resource if it isn't there (Global Standard, as much quota as is left up
to setup's amount), test it, then switch; the old deployment stays, and a model that doesn't answer isn't switched to.
Never to a model lower in PREFERENCE unless Loryan names it, or the current one has stopped working (its deployment
is gone or broken), when the best available is used. No quota for the wanted model: keep the current one and try
tomorrow. Each switch goes in the action log (Manage → Done for you); nothing is shown otherwise, except a note in
Settings → AI model when something stops the check.

It runs in the background so a collection never waits for Azure, never raises into the run, and backs off after
failures. Stored in sync_state "ai.keeper", with the subscription's Foundry quota tier and a line saying what the check
saw (also in the log), so "not offered here" and "no quota on Free Tier" can be told apart.
"""

import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from . import llmconfig, updates
from . import setup_azure as az
from . import setup_model as sm
from .actions import record
from .config import settings
from .db import SessionLocal
from .state import get_state, set_state

log = logging.getLogger(__name__)

KEY = sm.KEEPER
TARGET = "setup.target"  # where setup put the proxy (api/setup.py), and so where it creates the model
EVERY = timedelta(hours=24)
WEEK = timedelta(days=7)
HOST = re.compile(r"^([a-z0-9][a-z0-9-]*)\.(?:services\.ai|openai|cognitiveservices)\.azure\.com$", re.I)

_lock = threading.Lock()


def azure_account(base_url: str | None) -> str | None:
    """The resource's name (its subdomain) when the endpoint is an Azure AI resource, else None."""
    try:
        host = urlsplit((base_url or "").strip()).hostname or ""
    except ValueError:
        return None
    m = HOST.match(host)
    return m.group(1).lower() if m else None


def rank(model: str | None) -> int:
    """Place in PREFERENCE, best first; a model not in it ranks below all of them."""
    return sm.PREFERENCE.index(model) if model in sm.PREFERENCE else len(sm.PREFERENCE)


def _effort(model: str, current: str) -> str:
    reasons = model.startswith(("gpt-6", "gpt-5", "o"))
    return (current or "low") if reasons else ""


def _wait(status: str, failures: int) -> timedelta:
    if status == "left_alone":
        return WEEK
    if failures:
        return min(EVERY * 2 ** (failures - 1), WEEK)
    return EVERY


def due(st: dict, now: datetime) -> bool:
    return not st.get("next_at") or now >= datetime.fromisoformat(st["next_at"])


# ---------------------------------------------------------------- Azure


def find_account(name: str, first_sub: str | None = None) -> dict | None:
    """The Azure AI resource with this subdomain, in any subscription the saved sign-in can see."""
    subs = [x["id"] for x in az.subscriptions()]
    if not subs:
        az.token()  # no subscriptions at all is usually a sign-in that has expired: say so
        return None
    if first_sub in subs:
        subs.remove(first_sub)
        subs.insert(0, first_sub)
    for sub in subs:
        try:
            accounts = az.arm("GET", f"/subscriptions/{sub}/providers/{sm.NS}/accounts", sm.API).get("value") or []
        except az.SetupError as e:
            if e.status in (None, 429):  # not a real answer: the sign-in, or Azure busy or not answering
                raise
            log.info("couldn't list AI resources in %s: %s", sub, e)
            continue
        for a in accounts:
            p = a.get("properties") or {}
            if name in ((p.get("customSubDomainName") or "").lower(), (a.get("name") or "").lower()):
                parts = (a.get("id") or "").split("/")
                rg = parts[parts.index("resourceGroups") + 1] if "resourceGroups" in parts else None
                if rg:
                    return {"subscription": sub, "resource_group": rg, "location": a.get("location"),
                            "account": a["name"], "subdomain": name, "kind": a.get("kind") or "AIServices"}
    return None


def deployments(sub: str, rg: str, account: str) -> dict[str, dict]:
    """Deployment name -> {model, ok}: what model it serves and whether it's working (provisioned)."""
    v = az.arm("GET", f"{sm._account_path(sub, rg, account)}/deployments", sm.API).get("value") or []
    out = {}
    for d in v:
        p = d.get("properties") or {}
        if d.get("name"):
            out[d["name"]] = {"model": (p.get("model") or {}).get("name"), "ok": p.get("provisioningState") == "Succeeded"}
    return out


# ---------------------------------------------------------------- the daily check


def refresh(s, now: datetime | None = None, force: bool = False) -> dict:
    """In each run: starts the check in the background when it's due (daily, weekly when left alone, later after
    failures). Never waits for Azure."""
    now = now or datetime.now(timezone.utc)
    if llmconfig.subscription(s):
        return {}
    if not force and not due(get_state(s, KEY) or {}, now):
        return {}
    if _lock.locked():
        return {}
    az._background(lambda: keep(now), "ai-model-keeper")
    return {"ai_model_check": "started"}


def keep(now: datetime | None = None) -> dict:
    """The check itself. Never raises: what happened is saved in KEY and returned."""
    if not _lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        now = now or datetime.now(timezone.utc)
        before: dict = {}
        try:
            with SessionLocal() as s:
                before = get_state(s, KEY) or {}
            out = _keep(now)
        except az.SetupError as e:
            out = _blocked(e)
        except Exception:  # noqa: BLE001 - never into the run
            log.exception("AI model check failed")
            out = {"status": "blocked", "reason": "error",
                   "note": "Couldn't check the AI model this time. WorkStation will try again."}
        log.info("AI model check: %s %s%s", out.get("status"), out.get("note") or "",
                 f" [{out['seen']}]" if out.get("seen") else "")
        failures = (before.get("failures") or 0) + 1 if out["status"] == "blocked" else 0
        out.update(checked_at=now.isoformat(), failures=failures,
                   next_at=(now + _wait(out["status"], failures)).isoformat())
        try:
            with SessionLocal() as s:
                set_state(s, KEY, out)
                s.commit()
        except Exception:  # noqa: BLE001
            log.exception("couldn't save the AI model check")
        return out
    finally:
        _lock.release()


def _blocked(e: az.SetupError) -> dict:
    msg = str(e)
    if "Signed out" in msg or "sign in to it separately" in msg:
        why = az.state.get("expired_why")
        return {"status": "blocked", "reason": "signin",
                "note": f"Couldn't check: your Azure sign-in has expired{f' ({why})' if why else ''}."}
    if e.status == 403:
        return {"status": "blocked", "reason": "permission",
                "note": "Couldn't check: your Azure account isn't allowed to change the AI resource."}
    return {"status": "blocked", "reason": "azure", "note": f"Couldn't check: {msg[:300]}"}


def _left_alone(why: str) -> dict:
    return {"status": "left_alone", "note": why}


def _keep(now: datetime) -> dict:
    with SessionLocal() as s:
        if llmconfig.subscription(s):
            return _left_alone("You chose a subscription model in Settings.")
        values, _ = llmconfig.effective(s)
        managed = dict(get_state(s, sm.MANAGED) or {})
        target = get_state(s, TARGET) or {}
        named = updates.wanted_model(s)

    if not (values["base_url"] and values["model"]):
        if not (settings.proxy_url and target.get("subscription") and target.get("resource_group") and target.get("location")):
            return _left_alone("There's no AI model yet. WorkStation will create one once setup is finished.")
        try:
            made = sm.create(target["subscription"], target["resource_group"], target["location"],
                             (az.state.get("account") or {}).get("oid"))
        except az.SetupError as e:
            out = _blocked(e)
            if out["reason"] == "azure":
                out["note"] = f"Couldn't create an AI model: {str(e)[:300]}"
            return out
        with SessionLocal() as s:
            record(s, "switched", "workstation", reason=f"You had no AI model, so WorkStation created one with {made['model']}.",
                   subject={"kind": "ai_model", "from": None, "to": made["model"], "account": made["account"]})
            s.commit()
        return _keep(now)  # now there's one: is it the one it should be?

    name = azure_account(values["base_url"])
    if not name:
        return _left_alone("Your AI model isn't on Azure, so WorkStation leaves it as it is.")
    if managed.get("account") and name == (managed.get("subdomain") or managed["account"]).lower():
        where = managed
    else:
        found = find_account(name, target.get("subscription"))
        if not found:
            return _left_alone(f"WorkStation can't see {name} with your Azure sign-in, so it leaves your model as it is.")
        where = {**found, "adopted": True, "adopted_at": now.isoformat()}
        log.info("AI model: adopting %s", found["account"])
    out = _manage(where, values, named, now)
    if out.get("status") == "ok" and out.get("waiting_for") and out["waiting_for"] != out.get("model"):
        out["waiting_why"] = waiting_why(out["waiting_for"], out.get("tier"))
    return out


def waiting_why(model: str, tier_name: str | None) -> str:
    """Why the model it wants isn't available yet, in words for Settings → AI model."""
    if sm.is_free(tier_name):
        return (f"Your Azure subscription is on Microsoft's Foundry Free Tier, which has no quota for {model}. "
                "Microsoft moves subscriptions to a higher tier by itself as they're used; it can't be asked for.")
    return f"Your Azure subscription has no quota for {model} yet. WorkStation checks again each day."


def _seen(found: list[dict], tier_name: str | None, location: str) -> str:
    """One line for the log: what this check saw, e.g. "australiaeast, Free Tier: gpt-6.1-sol 0K free, ..."."""
    models = ", ".join(f"{m['name']} {m['available']}K free" if m["version"] else f"{m['name']} not offered" for m in found)
    return f"{location}, {tier_name or 'tier unknown'}: {models}"


def _manage(where: dict, values: dict, named: str | None, now: datetime) -> dict:
    sub, rg, account, location = where["subscription"], where["resource_group"], where["account"], where["location"]
    deps = deployments(sub, rg, account)
    cur = deps.get(values["model"])
    current = cur["model"] if cur else None
    working = bool(cur and cur["ok"])
    deployed: dict[str, str] = {}  # model -> a working deployment of it, its own name first
    for d, info in deps.items():
        if info["ok"] and info["model"] and (info["model"] not in deployed or d == info["model"]):
            deployed[info["model"]] = d
    if values["model"] in deps and working:
        deployed[current] = values["model"]

    found = sm.models(sub, location, (named,) if named else (), where.get("kind") or "AIServices")
    tier_name = sm.tier(sub).get("name")
    seen = _seen(found, tier_name, location)
    usable = [m for m in found if m["name"] in deployed or (m["version"] and m["available"] >= sm.ENOUGH)]
    keep_where = {**where, "model": current or values["model"], "deployment": values["model"]}

    def stay(waiting_for: str | None = None) -> dict:
        _save_managed(keep_where)
        return {"status": "ok", "model": current or values["model"], "account": account, "waiting_for": waiting_for,
                "tier": tier_name, "seen": seen}

    if working and named and current == named:
        return stay()
    if working and not named and rank(current) == 0:
        return stay()
    choice, why = None, ""
    if named and (m := next((m for m in usable if m["name"] == named), None)):
        choice, why = m, f"{named} is the model WorkStation now uses for everyone."
    elif working and named:
        return stay(named)  # no quota for it yet: tomorrow
    elif working:
        better = [m for m in usable if rank(m["name"]) < rank(current)]
        if not better:
            return stay(sm.PREFERENCE[0])
        choice = better[0]
        why = f"{choice['name']} is now available to your Azure subscription, and it's better than {current}."
    else:
        choice = next((m for m in usable if m["name"] in sm.PREFERENCE), None)
        if not choice:
            ask = ("It's on Microsoft's Foundry Free Tier, which can't ask for more; use your own model in the meantime."
                   if sm.is_free(tier_name) else f"Request some: {sm.QUOTA_FORM}")
            return {"status": "blocked", "reason": "quota", "account": account, "tier": tier_name, "seen": seen,
                    "note": f"Your AI model ({values['model']}) has stopped working, and your subscription has no quota "
                            f"for another yet. {ask}"}
        why = (f"{values['model']} stopped working (its deployment is gone or broken), so WorkStation moved to "
               f"{choice['name']}, the best one available.")
    return {**_switch(where, values, choice, deployed, deps, current, why, now), "tier": tier_name, "seen": seen}


def _switch(where: dict, values: dict, m: dict, deployed: dict, deps: dict, current: str | None, why: str,
            now: datetime) -> dict:
    sub, rg, account = where["subscription"], where["resource_group"], where["account"]
    model = m["name"]
    deployment = deployed.get(model)
    if not deployment:
        deployment = model if model not in deps else f"{model}-workstation"
        sm.deploy_model(sub, rg, account, m, deployment)
    try:
        key = az.arm("POST", f"{sm._account_path(sub, rg, account)}/listKeys", sm.API).get("key1") or values["api_key"]
    except az.SetupError as e:
        log.info("couldn't list %s's keys, using the saved one: %s", account, e)
        key = values["api_key"]
    effort = _effort(model, values["reasoning_effort"])
    t = sm._test(values["base_url"], deployment, effort, key)
    if not t["ok"]:
        _save_managed({**where, "model": current or values["model"], "deployment": values["model"]})
        return {"status": "blocked", "reason": "test", "account": account,
                "note": f"{model} was put in place but didn't answer, so WorkStation kept {current or values['model']}: {t['message']}"}
    with SessionLocal() as s:
        llmconfig.save(s, values["base_url"], deployment, effort, key)
        set_state(s, sm.MANAGED, {**where, "model": model, "deployment": deployment,
                                  "previous_model": current or values["model"], "switched_at": now.isoformat()})
        record(s, "switched", "workstation", reason=why,
               subject={"kind": "ai_model", "from": current or values["model"], "to": model, "account": account,
                        "deployment": deployment})
        s.commit()
    log.info("AI model: switched from %s to %s on %s", current or values["model"], model, account)
    return {"status": "ok", "model": model, "account": account, "switched_from": current or values["model"]}


def _save_managed(m: dict) -> None:
    with SessionLocal() as s:
        if get_state(s, sm.MANAGED) != m:
            set_state(s, sm.MANAGED, m)
            s.commit()
