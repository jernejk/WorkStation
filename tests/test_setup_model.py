"""Setup creates the AI model (#109), against a fake Azure Resource Manager."""
import json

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


class FakeArm:
    def __init__(self, limits=FREE, tier="Free Tier", registered=True):
        self.limits, self.tier, self.registered = dict(limits), tier, registered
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
            return ok({"registrationState": "Registered" if self.registered else "NotRegistered"})
        if path.endswith(f"{NS}/register"):
            self.registered = True
            return ok()
        if path.endswith("/quotaTiers"):
            return ok({"value": [{"properties": {"currentTierName": self.tier, "tierUpgradePolicy": "OnceUpgradeIsAvailable"}}]})
        if path.endswith(f"/locations/{LOC}/models"):
            return ok({"value": [{"kind": k, "model": {"name": n, "version": v, "isDefaultVersion": True, "skus": [{"name": "GlobalStandard"}]}}
                                 for n, v in VERSIONS.items() for k in ("OpenAI", "AIServices")]})
        if path.endswith(f"/locations/{LOC}/usages"):
            return ok({"value": [{"name": {"value": f"OpenAI.GlobalStandard.{n}"}, "limit": lim, "currentValue": self.used.get(n, 0)}
                                 for n, lim in self.limits.items()]})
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
