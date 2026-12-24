"""First-run setup: deploy this person's own Logic App proxy into their Azure subscription and sign in its connections.

The same steps as scripts/deploy-proxy.ps1, without the Azure CLI:
1. Sign in to Azure in the browser (MSAL, as the Azure CLI does, with its public client ID) for Azure Resource Manager.
2. Create the resource group and deploy infra/logicapp/azuredeploy.json (the Logic App and its API connections).
3. Sign in each connection: Azure gives a consent link; the person signs in as themselves and is sent back to WorkStation
   with a code, which confirms the connection. If that fails, the portal's "Edit API connection" page does the same.
4. Read the trigger's callback URL: that's the proxy URL, saved encrypted (``appconfig``).

Everything here is one person's, in the open window of the app, so state is kept in memory.
"""

import json
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

AZURE_CLI_APP = "04b07795-8ddb-461a-bbee-02f9e1bf7b46"
ARM = "https://management.azure.com"
SCOPES = [f"{ARM}/user_impersonation"]
TEMPLATE = Path(__file__).resolve().parent.parent / "infra" / "logicapp" / "azuredeploy.json"
WORKFLOW = "WorkStation-proxy"
OLD_WORKFLOWS = ("StationAtWork-proxy",)  # proxies created before the rename (0.6.0) keep their name
DEPLOYMENT = "workstation-proxy"
TRIGGER = "When_an_HTTP_request_is_received"

LABELS = {
    "a365outlookmailmcp": "Outlook mail",
    "a365outlookcalendarmcp": "Outlook calendar",
    "a365teamsmcp": "Teams",
    "a365memcp": "Your profile",
    "a365copilotchatmcp": "Microsoft 365 Copilot",
    "workiqonedrive": "OneDrive",
    "workiqsharepoint": "SharePoint",
    "a365wordmcp": "Word",
    "powerplatformadminv2": "Power Platform",
    "planner": "Planner",
    "todo": "To Do",
    "yammer": "Viva Engage",
    "onenote": "OneNote",
    "office365users": "Office 365 Users (directory)",
}

_lock = threading.Lock()
state: dict = {"signin": "none", "account": None, "error": None, "deploy": "none", "deploy_error": None}
_app = None
_cache = None
CACHE_KEY = "azure.token_cache"  # the sign-in, kept (encrypted) so it survives a restart; Azure usage needs it later


class SetupError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status  # Azure's HTTP status, when it answered


def _background(fn, name: str) -> None:
    threading.Thread(target=fn, name=name, daemon=True).start()


# ---------------------------------------------------------------- sign-in


def _load_cache():
    import msal

    from .db import SessionLocal
    from .secret import unprotect
    from .state import get_state

    cache = msal.SerializableTokenCache()
    try:
        with SessionLocal() as s:
            saved = get_state(s, CACHE_KEY)
        if saved:
            cache.deserialize(unprotect(saved))
    except Exception as e:  # noqa: BLE001 - a missing or unreadable cache just means signing in again
        log.info("no saved Azure sign-in: %s", e)
    return cache


_cache_lock = threading.Lock()


def _save_cache() -> None:
    with _cache_lock:  # directories are asked in parallel, each may refresh a token
        if _cache is None or not _cache.has_state_changed:
            return
        from .db import SessionLocal
        from .secret import protect
        from .state import set_state

        try:
            with SessionLocal() as s:
                set_state(s, CACHE_KEY, protect(_cache.serialize()))
                s.commit()
            _cache.has_state_changed = False
        except Exception as e:  # noqa: BLE001
            log.warning("couldn't save the Azure sign-in: %s", e)


def _msal():
    global _app, _cache
    if _app is None:
        import msal

        _cache = _load_cache()
        _app = msal.PublicClientApplication(AZURE_CLI_APP, authority="https://login.microsoftonline.com/organizations", token_cache=_cache)
    return _app


def signed_in() -> bool:
    return bool(_msal().get_accounts())


_tenant_apps: dict = {}


def _tenant_app(tenant: str):
    """A client for one tenant, sharing the sign-in (token cache) with the main one."""
    _msal()
    with _cache_lock:
        if tenant not in _tenant_apps:
            import msal

            _tenant_apps[tenant] = msal.PublicClientApplication(
                AZURE_CLI_APP, authority=f"https://login.microsoftonline.com/{tenant}", token_cache=_cache)
        return _tenant_apps[tenant]


def start_signin() -> dict:
    """Opens the browser to sign in to Azure; returns at once (``state["signin"]`` says how it went)."""
    with _lock:
        if state["signin"] == "pending":
            return public_state()
        state.update(signin="pending", error=None)

    def run() -> None:
        try:
            r = _msal().acquire_token_interactive(SCOPES, prompt="select_account", timeout=300)
            if "access_token" not in r:
                raise SetupError(r.get("error_description") or r.get("error") or "sign-in didn't complete")
            c = r.get("id_token_claims") or {}
            _save_cache()
            with _subs_lock:
                _subs.update(status="idle", at=0.0)  # perhaps another account: list its subscriptions afresh
            state.update(signin="done", expired=False, expired_why=None, account={
                "name": c.get("name"), "username": c.get("preferred_username"), "oid": c.get("oid"), "tid": c.get("tid"),
            })
        except Exception as e:  # noqa: BLE001 - shown in the wizard
            log.warning("Azure sign-in failed: %s", e)
            state.update(signin="error", error=str(e)[:500])

    _background(run, "azure-signin")
    return public_state()


def token(tenant: str | None = None) -> str:
    """A token for Azure Resource Manager in the home tenant, or in ``tenant`` (a subscription can live in another
    tenant the account is a guest in; the same sign-in gets a token for it without asking again)."""
    app = _msal()
    accounts = app.get_accounts()
    if tenant and accounts:
        app = _tenant_app(tenant)
        accounts = app.get_accounts(username=accounts[0].get("username")) or accounts
    r = app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
    _save_cache()
    if not r or "access_token" not in r:
        if tenant and accounts:
            # Still signed in; that directory just wants its own sign-in (MFA or a conditional access policy).
            raise SetupError("That directory needs you to sign in to it separately.")
        why = expiry_reason(r)
        desc = ((r or {}).get("error_description") or "").splitlines()
        log.warning("Azure sign-in no longer works: %s %s", (r or {}).get("error") or "no saved account", (desc or [""])[0][:300])
        state.update(signin="none", expired=True, expired_why=why)  # the saved sign-in no longer works: don't restore it
        raise SetupError("Signed out of Azure; sign in again.")
    return r["access_token"]


# Why a saved sign-in stopped refreshing, from Microsoft Entra's error codes, in words for the person.
EXPIRY = {
    "AADSTS70043": "your organisation asks you to sign in to Azure again every so often",
    "AADSTS700082": "it hadn't been used for 90 days",
    "AADSTS50173": "your password changed or the sign-in was revoked",
    "AADSTS50133": "your password changed or the sign-in was revoked",
    "AADSTS50076": "Azure wants you to confirm it's you again",
    "AADSTS50079": "Azure wants you to confirm it's you again",
    "AADSTS50158": "Azure wants you to confirm it's you again",
    "AADSTS53003": "your organisation's sign-in rules blocked it",
}


def expiry_reason(r: dict | None) -> str | None:
    """Why the saved sign-in no longer works, in words (``EXPIRY``), or None when Entra didn't say."""
    if not r:
        return None
    text = f"{r.get('error_description') or ''} {' '.join(str(c) for c in r.get('error_codes') or [])}"
    for code, why in EXPIRY.items():
        if code in text or code.removeprefix("AADSTS") in text.split():
            return why
    return None


def _restore_signin() -> None:
    """After a restart: the sign-in is still in the saved token cache, so setup carries on instead of asking again."""
    if state["signin"] != "none" or state.get("expired"):
        return
    try:
        accounts = _msal().get_accounts()
    except Exception as e:  # noqa: BLE001 - no usable cache just means signing in
        log.info("no saved Azure sign-in: %s", e)
        return
    if accounts:
        a = accounts[0]
        state.update(signin="done", account={"name": None, "username": a.get("username"), "oid": a.get("local_account_id"),
                                             "tid": a.get("realm")})


def public_state() -> dict:
    with _lock:
        _restore_signin()
    return {k: state[k] for k in ("signin", "account", "error", "deploy", "deploy_error")}


# ---------------------------------------------------------------- Azure Resource Manager


def _http() -> httpx.Client:
    return httpx.Client(timeout=ARM_TIMEOUT)


ARM_TIMEOUT = 45
SLOW = 10  # seconds: an Azure call slower than this is logged


_sub_tenant: dict[str, str] = {}  # subscription ID -> the tenant it lives in, filled by subscriptions()


def _tenant_for(path: str, tenant: str | None) -> str | None:
    if tenant:
        return tenant
    parts = path.split("/")
    if len(parts) > 2 and parts[1].lower() == "subscriptions" and parts[2]:
        sub = parts[2].lower()
        if sub not in _sub_tenant:
            try:
                subscriptions()
            except SetupError:
                pass
        return _sub_tenant.get(sub)
    return None


def arm(method: str, path: str, api: str, body: dict | None = None, tenant: str | None = None) -> dict:
    """One Azure Resource Manager call. Every failure, including Azure not answering, is a SetupError (and logged), so
    the setup can say what went wrong instead of failing silently."""
    tid = _tenant_for(path, tenant)
    what = f"{method} {path.rsplit('/providers/', 1)[-1]}"
    started = time.monotonic()
    try:
        with _http() as http:
            r = http.request(method, f"{ARM}{path}", params={"api-version": api}, json=body,
                             headers={"Authorization": f"Bearer {token(tid)}"})
    except httpx.HTTPError as e:
        log.warning("Azure didn't answer %s after %.0fs: %s", what, time.monotonic() - started, e.__class__.__name__)
        raise SetupError(f"Azure didn't answer in time ({e.__class__.__name__}). Try again in a minute.") from e
    took = time.monotonic() - started
    if took > SLOW:
        log.warning("Azure took %.0fs for %s", took, what)
    if r.status_code >= 400:
        try:
            err = r.json().get("error") or {}
            msg = err.get("message") or r.text
        except ValueError:
            msg = r.text
        log.warning("Azure said %s to %s: %s", r.status_code, what, msg[:300])
        if r.status_code == 429:
            raise SetupError("Azure is limiting how often WorkStation can ask (too many requests). Wait a minute and try again.", 429)
        raise SetupError(f"Azure said {r.status_code}: {msg[:400]}", r.status_code)
    return r.json() if r.content else {}


# ---------------------------------------------------------------- regions (GH#38)

LOCATIONS_API = "2022-12-01"
# What the proxy needs in its region: the Logic App, and the API connections it calls Microsoft 365 through.
PROXY_NEEDS = (("Microsoft.Logic", "workflows"), ("Microsoft.Web", "connections"))


def locations(sub: str) -> dict[str, dict]:
    """The physical regions this subscription can see, by name ("australiaeast"): displayName and metadata (latitude,
    longitude, geography, geographyGroup), as Azure lists them, so new regions need no release."""
    return {p["name"]: p for p in arm("GET", f"/subscriptions/{sub}/locations", LOCATIONS_API).get("value") or []
            if p.get("name") and (p.get("metadata") or {}).get("regionType") == "Physical"}


def offered(sub: str, namespace: str, resource_type: str) -> set[str] | None:
    """The regions a resource type is offered in for this subscription, or None if Azure doesn't say. Azure lists them
    by display name ("Australia East"), which is the region's name with the spaces taken out."""
    types = arm("GET", f"/subscriptions/{sub}/providers/{namespace}", "2021-04-01").get("resourceTypes") or []
    t = next((t for t in types if (t.get("resourceType") or "").lower() == resource_type.lower()), None)
    return None if t is None else {loc.replace(" ", "").lower() for loc in t.get("locations") or []} - {"global"}


def label(places: dict[str, dict], name: str) -> str:
    return (places.get(name) or {}).get("displayName") or name


def nearest(names, places: dict[str, dict], near: str | None) -> list[str]:
    """``names`` nearest ``near`` first: itself, then the same geography (data stays in the country where it can),
    then by distance. Regions without coordinates go last, alphabetically."""
    def md(name: str) -> dict:
        return (places.get(name) or {}).get("metadata") or {}

    def coords(name: str) -> tuple[float, float] | None:
        try:
            return math.radians(float(md(name)["latitude"])), math.radians(float(md(name)["longitude"]))
        except (KeyError, TypeError, ValueError):
            return None

    here, country = (coords(near), md(near).get("geography")) if near else (None, None)

    def km(name: str) -> float:
        there = coords(name)
        if not (here and there):
            return math.inf
        (a, b), (c, d) = here, there
        h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
        return 12742 * math.asin(math.sqrt(min(1.0, h)))

    return sorted(names, key=lambda n: (n != near, bool(country) and md(n).get("geography") != country, km(n), n))


def proxy_regions(sub: str, near: str | None = None) -> dict:
    """The regions this subscription can put the proxy in (everything in ``PROXY_NEEDS`` is offered there), grouped as
    Azure groups them, and the one to suggest: ``near`` (from the computer's time zone) or the nearest to it."""
    places = locations(sub)
    names = set(places)
    for namespace, resource_type in PROXY_NEEDS:
        can = offered(sub, namespace, resource_type)
        if can is not None:
            names &= can
    out = sorted(({"name": n, "label": label(places, n), "group": (places[n].get("metadata") or {}).get("geographyGroup") or "Other"}
                  for n in names), key=lambda r: (r["group"], r["label"]))
    return {"regions": out, "suggested": next(iter(nearest(names, places, near)), None)}

SUBS_FRESH = 600  # seconds a subscription list is reused for
_subs_lock = threading.Lock()
_subs: dict = {"status": "idle", "checked": 0, "total": 0, "skipped": [], "subscriptions": None, "error": None, "at": 0.0}


def _list_subscriptions(progress=None) -> list[dict]:
    """Enabled subscriptions in every tenant (directory) the account can reach, not only its home tenant. Each
    directory is asked at the same time; ``progress(checked, total, skipped)`` reports as they answer."""
    tenants: list[tuple[str | None, str]] = []
    try:
        tenants = [(t["tenantId"], t.get("displayName") or t.get("defaultDomain") or t["tenantId"])
                   for t in arm("GET", "/tenants", "2022-12-01").get("value", []) if t.get("tenantId")]
    except SetupError as e:
        log.info("couldn't list tenants: %s", e)
    tenants = tenants or [(None, "your directory")]
    skipped: list[str] = []
    found: list[dict] = []
    if progress:
        progress(0, len(tenants), skipped)

    def one(tid):
        return arm("GET", "/subscriptions", "2022-12-01", tenant=tid).get("value", [])

    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {pool.submit(one, tid): name for tid, name in tenants}
        for n, f in enumerate(as_completed(futures), 1):
            try:
                found += f.result()
            except SetupError as e:  # e.g. that directory wants its own MFA sign-in; skip it
                log.info("no subscriptions from %s: %s", futures[f], e)
                skipped.append(futures[f])
            if progress:
                progress(n, len(tenants), sorted(skipped))
    out: dict[str, dict] = {}
    for x in found:
        if x.get("state") == "Enabled" and x["subscriptionId"] not in out:
            out[x["subscriptionId"]] = {"id": x["subscriptionId"], "name": x.get("displayName"), "tenant": x.get("tenantId")}
            _sub_tenant[x["subscriptionId"].lower()] = x.get("tenantId")
    return sorted(out.values(), key=lambda s: (s["name"] or "").lower())


def _fresh() -> bool:
    return _subs["status"] == "done" and time.monotonic() - _subs["at"] < SUBS_FRESH


def _run_subscriptions() -> None:
    def progress(checked, total, skipped):
        with _subs_lock:
            _subs.update(checked=checked, total=total, skipped=skipped)

    try:
        subs = _list_subscriptions(progress)
        with _subs_lock:
            _subs.update(status="done", subscriptions=subs, at=time.monotonic())
    except Exception as e:  # noqa: BLE001 - shown where the list is asked for
        log.warning("couldn't list subscriptions: %s", e)
        with _subs_lock:
            _subs.update(status="error", error=str(e)[:400])


def subscriptions_status() -> dict:
    """The subscription list, listed in the background: while it runs, how many directories have answered."""
    with _subs_lock:
        start = not _fresh() and _subs["status"] != "running"
        if start:
            _subs.update(status="running", checked=0, total=0, skipped=[], error=None)
    if start:
        _background(_run_subscriptions, "azure-subscriptions")
    with _subs_lock:
        return {k: _subs[k] for k in ("status", "checked", "total", "skipped", "subscriptions", "error")}


def subscriptions() -> list[dict]:
    """The subscription list now (reusing a recent one)."""
    with _subs_lock:
        if _fresh():
            return list(_subs["subscriptions"])
    subs = _list_subscriptions()
    with _subs_lock:
        _subs.update(status="done", subscriptions=subs, at=time.monotonic(), checked=0, total=0, skipped=[], error=None)
    return subs


def _rg(sub: str, rg: str) -> str:
    return f"/subscriptions/{sub}/resourceGroups/{rg}"


def template() -> dict:
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def connection_names() -> list[str]:
    return [r["name"] for r in template()["resources"] if r["type"] == "Microsoft.Web/connections"]


def workflow(sub: str, rg: str) -> str:
    """The proxy's name in this resource group: one made before the rename keeps its old name (setup run again over it
    updates it in place rather than adding a second Logic App)."""
    for name in OLD_WORKFLOWS:
        try:
            arm("GET", f"{_rg(sub, rg)}/providers/Microsoft.Logic/workflows/{name}", "2019-05-01")
            return name
        except SetupError as e:
            if e.status != 404:
                raise
    return WORKFLOW


def start_deploy(sub: str, rg: str, location: str) -> dict:
    """Creates the resource group and deploys the proxy, in the background (``state["deploy"]``)."""
    with _lock:
        if state["deploy"] == "running":
            return public_state()
        state.update(deploy="running", deploy_error=None)

    def run() -> None:
        try:
            arm("PUT", _rg(sub, rg), "2021-04-01", {"location": location})
            arm("PUT", f"{_rg(sub, rg)}/providers/Microsoft.Resources/deployments/{DEPLOYMENT}", "2021-04-01", {
                "properties": {"mode": "Incremental", "template": template(),
                               "parameters": {"workflowName": {"value": workflow(sub, rg)}, "location": {"value": location}}},
            })
            for _ in range(120):
                d = arm("GET", f"{_rg(sub, rg)}/providers/Microsoft.Resources/deployments/{DEPLOYMENT}", "2021-04-01")
                st = (d.get("properties") or {}).get("provisioningState")
                if st == "Succeeded":
                    state.update(deploy="done")
                    return
                if st in ("Failed", "Canceled"):
                    err = ((d.get("properties") or {}).get("error") or {})
                    detail = "; ".join(x.get("message", "") for x in err.get("details") or []) or err.get("message")
                    raise SetupError(f"The deployment {st.lower()}: {detail or 'no detail'}")
                time.sleep(5)
            raise SetupError("The deployment is taking longer than 10 minutes; check it in the Azure portal.")
        except Exception as e:  # noqa: BLE001
            log.warning("proxy deployment failed: %s", e)
            state.update(deploy="error", deploy_error=str(e)[:600])

    _background(run, "azure-deploy")
    return public_state()


def _status_of(properties: dict) -> str:
    return properties.get("overallStatus") or ((properties.get("statuses") or [{}])[0].get("status")) or "Unknown"


def connection_status(sub: str, rg: str, name: str) -> str:
    """One connection's status. Only "not found" counts as missing; anything else Azure says is logged (by ``arm``)."""
    try:
        p = arm("GET", f"{_rg(sub, rg)}/providers/Microsoft.Web/connections/{name}", "2016-06-01").get("properties") or {}
    except SetupError as e:
        return "Missing" if e.status == 404 else "Unknown"
    return _status_of(p)


SIGNIN_WAIT = 8.0  # seconds to wait for Azure to show a connection as signed in


def connected_after_signin(sub: str, rg: str, name: str, wait: float | None = None) -> bool:
    """Whether the connection is signed in. Some connectors (the Agent 365 ones) finish the sign-in themselves and send
    the browser back without a code, and Azure can take a few seconds to show it, so this waits a little."""
    deadline = time.monotonic() + (SIGNIN_WAIT if wait is None else wait)
    while True:
        if connection_status(sub, rg, name) == "Connected":
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(2)


def connections(sub: str, rg: str) -> list[dict]:
    """Every connection's status, from one Azure call (the setup asks every few seconds while it's open; one call per
    connection each time piled up and slowed Azure down until Connect stopped answering). Raises SetupError."""
    found = {c.get("name"): _status_of(c.get("properties") or {})
             for c in arm("GET", f"{_rg(sub, rg)}/providers/Microsoft.Web/connections", "2016-06-01").get("value") or []}
    out = []
    for n in connection_names():
        status = found.get(n, "Missing")
        out.append({"name": n, "label": LABELS.get(n, n), "status": status, "connected": status == "Connected",
                    "portal": f"https://portal.azure.com/#resource{_rg(sub, rg)}/providers/Microsoft.Web/connections/{n}/edit"})
    return out


def consent_link(sub: str, rg: str, name: str, redirect: str) -> str:
    acct = state.get("account") or {}
    r = arm("POST", f"{_rg(sub, rg)}/providers/Microsoft.Web/connections/{name}/listConsentLinks", "2016-06-01", {
        "parameters": [{"parameterName": "token", "redirectUrl": redirect, "objectId": acct.get("oid"), "tenantId": acct.get("tid")}],
    })
    links = r.get("value") or []
    if not links or not links[0].get("link"):
        raise SetupError("Azure didn't give a sign-in link for this connection.")
    return links[0]["link"]


def confirm(sub: str, rg: str, name: str, code: str) -> None:
    acct = state.get("account") or {}
    arm("POST", f"{_rg(sub, rg)}/providers/Microsoft.Web/connections/{name}/confirmConsentCode", "2016-06-01",
        {"objectId": acct.get("oid"), "tenantId": acct.get("tid"), "code": code})


def callback_url(sub: str, rg: str) -> str:
    r = arm("POST", f"{_rg(sub, rg)}/providers/Microsoft.Logic/workflows/{workflow(sub, rg)}/triggers/{TRIGGER}/listCallbackUrl", "2019-05-01")
    if not r.get("value"):
        raise SetupError("Azure didn't return the proxy's URL.")
    return r["value"]


def busy() -> bool:
    return state["signin"] == "pending" or state["deploy"] == "running" or _subs["status"] == "running"


def clear_local_signin() -> None:
    """Restoring replaced the token cache. Forget the accounts still held by MSAL too."""
    global _app, _cache
    with _lock, _cache_lock, _subs_lock:
        _app = _cache = None
        _tenant_apps.clear()
        _sub_tenant.clear()
        _subs.update(status="idle", checked=0, total=0, skipped=[], subscriptions=None, error=None, at=0.0)
        state.clear()
        state.update(signin="none", account=None, error=None, deploy="none", deploy_error=None)
