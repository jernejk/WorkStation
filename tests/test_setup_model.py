"""Setup creates the AI model (#109), against a fake Azure Resource Manager."""
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import llmconfig, setup_model as sm
from saw import setup_azure as az
from saw.db import Base, SessionLocal, engine
from saw.state import get_state, set_state

SUB, RG, LOC = "sub-1", "WorkStation", "australiaeast"
NS = "/providers/Microsoft.CognitiveServices"
VERSIONS = {"gpt-6.1-sol": "2026-09-29", "gpt-6.1-terra": "2026-10-26", "gpt-5-mini": "2025-08-07", "gpt-4.1-mini": "2025-04-14"}
FREE = {"gpt-6.1-sol": 0, "gpt-6.1-terra": 0, "gpt-5-mini": 500, "gpt-4.1-mini": 0}
TIER1 = {"gpt-6.1-sol": 250, "gpt-6.1-terra": 1000, "gpt-5-mini": 1000, "gpt-4.1-mini": 1000}
# Azure's regions, as GET /subscriptions/{id}/locations gives them (a Logical one too), and where Foundry and the
# proxy's Logic App and API connections are.
PLACES = [("australiaeast", "Australia East", -33.86, 151.2094, "Australia"), ("australiasoutheast", "Australia Southeast", -37.8136, 144.9631, "Australia"),
          ("southeastasia", "Southeast Asia", 1.283, 103.833, "Asia Pacific"), ("eastus", "East US", 37.3719, -79.8164, "United States"),
          ("canadacentral", "Canada Central", 43.653, -79.383, "Canada"), ("canadaeast", "Canada East", 46.817, -71.217, "Canada"),
          ("newzealandnorth", "New Zealand North", -36.8485, 174.7633, "New Zealand")]
GROUPS = {"Australia": "Asia Pacific", "Asia Pacific": "Asia Pacific", "New Zealand": "Asia Pacific", "United States": "US", "Canada": "Canada"}
FOUNDRY = ["Global", "Australia East", "Southeast Asia", "East US", "Canada East"]
LOGIC = ["Australia East", "Australia Southeast", "Southeast Asia", "East US", "Canada Central"]
CONNECTIONS = ["Australia East", "Australia Southeast", "East US", "Canada Central", "Canada East"]


class FakeArm:
    def __init__(self, limits=FREE, tier="Free Tier", registered=True):
        self.limits, self.tier, self.registered = dict(limits), tier, registered
        self.region_limits: dict[str, dict[str, int]] = {}  # other regions' quota; LOC's is self.limits
        self.used: dict[str, int] = {}
        self.calls: list[tuple[str, str, dict | None]] = []
        self.deleted_recently = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path, body = req.url.path, json.loads(req.content) if req.content else None
        self.calls.append((req.method, path, body))
        ok = lambda j=None: httpx.Response(200, json=j or {})  # noqa: E731
        if path == f"/subscriptions/{SUB}":
            return ok({"subscriptionPolicies": {"quotaId": "MSDN_2014-09-01"}})
        if path == f"/subscriptions/{SUB}{NS}":
            return ok({"registrationState": "Registered" if self.registered else "NotRegistered",
                       "resourceTypes": [{"resourceType": "accounts", "locations": FOUNDRY},
                                         {"resourceType": "locations/models", "locations": FOUNDRY}]})
        if path == f"/subscriptions/{SUB}/providers/Microsoft.Logic":
            return ok({"resourceTypes": [{"resourceType": "workflows", "locations": LOGIC}]})
        if path == f"/subscriptions/{SUB}/providers/Microsoft.Web":
            return ok({"resourceTypes": [{"resourceType": "sites", "locations": FOUNDRY}, {"resourceType": "connections", "locations": CONNECTIONS}]})
        if path == f"/subscriptions/{SUB}/locations":
            return ok({"value": [{"name": n, "displayName": d, "metadata": {"regionType": "Physical", "latitude": str(la), "longitude": str(lo),
                                                                            "geography": g, "geographyGroup": GROUPS[g]}}
                                 for n, d, la, lo, g in PLACES] + [{"name": "australia", "displayName": "Australia", "metadata": {"regionType": "Logical"}}]})
        if path.endswith(f"{NS}/register"):
            self.registered = True
            return ok()
        if path.endswith("/quotaTiers"):
            return ok({"value": [{"properties": {"currentTierName": self.tier, "tierUpgradePolicy": "OnceUpgradeIsAvailable"}}]})
        if (m := re.search(r"/locations/([^/]+)/(models|usages)$", path)):
            region, what = m.groups()
            if region not in {f.replace(" ", "").lower() for f in FOUNDRY}:
                return httpx.Response(400, json={"error": {"code": "NoRegisteredProviderFound", "message": f"No registered resource provider found for location '{region}' and API version '2024-10-01' for type 'locations/{what}'."}})
            if what == "models":
                return ok({"value": [{"kind": k, "model": {"name": n, "version": v, "isDefaultVersion": True, "skus": [{"name": "GlobalStandard"}]}}
                                     for n, v in VERSIONS.items() for k in ("OpenAI", "AIServices")]})
            limits = self.limits if region == LOC else self.region_limits.get(region, {n: 0 for n in FREE})
            return ok({"value": [{"name": {"value": f"OpenAI.GlobalStandard.{n}"}, "limit": lim, "currentValue": self.used.get(n, 0) if region == LOC else 0}
                                 for n, lim in limits.items()]})
        if "/accounts/" in path and path.endswith("/listKeys"):
            return ok({"key1": "THE-KEY", "key2": "OTHER"})
        if "/accounts/" in path and req.method == "PUT" and "/deployments/" not in path:
            if self.deleted_recently and not body["properties"].get("restore"):
                return httpx.Response(409, json={"error": {"code": "FlagMustBeSetForRestore", "message": "An existing resource with ID ... has been soft-deleted. To restore the resource, you must specify 'restore' to be 'true' in the property."}})
            return httpx.Response(201, json={})
        if "/deployments/" in path and req.method == "PUT":
            self.used[body["properties"]["model"]["name"]] = body["sku"]["capacity"]
            return httpx.Response(201, json={})
        if "/accounts/" in path and req.method == "GET":
            return ok({"properties": {"provisioningState": "Succeeded"}})
        return httpx.Response(404, json={"error": {"message": f"unexpected {req.method} {path}"}})


@pytest.fixture()
def arm(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    fake = FakeArm()
    real = httpx.Client
    monkeypatch.setattr(az, "_http", lambda: real(transport=httpx.MockTransport(fake), timeout=5))
    monkeypatch.setattr(az, "token", lambda tenant=None: "ARM-TOKEN")
    monkeypatch.setattr(az, "_background", lambda fn, name: fn())
    monkeypatch.setattr(sm, "job", {"status": "idle", "step": None, "error": None, "result": None})
    tested = []
    monkeypatch.setattr(llmconfig, "test", lambda url, model, effort, key, timeout=60: tested.append((url, model, key)) or
                        {"ok": True, "message": f"{model} answered in 1.2s.", "seconds": 1.2})
    fake.tested = tested
    with SessionLocal() as s:
        set_state(s, "setup.target", {"subscription": SUB, "resource_group": RG, "location": LOC})
        llmconfig.reset(s)
        s.commit()
    return fake


def test_a_free_tier_subscription_gets_gpt_5_mini(arm):
    c = TestClient(app)
    chk = c.post("/api/setup/model/check").json()
    assert chk["tier"] == "Free Tier" and chk["offer"] == "MSDN_2014-09-01" and chk["choice"] == "gpt-5-mini"
    assert next(m for m in chk["models"] if m["name"] == "gpt-6.1-sol")["available"] == 0

    job = c.post("/api/setup/model/create").json()
    assert job["status"] == "done" and job["result"]["model"] == "gpt-5-mini" and job["result"]["tier"] == "Free Tier"
    account = sm.account_name(SUB, RG, None)
    put = next(b for m, p, b in arm.calls if m == "PUT" and p.endswith(f"/accounts/{account}"))
    assert put["kind"] == "AIServices" and put["properties"]["customSubDomainName"] == account and put["location"] == LOC
    dep = next(b for m, p, b in arm.calls if m == "PUT" and p.endswith("/deployments/gpt-5-mini"))
    assert dep["sku"] == {"name": "GlobalStandard", "capacity": 100}
    assert dep["properties"]["model"] == {"format": "OpenAI", "name": "gpt-5-mini", "version": "2025-08-07"}

    with SessionLocal() as s:
        values, _ = llmconfig.effective(s)
        assert values["base_url"] == f"https://{account}.services.ai.azure.com/openai/v1"
        assert values["model"] == "gpt-5-mini" and values["api_key"] == "THE-KEY"
        assert get_state(s, sm.MANAGED)["account"] == account
    st = c.get("/api/setup/model").json()
    assert st["managed"]["model"] == "gpt-5-mini" and "upgrade" not in st


def test_it_registers_the_provider_first(arm):
    arm.registered = False
    sm.create(SUB, RG, LOC, "oid")
    assert any(m == "POST" and p.endswith(f"{NS}/register") for m, p, b in arm.calls)


def test_no_quota_at_all_says_so(arm):
    arm.limits = {n: 0 for n in FREE}
    job = TestClient(app).post("/api/setup/model/create").json()
    assert job["status"] == "error" and "no quota" in job["error"] and sm.QUOTA_FORM in job["error"]
    with SessionLocal() as s:
        assert get_state(s, sm.MANAGED) is None


def test_quota_in_use_beyond_the_limit_counts_as_none_left(arm):
    arm.limits = dict(TIER1)
    arm.used = {"gpt-6.1-sol": 500}
    assert sm.best(sm.models(SUB, LOC))["name"] == "gpt-6.1-terra"


def test_a_recently_deleted_resource_is_restored(arm):
    arm.deleted_recently = True
    sm.create(SUB, RG, LOC, None)
    puts = [b for m, p, b in arm.calls if m == "PUT" and "/accounts/" in p and "/deployments/" not in p]
    assert len(puts) == 2 and puts[1]["properties"]["restore"] is True


def test_a_model_that_doesnt_answer_isnt_saved(arm, monkeypatch):
    monkeypatch.setattr(llmconfig, "test", lambda *a, **k: {"ok": False, "message": "HTTP 429: quota", "seconds": 1})
    job = TestClient(app).post("/api/setup/model/create").json()
    assert job["status"] == "error" and "didn't answer" in job["error"]
    with SessionLocal() as s:
        assert not llmconfig.effective(s)[0]["model"] or llmconfig.effective(s)[1]["model"] == "env"


def _proxy_in(region):
    with SessionLocal() as s:
        set_state(s, "setup.target", {"subscription": SUB, "resource_group": RG, "location": region})
        s.commit()


def test_regions_are_azures_foundry_ones_nearest_first(arm):
    label, near = sm.regions(SUB, "australiasoutheast")
    assert label == "Australia Southeast"
    assert [r["name"] for r in near][:3] == ["australiaeast", "southeastasia", "eastus"]  # no Global, no Logical "australia"
    assert "global" not in [r["name"] for r in near]
    assert near[0]["label"] == "Australia East"
    assert [r["name"] for r in sm.regions(SUB, "eastus")[1]][0] == "eastus"  # where Foundry is, the proxy's own first
    # Toronto is nearer East US than Canada East, but the same country comes first.
    assert [r["name"] for r in sm.regions(SUB, "canadacentral")[1]][:2] == ["canadaeast", "eastus"]


def test_a_proxy_where_foundry_isnt_gets_its_model_in_the_nearest_region(arm):
    """GH#38: a Melbourne time zone puts the proxy in Australia Southeast, which has no Foundry."""
    _proxy_in("australiasoutheast")
    c = TestClient(app)
    chk = c.post("/api/setup/model/check").json()
    assert chk["choice"] == "gpt-5-mini" and chk["location"] == "australiaeast" and chk["location_label"] == "Australia East"
    assert chk["asked"] == "australiasoutheast" and chk["asked_label"] == "Australia Southeast"

    job = c.post("/api/setup/model/create").json()
    assert job["status"] == "done", job
    put = next(b for m, p, b in arm.calls if m == "PUT" and p.endswith(f"/accounts/{sm.account_name(SUB, RG, None)}"))
    assert put["location"] == "australiaeast"
    assert f"/resourceGroups/{RG}/" in next(p for m, p, b in arm.calls if m == "PUT" and "/accounts/" in p)
    with SessionLocal() as s:
        assert get_state(s, sm.MANAGED)["location"] == "australiaeast"


def test_no_quota_in_the_proxys_region_tries_the_nearest_with_some(arm):
    arm.limits = {n: 0 for n in FREE}
    arm.region_limits = {"southeastasia": dict(TIER1)}
    chk = sm.check(SUB, LOC)
    assert chk["location"] == "southeastasia" and chk["choice"] == "gpt-6.1-sol"
    assert sm.create(SUB, RG, LOC, None)["model"] == "gpt-6.1-sol"
    with SessionLocal() as s:
        assert get_state(s, sm.MANAGED)["location"] == "southeastasia"


def test_no_quota_anywhere_near_stays_in_the_nearest_foundry_region(arm):
    arm.limits = {n: 0 for n in FREE}
    chk = sm.check(SUB, "australiasoutheast")
    assert chk["choice"] is None and chk["location"] == "australiaeast"


def test_before_registering_it_still_says_where(arm):
    arm.registered = False
    chk = sm.check(SUB, "australiasoutheast")
    assert chk["provider"] == "NotRegistered" and chk["location"] == "australiaeast" and chk["models"] == []


def test_creating_again_keeps_the_resources_region(arm):
    with SessionLocal() as s:
        set_state(s, sm.MANAGED, {"subscription": SUB, "resource_group": RG, "location": LOC, "account": "workstation-old"})
        s.commit()
    arm.region_limits = {"southeastasia": dict(TIER1)}
    sm.create(SUB, RG, "southeastasia", None)
    put = next(b for m, p, b in arm.calls if m == "PUT" and p.endswith("/accounts/workstation-old"))
    assert put["location"] == LOC


# ---------------------------------------------------------------- the proxy's regions (GH#38)


def test_the_proxys_regions_are_where_the_subscription_has_both_logic_apps_and_connections(arm):
    out = az.proxy_regions(SUB, "australiasoutheast")
    assert [r["name"] for r in out["regions"]] == ["australiaeast", "australiasoutheast", "canadacentral", "eastus"]
    assert out["regions"][0] == {"name": "australiaeast", "label": "Australia East", "group": "Asia Pacific"}
    assert out["suggested"] == "australiasoutheast"


def test_a_time_zone_guess_the_subscription_cant_use_suggests_the_nearest_it_can(arm):
    assert az.proxy_regions(SUB, "newzealandnorth")["suggested"] == "australiaeast"  # no Logic Apps there
    assert az.proxy_regions(SUB, "canadaeast")["suggested"] == "canadacentral"  # no connections there; same country
    assert az.proxy_regions(SUB, None)["suggested"] == "australiaeast"  # no guess: the first, alphabetically


def test_the_regions_endpoint(arm, monkeypatch):
    c = TestClient(app)
    assert c.get("/api/setup/azure/regions", params={"subscription": "../tenants"}).status_code == 400
    guid = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setattr(az, "proxy_regions", lambda sub, near: {"regions": [], "suggested": None, "asked": [sub, near]})
    assert c.get("/api/setup/azure/regions", params={"subscription": guid, "near": "uksouth"}).json()["asked"] == [guid, "uksouth"]
