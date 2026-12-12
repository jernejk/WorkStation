"""First-run setup: the proxy URL, GitHub token and Edge profiles in Settings, and deploying the proxy into Azure."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.setup import edge_profiles
from saw import appconfig, secret
from saw import setup_azure as az
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.state import get_state

REAL_TOKEN = az.token  # before the fixture swaps it for a fake

PROXY = "https://prod-01.australiaeast.logic.azure.com:443/workflows/abc/triggers/manual/paths/invoke?api-version=2016-10-01&sig=SECRETSIG"
SUB, RG = "11111111-2222-3333-4444-555555555555", "WorkStation"


@pytest.fixture()
def c(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(appconfig, "ENV", {"proxy_url": "", "github_token": "", "browser_profiles": [],
                                           "work_start_hour": 8, "work_end_hour": 18, "work_days": [0, 1, 2, 3, 4],
                                           "english": "Australian English", "auto_update": True, "done_check": "balanced",
                                           "email_drafts": False, "teams_post": False, "telemetry": True,
                                           "collect_interval_minutes": 15, "schedule_suggested_dates": True,
                                           "schedule_time_estimates": True, "schedule_reminder_notifications": True,
                                           "schedule_reminder_time": "09:00", "schedule_calendar_blocks": False,
                                           "schedule_other_availability": True, "schedule_block_title_detail": False,
                                           "schedule_block_details": False, "schedule_block_minutes": 30,
                                           "schedule_block_horizon_days": 14})
    for f in appconfig.FIELDS:
        monkeypatch.setattr(settings, f, appconfig.ENV[f])
    monkeypatch.setattr(az, "state", {"signin": "done", "account": {"oid": "me-oid", "tid": "t-id", "name": "Pat"},
                                      "error": None, "deploy": "none", "deploy_error": None})
    monkeypatch.setattr(az, "token", lambda tenant=None: "ARM-TOKEN")
    return TestClient(app)


def test_setup_is_needed_until_there_is_a_proxy(c):
    assert c.get("/api/setup").json()["needed"] is True
    out = c.put("/api/settings/app", json={"proxy_url": PROXY}).json()
    assert out["proxy_set"] and out["proxy_host"] == "prod-01.australiaeast.logic.azure.com:443"
    assert "SECRETSIG" not in json.dumps(out) and settings.proxy_url == PROXY
    assert c.get("/api/setup").json()["needed"] is False and c.get("/api/status").json()["proxy_configured"] is True


def test_secrets_are_stored_protected_and_can_be_cleared_or_reset(c):
    c.put("/api/settings/app", json={"proxy_url": PROXY, "github_token": "github_pat_abcdefgh1234"})
    with SessionLocal() as s:
        stored = get_state(s, appconfig.KEY)
    for field in ("proxy_url", "github_token"):
        assert secret.unprotect(stored[field]) == getattr(settings, field)
        assert stored[field].startswith(secret.DPAPI if secret.encrypted() else secret.PLAIN)
    if secret.encrypted():
        assert "SECRETSIG" not in json.dumps(stored) and "abcdefgh1234" not in json.dumps(stored)
    assert c.get("/api/settings/app").json()["github_token_hint"] == "…1234"
    assert c.put("/api/settings/app", json={"github_token": ""}).json()["github_token_set"] is False
    out = c.delete("/api/settings/app/proxy_url").json()
    assert out["sources"]["proxy_url"] == "env" and settings.proxy_url == ""


@pytest.mark.parametrize("bad", ["http://prod-01.logic.azure.com/x", "https://evil.example.com/workflows/x", "not a url"])
def test_only_a_logic_app_url_is_accepted(c, bad):
    assert c.put("/api/settings/app", json={"proxy_url": bad}).status_code == 400 and settings.proxy_url == ""


def test_edge_profiles_are_cleaned(c):
    out = c.put("/api/settings/app", json={"browser_profiles": ["Default", "Default", "..\\x", "Profile 1", " "]}).json()
    assert out["browser_profiles"] == ["Default", "Profile 1"] and settings.browser_profiles == ["Default", "Profile 1"]


def test_working_hours_are_saved_checked_and_reset(c):
    assert c.get("/api/settings/app").json()["work_hours"] == {"start": 8, "end": 18, "days": [0, 1, 2, 3, 4]}
    # A Sunday-to-Thursday week, 7 to 3: saved, and in use straight away.
    out = c.put("/api/settings/app", json={"work_start_hour": 7, "work_end_hour": 15, "work_days": [3, 6, 0, 1, 2, 2]}).json()
    assert out["work_hours"] == {"start": 7, "end": 15, "days": [0, 1, 2, 3, 6]}
    assert (settings.work_start_hour, settings.work_end_hour, settings.work_days) == (7, 15, [0, 1, 2, 3, 6])
    # Only the end changes; the rest is kept.
    assert c.put("/api/settings/app", json={"work_end_hour": 17}).json()["work_hours"]["end"] == 17
    out = c.put("/api/settings/app", json={"work_start_hour": 8.5, "work_end_hour": 17}).json()  # half hours (#117)
    assert out["work_hours"]["start"] == 8.5 and settings.work_start_hour == 8.5
    c.put("/api/settings/app", json={"work_start_hour": 7})
    for bad in ({"work_start_hour": 17, "work_end_hour": 9}, {"work_end_hour": 25}, {"work_days": []}, {"work_days": [7]},
                {"work_start_hour": 8.25}):
        assert c.put("/api/settings/app", json=bad).status_code == 400
    assert settings.work_end_hour == 17
    for f in ("work_start_hour", "work_end_hour", "work_days"):
        c.delete(f"/api/settings/app/{f}")
    assert (settings.work_start_hour, settings.work_end_hour, settings.work_days) == (8, 18, [0, 1, 2, 3, 4])


def test_the_ai_writes_in_the_english_chosen(c):
    out = c.get("/api/settings/app").json()
    assert out["english"] == "Australian English" and "British English" in out["english_options"]
    assert c.put("/api/settings/app", json={"english": "British English"}).json()["english"] == "British English"
    assert settings.english == "British English"
    assert c.put("/api/settings/app", json={"english": "Klingon"}).status_code == 400
    c.delete("/api/settings/app/english")
    assert settings.english == "Australian English"


def test_edge_profiles_come_from_local_state(tmp_path):
    (tmp_path / "Local State").write_text(json.dumps({"profile": {"info_cache": {
        "Profile 2": {"name": "Personal", "user_name": "me@outlook.com"},
        "Default": {"name": "Work", "user_name": "me@strantheavy.example"},
        "Profile 9": {"name": "Gone"},
    }}}), encoding="utf-8")
    for d in ("Default", "Profile 2"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "History").write_bytes(b"")
    assert edge_profiles(tmp_path) == [{"dir": "Default", "name": "Work", "user": "me@strantheavy.example"},
                                       {"dir": "Profile 2", "name": "Personal", "user": "me@outlook.com"}]
    assert edge_profiles(tmp_path / "missing") == []


class FakeAzure:
    """Just enough Azure Resource Manager for the setup: a deployment, connections, consent and the trigger URL."""

    def __init__(self):
        self.calls = []
        self.connected: set[str] = set()
        self.tenants: list[dict] = []
        self.workflows: set[str] = set()  # Logic Apps already in the resource group

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization"] == "Bearer ARM-TOKEN"
        path, body = req.url.path, json.loads(req.content) if req.content else None
        self.calls.append((req.method, path, body))
        if path == "/tenants":
            return httpx.Response(200, json={"value": self.tenants})
        if path == "/subscriptions":
            return httpx.Response(200, json={"value": [{"subscriptionId": SUB, "displayName": "VS", "tenantId": "t", "state": "Enabled"},
                                                       {"subscriptionId": "old", "state": "Disabled"}]})
        if "/deployments/" in path:
            return httpx.Response(200, json={"properties": {"provisioningState": "Succeeded"}})
        if path.endswith("/listConsentLinks"):
            return httpx.Response(200, json={"value": [{"link": "https://consent.azure-apim.net/login?x=1"}]})
        if path.endswith("/confirmConsentCode"):
            if body.get("code") == "USED":
                return httpx.Response(400, json={"error": {"message": "The code has already been redeemed."}})
            self.connected.add(path.split("/")[-2])
            return httpx.Response(200, json={})
        if path.endswith("/providers/Microsoft.Web/connections"):
            return httpx.Response(200, json={"value": [
                {"name": n, "properties": {"overallStatus": "Connected" if n in self.connected else "Error"}} for n in az.connection_names()]})
        if "/connections/" in path:
            name = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"properties": {"overallStatus": "Connected" if name in self.connected else "Error"}})
        if req.method == "GET" and "/providers/Microsoft.Logic/workflows/" in path and path.count("/") == 8:
            name = path.rsplit("/", 1)[-1]
            if name not in self.workflows:
                return httpx.Response(404, json={"error": {"code": "ResourceNotFound", "message": f"{name} not found"}})
            return httpx.Response(200, json={"name": name})
        if path.endswith("/listCallbackUrl"):
            return httpx.Response(200, json={"value": PROXY})
        return httpx.Response(200, json={})


@pytest.fixture()
def azure(monkeypatch):
    fake = FakeAzure()
    real = httpx.Client
    monkeypatch.setattr(az, "_http", lambda: real(transport=httpx.MockTransport(fake), timeout=5))
    monkeypatch.setattr(az, "_background", lambda fn, name: fn())  # run the background work inline
    monkeypatch.setattr(az, "_subs", {**az._subs, "status": "idle", "at": 0.0})
    return fake


def test_a_proxy_from_before_the_rename_keeps_its_name(c, azure):
    azure.workflows.add("StationAtWork-proxy")
    out = c.post("/api/setup/deploy", json={"subscription": SUB, "resource_group": RG, "location": "australiaeast"}).json()
    assert out["deploy"] == "done"
    dep = next(b for m, p, b in azure.calls if m == "PUT" and "/deployments/" in p)
    assert dep["properties"]["parameters"]["workflowName"]["value"] == "StationAtWork-proxy"  # updated in place, not a second one
    assert az.workflow(SUB, RG) == "StationAtWork-proxy"


def test_the_whole_setup(c, azure):
    subs = c.get("/api/setup/azure/subscriptions").json()
    assert subs["status"] == "done" and subs["subscriptions"] == [{"id": SUB, "name": "VS", "tenant": "t"}]
    assert subs["checked"] == subs["total"] == 1 and subs["skipped"] == []
    assert c.get("/api/setup/connections").status_code == 400  # nothing deployed yet

    out = c.post("/api/setup/deploy", json={"subscription": SUB, "resource_group": RG, "location": "australiaeast"}).json()
    assert out["deploy"] == "done"
    dep = next(b for m, p, b in azure.calls if m == "PUT" and "/deployments/" in p)
    assert dep["properties"]["parameters"]["workflowName"]["value"] == az.WORKFLOW
    assert dep["properties"]["template"]["resources"]  # the bundled template

    conns = c.get("/api/setup/connections").json()["connections"]
    assert {x["name"] for x in conns} == set(az.connection_names()) and not any(x["connected"] for x in conns)
    assert next(x for x in conns if x["name"] == "a365teamsmcp")["label"] == "Teams"

    link = c.post("/api/setup/connections/a365teamsmcp/consent").json()["link"]
    assert link.startswith("https://consent.azure-apim.net/")
    ask = next(b for m, p, b in azure.calls if p.endswith("/listConsentLinks"))["parameters"][0]
    assert ask["redirectUrl"] == "http://testserver/api/setup/consent/a365teamsmcp" and ask["objectId"] == "me-oid"

    page = c.get("/api/setup/consent/a365teamsmcp", params={"code": "CODE123"})
    assert "Teams is connected" in page.text
    assert next(b for m, p, b in azure.calls if p.endswith("/confirmConsentCode")) == {"objectId": "me-oid", "tenantId": "t-id", "code": "CODE123"}
    assert next(x for x in c.get("/api/setup/connections").json()["connections"] if x["name"] == "a365teamsmcp")["connected"]

    assert "wasn&#x27;t connected" in c.get("/api/setup/consent/a365teamsmcp", params={"error": "access_denied"}).text
    assert c.post("/api/setup/connections/nope/consent").status_code == 404

    # The Agent 365 connectors finish the sign-in themselves and come back without a code: connected all the same.
    azure.connected.add("a365outlookmailmcp")
    assert "Outlook mail is connected" in c.get("/api/setup/consent/a365outlookmailmcp").text
    # The same sign-in coming back twice: the second code fails, but the connection is already signed in.
    assert "Teams is connected" in c.get("/api/setup/consent/a365teamsmcp", params={"code": "USED"}).text

    out = c.post("/api/setup/finish").json()
    assert out["proxy_set"] and settings.proxy_url == PROXY and "SECRETSIG" not in json.dumps(out)


def test_a_cancelled_sign_in_says_so(c, monkeypatch, azure):
    monkeypatch.setattr(az, "SIGNIN_WAIT", 0)
    c.post("/api/setup/deploy", json={"subscription": SUB})
    assert "wasn&#x27;t connected" in c.get("/api/setup/consent/a365memcp").text


def test_subscriptions_from_every_directory_skip_one_that_wants_its_own_sign_in(c, monkeypatch, azure):
    azure.tenants = [{"tenantId": "home", "displayName": "Strant Heavy"}, {"tenantId": "guest", "displayName": "Contoso"}]

    def token(tenant=None):
        if tenant == "guest":
            raise az.SetupError("That directory needs you to sign in to it separately.")
        return "ARM-TOKEN"

    monkeypatch.setattr(az, "token", token)
    out = c.get("/api/setup/azure/subscriptions").json()
    assert out["status"] == "done" and out["checked"] == out["total"] == 2 and out["skipped"] == ["Contoso"]
    assert [x["id"] for x in out["subscriptions"]] == [SUB]
    assert az.state["signin"] == "done"  # still signed in
    assert c.get("/api/setup/azure/subscriptions").json()["subscriptions"] == out["subscriptions"]  # reused, not asked again
    assert sum(1 for m, p, b in azure.calls if p == "/tenants") == 1


def test_a_failed_deployment_says_why(c, monkeypatch, azure):
    def failing(req):
        if "/deployments/" in req.url.path and req.method == "GET":
            return httpx.Response(200, json={"properties": {"provisioningState": "Failed", "error": {
                "details": [{"message": "The subscription is not registered to use namespace 'Microsoft.Logic'."}]}}})
        return azure(req)

    real = httpx.Client
    monkeypatch.setattr(az, "_http", lambda: real(transport=httpx.MockTransport(failing), timeout=5))
    out = c.post("/api/setup/deploy", json={"subscription": SUB}).json()
    assert out["deploy"] == "error" and "Microsoft.Logic" in out["deploy_error"]


def test_bad_resource_group_is_refused(c):
    assert c.post("/api/setup/deploy", json={"subscription": SUB, "resource_group": "a/b"}).status_code == 400


def test_connections_are_checked_with_one_call(c, azure):
    c.post("/api/setup/deploy", json={"subscription": SUB, "resource_group": RG})
    azure.calls.clear()
    conns = c.get("/api/setup/connections").json()["connections"]
    assert len(conns) == len(az.connection_names())
    gets = [p for m, p, b in azure.calls if m == "GET" and "/connections" in p]
    assert gets == [f"/subscriptions/{SUB}/resourceGroups/{RG}/providers/Microsoft.Web/connections"]


@pytest.mark.parametrize("fail,said", [
    (lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=req)), "didn't answer in time"),
    (lambda req: httpx.Response(429, json={"error": {"message": "Rate limit"}}), "too many requests"),
])
def test_azure_failing_is_said_not_hidden(c, monkeypatch, azure, fail, said):
    c.post("/api/setup/deploy", json={"subscription": SUB, "resource_group": RG})

    def handler(req):
        return fail(req) if req.url.path.endswith("/connections") else azure(req)

    real = httpx.Client
    monkeypatch.setattr(az, "_http", lambda: real(transport=httpx.MockTransport(handler), timeout=5))
    r = c.get("/api/setup/connections")
    assert r.status_code == 400 and said in r.json()["detail"]


def test_only_not_found_counts_as_missing(c, monkeypatch, azure):
    real = httpx.Client
    for status, want in ((404, "Missing"), (500, "Unknown"), (429, "Unknown")):
        monkeypatch.setattr(az, "_http", lambda s=status: real(transport=httpx.MockTransport(
            lambda req: httpx.Response(s, json={"error": {"message": "no"}})), timeout=5))
        assert az.connection_status(SUB, RG, "a365teamsmcp") == want


def test_secret_module_round_trip():
    assert secret.unprotect(secret.protect(PROXY)) == PROXY


class FakeMsal:
    def __init__(self, accounts):
        self.accounts = accounts

    def get_accounts(self, username=None):
        return self.accounts

    def acquire_token_silent(self, scopes, account):
        return None  # the saved sign-in has expired


def test_a_saved_sign_in_carries_on_after_a_restart(c, monkeypatch):
    monkeypatch.setattr(az, "state", {"signin": "none", "account": None, "error": None, "deploy": "none", "deploy_error": None})
    monkeypatch.setattr(az, "_msal", lambda: FakeMsal([{"username": "pat@contoso.com", "local_account_id": "me-oid", "realm": "t-id"}]))
    st = c.get("/api/setup").json()["azure"]
    assert st["signin"] == "done" and st["account"]["username"] == "pat@contoso.com" and st["account"]["oid"] == "me-oid"


def test_no_saved_sign_in_means_signing_in(c, monkeypatch):
    monkeypatch.setattr(az, "state", {"signin": "none", "account": None, "error": None, "deploy": "none", "deploy_error": None})
    monkeypatch.setattr(az, "_msal", lambda: FakeMsal([]))
    assert c.get("/api/setup").json()["azure"]["signin"] == "none"


def test_an_expired_sign_in_isnt_restored(c, monkeypatch):
    monkeypatch.setattr(az, "state", {"signin": "done", "account": None, "error": None, "deploy": "none", "deploy_error": None})
    monkeypatch.setattr(az, "_msal", lambda: FakeMsal([{"username": "pat@contoso.com", "local_account_id": "me-oid", "realm": "t-id"}]))
    monkeypatch.setattr(az, "_save_cache", lambda: None)
    with pytest.raises(az.SetupError, match="Signed out"):
        REAL_TOKEN()
    assert c.get("/api/setup").json()["azure"]["signin"] == "none"  # still in the cache, but it no longer works
