"""Setup creates the AI model (#109): the best model this subscription's Foundry quota allows, kept current later.

New Visual Studio subscriptions start on Microsoft's Foundry "Free Tier", where gpt-6.1-sol has no quota (limit 0) but
gpt-5-mini has some. Microsoft moves a subscription up a tier by itself over time (mostly from Foundry use); there's no
API to ask for it. So setup:

1. Checks the subscription: its offer, quota tier, whether Microsoft.CognitiveServices is registered (registers it if
   not), the default version of each model on offer, and how much Global Standard quota each has left.
   Foundry is in fewer regions than the proxy (none in Australia Southeast, GH#38), so the resource goes in the proxy's
   region if it can, otherwise the nearest region that has Foundry and quota for a model in ``PREFERENCE``.
2. Creates a Foundry resource (kind AIServices) in the proxy's resource group and deploys the first model in
   ``PREFERENCE`` with quota, then saves its endpoint, deployment and key as the AI model (``llmconfig``), tested.
3. After that, saw/model_keeper.py keeps the model current once a day: the model Loryan names centrally, or the
   best one with quota, deployed on the same resource, tested and switched to; the old deployment stays.

Anyone can still use their own model instead.
"""

import hashlib
import logging
import threading
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from . import llmconfig
from . import setup_azure as az
from .db import SessionLocal
from .state import get_state, set_state

log = logging.getLogger(__name__)

PREFERENCE = ("gpt-6.1-sol", "gpt-6.1-terra", "gpt-5-mini", "gpt-4.1-mini")  # best first
WANT = 100  # capacity to ask for (thousands of tokens a minute), less if less is left
ENOUGH = 10  # below this a model is as good as unavailable
NS = "Microsoft.CognitiveServices"
API = "2024-10-01"
TIERS_API = "2025-10-01-preview"
NEAREST = 4  # regions to look at for quota, nearest first, when the proxy's region has none
QUOTA_FORM = "https://aka.ms/oai/stuquotarequest"
MANAGED = "ai.managed"  # the resource and model WorkStation looks after: {subscription, resource_group, location, account, model, ...}
KEEPER = "ai.keeper"  # the daily check's last result (saw/model_keeper.py)
SECONDS = 600  # longest to wait for Azure to create something

_lock = threading.Lock()
job: dict = {"status": "idle", "step": None, "error": None, "result": None}


def _sub(sub: str) -> str:
    return f"/subscriptions/{sub}"


def _account_path(sub: str, rg: str, account: str) -> str:
    return f"{az._rg(sub, rg)}/providers/{NS}/accounts/{account}"


# ---------------------------------------------------------------- what this subscription allows


def provider_state(sub: str) -> str:
    return az.arm("GET", f"{_sub(sub)}/providers/{NS}", "2021-04-01").get("registrationState") or "Unknown"


def register_provider(sub: str, wait: float = 180) -> None:
    if provider_state(sub) == "Registered":
        return
    az.arm("POST", f"{_sub(sub)}/providers/{NS}/register", "2021-04-01")
    deadline = time.monotonic() + wait
    while provider_state(sub) != "Registered":
        if time.monotonic() > deadline:
            raise az.SetupError(f"Azure is still registering {NS} for this subscription. Try again in a few minutes.")
        time.sleep(5)


def tier(sub: str) -> dict:
    """The subscription's Foundry quota tier ("Free Tier", "Tier 1" ... "Tier 6"). Microsoft moves it up by itself, from
    use that runs into its limits, payment history and the offer; Free Tier has no gpt-6.x quota and can't ask for any."""
    try:
        v = az.arm("GET", f"{_sub(sub)}/providers/{NS}/quotaTiers", TIERS_API).get("value") or []
    except az.SetupError as e:
        log.info("no quota tier for %s: %s", sub, e)
        return {}
    p = (v[0].get("properties") if v else None) or {}
    return {"name": p.get("currentTierName"), "upgrade_policy": p.get("tierUpgradePolicy")}


def models(sub: str, location: str, also: tuple[str, ...] = (), kind: str = "AIServices") -> list[dict]:
    """Each model in PREFERENCE (and ``also``): its default Global Standard version here and the quota left for it
    (never below 0: what's in use can be more than the limit)."""
    names = PREFERENCE + tuple(n for n in also if n not in PREFERENCE)
    offered = az.arm("GET", f"{_sub(sub)}/providers/{NS}/locations/{location}/models", API).get("value") or []
    versions: dict[str, str] = {}
    for m in offered:
        mm = m.get("model") or {}
        name = mm.get("name")
        if m.get("kind") != kind or name not in names or not mm.get("isDefaultVersion"):
            continue
        if any(sk.get("name") == "GlobalStandard" for sk in mm.get("skus") or []):
            versions[name] = mm.get("version")
    usage = {u.get("name", {}).get("value"): u
             for u in az.arm("GET", f"{_sub(sub)}/providers/{NS}/locations/{location}/usages", API).get("value") or []}
    out = []
    for name in names:
        # Azure names some quotas without the hyphen after "gpt": gpt-4.1-mini's is OpenAI.GlobalStandard.gpt4.1-mini.
        u = next((usage[k] for k in (f"OpenAI.GlobalStandard.{name}", f"OpenAI.GlobalStandard.{name.replace('gpt-4', 'gpt4', 1)}")
                  if k in usage), {})
        limit, used = int(u.get("limit") or 0), int(u.get("currentValue") or 0)
        out.append({"name": name, "version": versions.get(name), "limit": limit, "used": used,
                    "available": max(0, limit - used)})
    return out


def regions(sub: str, near: str) -> tuple[str, list[dict]]:
    """``near``'s name for people ("Australia Southeast"), and the regions where this subscription can create a Foundry
    resource, nearest ``near`` first (``near`` itself, if it's one, then the same geography): [{name, label}]. Both come
    from Azure, so new regions are picked up without a release."""
    can = az.offered(sub, NS, "accounts")
    try:
        places = az.locations(sub)
    except az.SetupError as e:
        if e.status == 429:
            raise
        log.info("AI model: no list of regions: %s", e)
        places = {}  # then just alphabetical, after near
    near_label = az.label(places, near)
    if can is None:  # Azure didn't say: try the one asked for
        return near_label, [{"name": near, "label": near_label}]
    names = az.nearest([n for n in can if n in places or not places], places, near)
    return near_label, [{"name": n, "label": az.label(places, n)} for n in names]


def place(sub: str, near: str) -> dict:
    """Where the AI model goes: ``near`` (the proxy's region) if Foundry is there with quota for a model WorkStation
    can use, otherwise the nearest of the next few regions that is, otherwise the nearest one that has Foundry (so
    "no quota" is about a real place). {location, label, asked, asked_label, models}."""
    near_label, options = regions(sub, near)
    first = None
    for r in options[:NEAREST]:
        try:
            found = models(sub, r["name"])
        except az.SetupError as e:
            if e.status == 429:
                raise
            log.info("AI model: can't use %s: %s", r["name"], e)
            continue
        here = {"location": r["name"], "label": r["label"], "asked": near, "asked_label": near_label, "models": found}
        if best(found):
            return here
        first = first or here
    if first:
        return first
    raise az.SetupError(f"Azure AI Foundry isn't available to this subscription in {near_label} or the regions near it.")


def is_free(tier_name: str | None) -> bool:
    return bool(tier_name) and ("free" in tier_name.lower() or tier_name.strip().lower() == "tier 0")


def best(found: list[dict]) -> dict | None:
    return next((m for m in found if m["version"] and m["available"] >= ENOUGH), None)


def _unregistered_place(sub: str, near: str) -> dict:
    """Before Microsoft.CognitiveServices is registered Azure won't list models, but it does say where Foundry is."""
    near_label, options = regions(sub, near)
    if not options:
        raise az.SetupError(f"Azure AI Foundry isn't available to this subscription in {near_label} or the regions near it.")
    return {"location": options[0]["name"], "label": options[0]["label"], "asked": near, "asked_label": near_label, "models": []}


def check(sub: str, location: str) -> dict:
    offer = (az.arm("GET", _sub(sub), "2020-01-01").get("subscriptionPolicies") or {}).get("quotaId")
    provider = provider_state(sub)
    at = place(sub, location) if provider == "Registered" else _unregistered_place(sub, location)
    found = at["models"]
    choice = best(found)
    t = tier(sub) if provider == "Registered" else {}
    return {"offer": offer, "tier": t.get("name"), "upgrade_policy": t.get("upgrade_policy"), "provider": provider,
            "models": found, "choice": choice["name"] if choice else None, "best": PREFERENCE[0],
            "quota_form": QUOTA_FORM, "location": at["location"], "location_label": at["label"],
            "asked": at["asked"], "asked_label": at["asked_label"]}


# ---------------------------------------------------------------- creating it


def account_name(sub: str, rg: str, oid: str | None) -> str:
    """Also the resource's subdomain, so unique across Azure: one per person, subscription and resource group."""
    return "workstation-" + hashlib.sha256(f"{sub}/{rg}/{oid or ''}".lower().encode()).hexdigest()[:10]


def _wait_for(path: str, what: str) -> dict:
    deadline = time.monotonic() + SECONDS
    while True:
        r = az.arm("GET", path, API)
        st = (r.get("properties") or {}).get("provisioningState")
        if st == "Succeeded":
            return r
        if st in ("Failed", "Canceled"):
            raise az.SetupError(f"Azure couldn't create the {what} ({st.lower()}).")
        if time.monotonic() > deadline:
            raise az.SetupError(f"The {what} is taking longer than {SECONDS // 60} minutes; check it in the Azure portal.")
        time.sleep(5)


def create_account(sub: str, rg: str, location: str, account: str) -> dict:
    path = _account_path(sub, rg, account)
    body = {"location": location, "kind": "AIServices", "sku": {"name": "S0"},
            "properties": {"customSubDomainName": account, "publicNetworkAccess": "Enabled"}}
    try:
        az.arm("PUT", path, API, body)
    except az.SetupError as e:
        if "restore" not in str(e).lower():
            raise
        # Deleted recently (Azure keeps it for 48 hours): bring it back rather than fail.
        body["properties"]["restore"] = True
        az.arm("PUT", path, API, body)
    return _wait_for(path, "AI resource")


def deploy_model(sub: str, rg: str, account: str, m: dict, deployment: str | None = None) -> None:
    path = f"{_account_path(sub, rg, account)}/deployments/{deployment or m['name']}"
    az.arm("PUT", path, API, {
        "sku": {"name": "GlobalStandard", "capacity": min(WANT, m["available"])},
        "properties": {"model": {"format": "OpenAI", "name": m["name"], "version": m["version"]},
                       "versionUpgradeOption": "OnceNewDefaultVersionAvailable"},
    })
    _wait_for(path, f"{m['name']} deployment")


def base_url(account: str) -> str:
    return f"https://{account}.services.ai.azure.com/openai/v1"


def _test(url: str, model: str, effort: str, key: str, wait: float = 180) -> dict:
    """A new deployment can answer 404 or 401 for a minute or two while Azure finishes, so this tries again."""
    deadline = time.monotonic() + wait
    while True:
        t = llmconfig.test(url, model, effort, key)
        if t["ok"] or time.monotonic() > deadline or not any(c in t["message"] for c in ("HTTP 401", "HTTP 404", "Couldn't reach")):
            return t
        time.sleep(10)


def _step(text: str) -> None:
    job["step"] = text
    log.info("AI model: %s", text)


def create(sub: str, rg: str, location: str, oid: str | None) -> dict:
    _step("Checking what your subscription allows")
    register_provider(sub)
    with SessionLocal() as s:
        managed = get_state(s, MANAGED) or {}
    again = managed.get("subscription") == sub and managed.get("resource_group") == rg
    account = managed.get("account") if again else account_name(sub, rg, oid)
    if again and managed.get("location"):  # a resource's region can't change
        location, found = managed["location"], models(sub, managed["location"])
    else:
        at = place(sub, location)
        location, found = at["location"], at["models"]
    m = best(found)
    if not m:
        raise az.SetupError("Your subscription has no quota for any of " + ", ".join(PREFERENCE) +
                            f" yet. Request some ({QUOTA_FORM}), or use your own model.")
    _step("Creating your AI resource in Azure")
    create_account(sub, rg, location, account)
    _step(f"Deploying {m['name']}")
    deploy_model(sub, rg, account, m)
    _step("Getting its key")
    key = az.arm("POST", f"{_account_path(sub, rg, account)}/listKeys", API).get("key1")
    if not key:
        raise az.SetupError("Azure didn't give WorkStation the resource's key.")
    _step(f"Sending {m['name']} a test question")
    effort = "low" if m["name"].startswith(("gpt-6", "gpt-5")) else ""
    t = _test(base_url(account), m["name"], effort, key)
    if not t["ok"]:
        raise az.SetupError(f"The model was created but didn't answer: {t['message']}")
    t_info = tier(sub)
    with SessionLocal() as s:
        llmconfig.save(s, base_url(account), m["name"], effort, key)
        set_state(s, MANAGED, {"subscription": sub, "resource_group": rg, "location": location, "account": account,
                               "model": m["name"], "tier": t_info.get("name"),
                               "created_at": datetime.now(timezone.utc).isoformat()})
        s.commit()
    return {"model": m["name"], "account": account, "tier": t_info.get("name"), "best": PREFERENCE[0], "answered": t["message"]}


def _run(name: str, fn, *args) -> dict:
    with _lock:
        if job["status"] == "running":
            return dict(job)
        job.update(status="running", step=None, error=None, result=None)

    def go() -> None:
        try:
            job.update(status="done", result=fn(*args), step=None)
        except Exception as e:  # noqa: BLE001 - shown on the page
            log.warning("AI model %s failed: %s", name, e)
            job.update(status="error", error=str(e)[:600], step=None)

    az._background(go, f"ai-model-{name}")
    return dict(job)


def start_create(sub: str, rg: str, location: str, oid: str | None) -> dict:
    return _run("create", create, sub, rg, location, oid)


def status(s: Session) -> dict:
    return {"job": dict(job), "managed": get_state(s, MANAGED), "keeper": get_state(s, KEEPER), "best": PREFERENCE[0],
            "quota_form": QUOTA_FORM}
