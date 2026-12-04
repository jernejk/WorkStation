"""WorkStation keeps the AI model current by itself, against a fake Azure Resource Manager (no real Azure calls)."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import llmconfig, model_keeper as mk, setup_model as sm, updates
from saw import setup_azure as az
from saw.actions import ActionLog
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.state import get_state, set_state

SUB, RG, LOC = "sub-1", "MyModels", "australiaeast"
NS = "/providers/Microsoft.CognitiveServices"
VERSIONS = {"gpt-6.1-sol": "2026-09-29", "gpt-6.1-terra": "2026-10-26", "gpt-5-mini": "2025-08-07", "gpt-4.1-mini": "2025-04-14"}
FREE = {"gpt-6.1-sol": 0, "gpt-6.1-terra": 0, "gpt-5-mini": 500, "gpt-4.1-mini": 0}
TIER1 = {"gpt-6.1-sol": 250, "gpt-6.1-terra": 1000, "gpt-5-mini": 1000, "gpt-4.1-mini": 1000}
ACCOUNT = "stationatwork-ab12"
URL = f"https://{ACCOUNT}.services.ai.azure.com/openai/v1"
NOW = datetime(2026, 11, 12, 8, tzinfo=timezone.utc)
REPO = "example-owner/WorkStation"


class FakeArm:
    """Just enough Azure: subscriptions with AI resources, their deployments, models on offer and quota."""

    def __init__(self):
        self.limits = dict(FREE)
        self.tier = "Free Tier"
        self.used: dict[str, int] = {}
        self.calls: list[tuple[str, str, dict | None]] = []
        # subscription -> [account resource]; account -> {deployment: (model, provisioningState)}
        self.accounts = {"other-sub": [], SUB: [self.account(ACCOUNT)]}
        self.deps: dict[str, dict[str, tuple[str, str]]] = {ACCOUNT: {}}
        self.fail_models = False

    @staticmethod
    def account(name, kind="AIServices", rg=RG, sub=SUB):
        return {"id": f"/subscriptions/{sub}/resourceGroups/{rg}{NS}/accounts/{name}", "name": name, "kind": kind,
                "location": LOC, "properties": {"customSubDomainName": name}}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path, body = req.url.path, json.loads(req.content) if req.content else None
        self.calls.append((req.method, path, body))
        ok = lambda j=None: httpx.Response(200, json=j or {})  # noqa: E731
        if path.endswith(f"{NS}/accounts") and req.method == "GET":
            sub = path.split("/")[2]
            return ok({"value": self.accounts.get(sub, [])})
        if path == f"/subscriptions/{SUB}":
            return ok({"subscriptionPolicies": {"quotaId": "MSDN_2014-09-01"}})
        if path == f"/subscriptions/{SUB}{NS}":
            return ok({"registrationState": "Registered"})
        if path.endswith("/quotaTiers"):
            return ok({"value": [{"properties": {"currentTierName": self.tier}}]})
        if path.endswith(f"/locations/{LOC}/models"):
            if self.fail_models:
                return httpx.Response(500, json={"error": {"message": "Internal error"}})
            return ok({"value": [{"kind": k, "model": {"name": n, "version": v, "isDefaultVersion": True, "skus": [{"name": "GlobalStandard"}]}}
                                 for n, v in VERSIONS.items() for k in ("OpenAI", "AIServices")]})
        if path.endswith(f"/locations/{LOC}/usages"):
            # as Azure names them: gpt-4.1-mini's quota is "gpt4.1-mini"
            return ok({"value": [{"name": {"value": f"OpenAI.GlobalStandard.{n.replace('gpt-4', 'gpt4', 1)}"}, "limit": lim, "currentValue": self.used.get(n, 0)}
                                 for n, lim in self.limits.items()]})
        account = path.split("/accounts/")[1].split("/")[0] if "/accounts/" in path else None
        if path.endswith("/listKeys"):
            return ok({"key1": "THE-KEY"})
        if path.endswith("/deployments") and req.method == "GET":
            if account not in self.deps:
                return httpx.Response(404, json={"error": {"message": "ResourceNotFound"}})
            return ok({"value": [{"name": d, "properties": {"model": {"name": m, "format": "OpenAI"}, "provisioningState": st}}
                                 for d, (m, st) in self.deps[account].items()]})
        if "/deployments/" in path and req.method == "PUT":
            model = body["properties"]["model"]["name"]
            self.used[model] = self.used.get(model, 0) + body["sku"]["capacity"]
            self.deps.setdefault(account, {})[path.rsplit("/", 1)[1]] = (model, "Succeeded")
            return httpx.Response(201, json={})
        if "/accounts/" in path and req.method == "PUT":
            self.deps.setdefault(account, {})
            return httpx.Response(201, json={})
        if "/accounts/" in path and req.method == "GET":
            return ok({"properties": {"provisioningState": "Succeeded"}})
        return httpx.Response(404, json={"error": {"message": f"unexpected {req.method} {path}"}})

    def changes(self):
        return [(m, p) for m, p, b in self.calls if m in ("PUT", "DELETE", "PATCH")]


@pytest.fixture()
def arm(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    fake = FakeArm()
    real = httpx.Client
    monkeypatch.setattr(az, "_http", lambda: real(transport=httpx.MockTransport(fake), timeout=5))
    monkeypatch.setattr(az, "token", lambda tenant=None: "ARM-TOKEN")
    monkeypatch.setattr(az, "subscriptions", lambda: [{"id": "other-sub"}, {"id": SUB}])
    monkeypatch.setattr(az, "_background", lambda fn, name: fn())
    monkeypatch.setattr(sm, "job", {"status": "idle", "step": None, "error": None, "result": None})
    monkeypatch.setattr(llmconfig, "ENV", {f: "" for f in llmconfig.FIELDS})
    monkeypatch.setattr(settings, "proxy_url", "https://proxy.example/callback")
    monkeypatch.setattr(settings, "updates_repo", REPO)
    fake.tested, fake.broken = [], set()

    def test(url, model, effort, key, timeout=60):
        fake.tested.append((url, model, key))
        if model in fake.broken:
            return {"ok": False, "message": "HTTP 429: no capacity", "seconds": 1}
        return {"ok": True, "message": f"{model} answered in 1.2s.", "seconds": 1.2}

    monkeypatch.setattr(llmconfig, "test", test)
    with SessionLocal() as s:
        set_state(s, "setup.target", {"subscription": SUB, "resource_group": "WorkStation", "location": LOC})
        llmconfig.reset(s)
        s.commit()
    return fake


def configure(url=URL, model="gpt-5-mini", key="MY-KEY"):
    with SessionLocal() as s:
        llmconfig.save(s, url, model, "low", key)
        s.commit()


def named(model):
    with SessionLocal() as s:
        set_state(s, updates.KEY, {"source": REPO, "ai_model": model})
        s.commit()


def state():
    with SessionLocal() as s:
        return get_state(s, sm.KEEPER), get_state(s, sm.MANAGED), llmconfig.effective(s)[0], s.query(ActionLog).all()


@pytest.mark.parametrize("host", [f"{ACCOUNT}.services.ai.azure.com", f"{ACCOUNT}.openai.azure.com",
                                  f"{ACCOUNT}.cognitiveservices.azure.com"])
def test_a_model_on_an_azure_resource_set_up_by_hand_is_adopted(arm, host):
    arm.deps[ACCOUNT] = {"gpt-6.1-sol": ("gpt-6.1-sol", "Succeeded")}
    configure(f"https://{host}/openai/v1", "gpt-6.1-sol")
    out = mk.keep(NOW)
    assert out["status"] == "ok" and out["model"] == "gpt-6.1-sol"
    keeper, managed, values, log = state()
    assert managed["adopted"] is True and managed["subscription"] == SUB and managed["resource_group"] == RG
    assert managed["location"] == LOC and managed["account"] == ACCOUNT and managed["model"] == "gpt-6.1-sol"
    assert values["model"] == "gpt-6.1-sol" and values["base_url"] == f"https://{host}/openai/v1"
    assert not arm.changes() and not log  # the best already: nothing to do


def test_the_account_is_found_by_its_subdomain_even_when_its_name_differs(arm):
    a = FakeArm.account("Station At Work")
    a["name"], a["properties"]["customSubDomainName"] = "StationAtWork", ACCOUNT
    arm.accounts[SUB] = [a]
    arm.deps["StationAtWork"] = {"gpt-6.1-sol": ("gpt-6.1-sol", "Succeeded")}
    configure(model="gpt-6.1-sol")
    assert mk.keep(NOW)["status"] == "ok"
    assert state()[1]["account"] == "StationAtWork"


def test_a_model_not_on_azure_is_left_alone_and_checked_weekly(arm):
    configure("https://api.openai.com/v1", "gpt-5")
    out = mk.keep(NOW)
    assert out["status"] == "left_alone" and "isn't on Azure" in out["note"]
    assert not arm.calls and state()[1] is None
    with SessionLocal() as s:
        assert mk.refresh(s, NOW + timedelta(days=3)) == {}
        assert mk.refresh(s, NOW + timedelta(days=7, minutes=1)) == {"ai_model_check": "started"}


def test_an_azure_resource_the_sign_in_cant_see_is_left_alone(arm):
    configure("https://someone-elses.openai.azure.com/openai/v1", "gpt-5-mini")
    out = mk.keep(NOW)
    assert out["status"] == "left_alone" and "someone-elses" in out["note"]
    assert not arm.changes() and state()[1] is None


def test_no_model_at_all_gets_one_as_setup_would(arm):
    out = mk.keep(NOW)
    assert out["status"] == "ok" and out["model"] == "gpt-5-mini"  # Free Tier: only gpt-5-mini has quota
    keeper, managed, values, log = state()
    account = sm.account_name(SUB, "WorkStation", None)
    assert managed["account"] == account and values["model"] == "gpt-5-mini" and values["api_key"] == "THE-KEY"
    assert len(log) == 1 and log[0].subject == {"kind": "ai_model", "from": None, "to": "gpt-5-mini", "account": account}


def test_no_model_before_setup_is_finished_waits(arm, monkeypatch):
    monkeypatch.setattr(settings, "proxy_url", "")
    assert mk.keep(NOW)["status"] == "left_alone" and not arm.calls


def test_the_model_named_centrally_is_deployed_tested_and_switched_to(arm):
    arm.limits = dict(TIER1)
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    configure()
    named("gpt-6.1-terra")  # not the best in PREFERENCE, but the one Loryan wants
    out = mk.keep(NOW)
    assert out == {**out, "status": "ok", "model": "gpt-6.1-terra", "switched_from": "gpt-5-mini"}
    dep = next(b for m, p, b in arm.calls if m == "PUT" and p.endswith("/deployments/gpt-6.1-terra"))
    assert dep["sku"] == {"name": "GlobalStandard", "capacity": 100}
    assert dep["properties"]["model"] == {"format": "OpenAI", "name": "gpt-6.1-terra", "version": "2026-10-26"}
    assert ("PUT", f"/subscriptions/{SUB}/resourceGroups/{RG}{NS}/accounts/{ACCOUNT}/deployments/gpt-6.1-terra") in arm.changes()
    assert len(arm.changes()) == 1  # nothing else changed; the old deployment stays
    keeper, managed, values, log = state()
    assert values["model"] == "gpt-6.1-terra" and values["base_url"] == URL and values["api_key"] == "THE-KEY"
    assert managed["model"] == "gpt-6.1-terra" and managed["previous_model"] == "gpt-5-mini"
    e = log[0]
    assert e.actor == "workstation" and e.action == "switched" and e.followup_id is None
    assert e.subject == {"kind": "ai_model", "from": "gpt-5-mini", "to": "gpt-6.1-terra", "account": ACCOUNT, "deployment": "gpt-6.1-terra"}
    assert "everyone" in e.reason
    # Done for you shows it as it is: no item, nothing to undo.
    shown = TestClient(app).get("/api/actions").json()["actions"][0]
    assert shown["kind"] == "ai_model" and shown["subject"]["to"] == "gpt-6.1-terra" and shown["can_undo"] is False
    # Next day: it's what it should be, so nothing more happens.
    arm.calls.clear()
    assert mk.keep(NOW + timedelta(days=1))["status"] == "ok" and not arm.changes()


def test_a_lower_model_named_centrally_is_moved_to_using_its_existing_deployment(arm):
    arm.deps[ACCOUNT] = {"gpt-6.1-sol": ("gpt-6.1-sol", "Succeeded"), "mini": ("gpt-5-mini", "Succeeded")}
    configure(model="gpt-6.1-sol")
    named("gpt-5-mini")
    out = mk.keep(NOW)
    assert out["model"] == "gpt-5-mini" and not arm.changes()  # already deployed (as "mini"): no new deployment
    assert state()[2]["model"] == "mini"


def test_a_model_that_doesnt_answer_isnt_switched_to(arm):
    arm.limits = dict(TIER1)
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    arm.broken = {"gpt-6.1-sol"}
    configure()
    out = mk.keep(NOW)
    assert out["status"] == "blocked" and out["reason"] == "test" and "kept gpt-5-mini" in out["note"]
    keeper, managed, values, log = state()
    assert values["model"] == "gpt-5-mini" and values["api_key"] == "MY-KEY" and not log
    assert managed["model"] == "gpt-5-mini"


def test_no_quota_for_a_better_model_changes_nothing_and_tries_tomorrow(arm):
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    configure()
    out = mk.keep(NOW)
    assert out["status"] == "ok" and out["model"] == "gpt-5-mini" and out["waiting_for"] == "gpt-6.1-sol"
    assert not arm.changes() and not state()[3]
    with SessionLocal() as s:
        assert mk.refresh(s, NOW + timedelta(hours=23)) == {}
    arm.limits = dict(TIER1)  # Microsoft moved the subscription up a tier overnight
    with SessionLocal() as s:
        assert mk.refresh(s, NOW + timedelta(hours=25)) == {"ai_model_check": "started"}
    assert state()[2]["model"] == "gpt-6.1-sol"


def test_no_quota_for_the_model_named_centrally_keeps_the_current_one(arm):
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    configure()
    named("gpt-6.1-terra")
    out = mk.keep(NOW)
    assert out["model"] == "gpt-5-mini" and out["waiting_for"] == "gpt-6.1-terra" and not arm.changes()


def test_it_never_moves_down_by_itself(arm):
    arm.limits = {"gpt-6.1-sol": 0, "gpt-6.1-terra": 0, "gpt-5-mini": 1000, "gpt-4.1-mini": 1000}
    arm.deps[ACCOUNT] = {"gpt-6.1-terra": ("gpt-6.1-terra", "Succeeded")}
    configure(model="gpt-6.1-terra")
    out = mk.keep(NOW)
    assert out["model"] == "gpt-6.1-terra" and not arm.changes() and not state()[3]


def test_a_deployment_that_has_gone_is_replaced_with_the_best_available(arm):
    arm.deps[ACCOUNT] = {}  # gpt-6.1-sol's deployment was deleted (or retired)
    configure(model="gpt-6.1-sol")
    out = mk.keep(NOW)
    assert out["status"] == "ok" and out["model"] == "gpt-5-mini" and out["switched_from"] == "gpt-6.1-sol"
    e = state()[3][0]
    assert "stopped working" in e.reason and e.subject["from"] == "gpt-6.1-sol" and e.subject["to"] == "gpt-5-mini"


def test_a_failed_deployment_counts_as_not_working(arm):
    arm.deps[ACCOUNT] = {"gpt-6.1-sol": ("gpt-6.1-sol", "Failed")}
    configure(model="gpt-6.1-sol")
    assert mk.keep(NOW)["model"] == "gpt-5-mini"


def test_an_expired_sign_in_is_said_plainly_and_backs_off(arm, monkeypatch):
    configure(model="gpt-5-mini")
    monkeypatch.setitem(az.state, "expired_why", None)

    def signed_out(tenant=None):
        raise az.SetupError("Signed out of Azure; sign in again.")

    monkeypatch.setattr(az, "token", signed_out)
    out = mk.keep(NOW)
    assert out["status"] == "blocked" and out["reason"] == "signin" and out["note"] == "Couldn't check: your Azure sign-in has expired."
    assert out["failures"] == 1 and datetime.fromisoformat(out["next_at"]) == NOW + timedelta(days=1)
    assert TestClient(app).get("/api/setup/model").json()["keeper"]["reason"] == "signin"
    status = TestClient(app).get("/api/status").json()
    assert status["ai_check"] == {"reason": "signin", "note": out["note"]}  # the sidebar says so too


def test_an_expired_sign_in_says_why_when_entra_did(arm, monkeypatch):
    configure(model="gpt-5-mini")
    monkeypatch.setitem(az.state, "expired_why", az.expiry_reason(
        {"error": "invalid_grant", "error_codes": [70043],
         "error_description": "AADSTS70043: The refresh token has expired or is invalid due to sign-in frequency checks "
                              "by conditional access.\r\nTrace ID: 00000000-0000-0000-0000-000000000000"}))

    def signed_out(tenant=None):
        raise az.SetupError("Signed out of Azure; sign in again.")

    monkeypatch.setattr(az, "token", signed_out)
    assert mk.keep(NOW)["note"] == ("Couldn't check: your Azure sign-in has expired "
                                   "(your organisation asks you to sign in to Azure again every so often).")


@pytest.mark.parametrize("r, why", [
    ({"error": "invalid_grant", "error_codes": [700082], "error_description": "AADSTS700082: The refresh token has expired due to inactivity."},
     "it hadn't been used for 90 days"),
    ({"error": "invalid_grant", "error_codes": [50076], "error_description": "AADSTS50076: Due to a configuration change ..."},
     "Azure wants you to confirm it's you again"),
    ({"error": "invalid_grant", "error_description": "AADSTS999999: Something new."}, None),
    (None, None),
])
def test_why_a_sign_in_expired_comes_from_entras_code(r, why):
    assert az.expiry_reason(r) == why


def test_a_working_check_isnt_in_the_sidebar(arm):
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    configure()
    mk.keep(NOW)
    assert TestClient(app).get("/api/status").json()["ai_check"] is None


def test_free_tier_is_named_as_the_reason_and_what_the_check_saw_is_kept(arm):
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    configure()
    out = mk.keep(NOW)
    assert out["status"] == "ok" and out["waiting_for"] == "gpt-6.1-sol" and out["tier"] == "Free Tier"
    assert "Free Tier" in out["waiting_why"] and "can't be asked for" in out["waiting_why"]
    assert out["seen"] == ("australiaeast, Free Tier: gpt-6.1-sol 0K free, gpt-6.1-terra 0K free, gpt-5-mini 500K free, "
                           "gpt-4.1-mini 0K free")
    assert state()[0]["waiting_why"] == out["waiting_why"]


def test_a_paid_tier_without_quota_yet_says_so_without_blaming_the_tier(arm):
    arm.tier = "Tier 1"
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    configure()
    out = mk.keep(NOW)
    assert out["tier"] == "Tier 1" and "Free Tier" not in out["waiting_why"] and "no quota for gpt-6.1-sol yet" in out["waiting_why"]


def test_gpt_4_1_minis_quota_is_found_under_azures_name_for_it(arm):
    arm.limits = {"gpt-6.1-sol": 0, "gpt-6.1-terra": 0, "gpt-5-mini": 0, "gpt-4.1-mini": 200}
    found = {m["name"]: m for m in sm.models(SUB, LOC)}
    assert found["gpt-4.1-mini"]["limit"] == 200 and found["gpt-4.1-mini"]["available"] == 200


def test_a_broken_model_on_free_tier_doesnt_point_at_the_quota_form(arm):
    arm.limits = {"gpt-6.1-sol": 0, "gpt-6.1-terra": 0, "gpt-5-mini": 0, "gpt-4.1-mini": 0}
    configure(model="gpt-5-mini")  # no deployment: it's gone
    out = mk.keep(NOW)
    assert out["status"] == "blocked" and out["reason"] == "quota" and "Free Tier" in out["note"] and sm.QUOTA_FORM not in out["note"]


def test_failures_back_off_and_never_reach_the_run(arm):
    arm.deps[ACCOUNT] = {"gpt-5-mini": ("gpt-5-mini", "Succeeded")}
    arm.fail_models = True
    configure()
    when, waits = NOW, []
    for _ in range(5):
        with SessionLocal() as s:
            assert mk.refresh(s, when) == {"ai_model_check": "started"}
            assert mk.refresh(s, when) == {}  # not again until it's due
        k = state()[0]
        waits.append(datetime.fromisoformat(k["next_at"]) - when)
        when = datetime.fromisoformat(k["next_at"])
    assert waits == [timedelta(days=1), timedelta(days=2), timedelta(days=4), timedelta(days=7), timedelta(days=7)]
    arm.fail_models = False
    with SessionLocal() as s:
        mk.refresh(s, when)
    assert state()[0]["failures"] == 0 and datetime.fromisoformat(state()[0]["next_at"]) == when + timedelta(days=1)


def test_something_unexpected_is_logged_not_raised(arm, monkeypatch):
    configure()
    monkeypatch.setattr(mk, "find_account", lambda *a: 1 / 0)
    with SessionLocal() as s:
        assert mk.refresh(s, NOW) == {"ai_model_check": "started"}
    k = state()[0]
    assert k["status"] == "blocked" and k["reason"] == "error" and k["failures"] == 1


def test_a_model_changed_by_hand_away_from_azure_is_then_left_alone(arm):
    arm.deps[ACCOUNT] = {"gpt-6.1-sol": ("gpt-6.1-sol", "Succeeded")}
    configure(model="gpt-6.1-sol")
    mk.keep(NOW)
    assert state()[1]["account"] == ACCOUNT
    configure("https://my-own-llm.example.com/v1", "llama")  # "Or use your own model" in Settings
    arm.calls.clear()
    assert mk.keep(NOW + timedelta(days=1))["status"] == "left_alone" and not arm.calls
    assert state()[2]["model"] == "llama"


def test_the_endpoint_names_the_resource():
    assert mk.azure_account("https://Foo-1.services.ai.azure.com/openai/v1") == "foo-1"
    assert mk.azure_account("https://foo.openai.azure.com/openai/v1/") == "foo"
    assert mk.azure_account("https://foo.cognitiveservices.azure.com/openai/v1") == "foo"
    assert mk.azure_account("https://api.openai.com/v1") is None
    assert mk.azure_account("https://foo.openai.azure.com.evil.example/v1") is None
    assert mk.azure_account("") is None and mk.azure_account(None) is None


def test_the_run_checks_the_model(monkeypatch):
    from saw import pipeline

    assert pipeline.refresh_ai_model is mk.refresh
