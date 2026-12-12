"""GitHub Copilot premium credits: fetch, store, pace, and connecting a token in setup or Settings."""

import json
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import appconfig, copilot_usage, secret
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.state import get_state

BODY = {
    "login": "someone",
    "copilot_plan": "business",
    "organization_list": [{"id": 1, "login": "Contoso-Org"}],
    "quota_reset_date": "2026-11-01",
    "quota_snapshots": {
        "chat": {"unlimited": True, "entitlement": 0, "remaining": 0},
        "premium_interactions": {
            "unlimited": False, "entitlement": 50000, "remaining": 32000, "credits_used": 18000,
            "percent_remaining": 64.0, "overage_permitted": True, "overage_count": 0,
            "timestamp_utc": "2026-10-04T21:02:20.374-07:00",
        },
    },
}


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(settings, "github_token", "test-token")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def client_returning(status=200, body=BODY, seen=None):
    def handler(req: httpx.Request):
        if seen is not None:
            seen.append(req)
        return httpx.Response(status, json=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_reduces_to_premium_numbers():
    seen = []
    snap = copilot_usage.fetch("tok", client_returning(seen=seen))
    assert seen[0].headers["Authorization"] == "Bearer tok"
    assert snap["used"] == 18000 and snap["remaining"] == 32000 and snap["entitlement"] == 50000
    assert snap["plan"] == "business" and snap["orgs"] == ["Contoso-Org"] and snap["reset_date"] == "2026-11-01"


def test_pace_projects_run_out_date(s):
    now = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)
    copilot_usage.refresh(s, now=now, http=client_returning())
    s.commit()
    out = copilot_usage.summary(s, now=now)
    assert out["configured"] and out["period_start"] == "2026-10-01"
    # 18,000 in 4 1/6 days is 4,320 a day: 50,000 runs out on day 11.6, i.e. 12 October.
    assert out["per_day"] == 4320 and out["on_track"] is False
    assert out["runs_out_on"] == "2026-10-12"
    assert out["history"] == [{"date": "2026-10-05", "used": 18000}]


def test_on_track_when_pace_fits(s):
    body = {**BODY, "quota_snapshots": {"premium_interactions": {**BODY["quota_snapshots"]["premium_interactions"],
                                                                 "credits_used": 5000, "remaining": 45000}}}
    now = datetime(2026, 10, 20, tzinfo=timezone.utc)
    copilot_usage.refresh(s, now=now, http=client_returning(body=body))
    out = copilot_usage.summary(s, now=now)
    assert out["on_track"] is True and "runs_out_on" not in out


def test_rejected_token_keeps_last_numbers(s):
    copilot_usage.refresh(s, http=client_returning())
    copilot_usage.refresh(s, http=client_returning(status=401, body={"message": "Bad credentials"}))
    snap = get_state(s, copilot_usage.KEY)
    assert snap["used"] == 18000 and "rejected the token" in snap["error"] and snap["token_rejected"] is True


def test_github_down_is_not_a_bad_token(s):
    def down(req):
        raise httpx.ConnectError("no route")

    copilot_usage.refresh(s, http=client_returning())
    copilot_usage.refresh(s, http=httpx.Client(transport=httpx.MockTransport(down)))
    snap = get_state(s, copilot_usage.KEY)
    assert "Couldn't reach GitHub" in snap["error"] and snap["token_rejected"] is False
    copilot_usage.refresh(s, http=client_returning())
    assert get_state(s, copilot_usage.KEY)["error"] is None


def test_not_configured(s, monkeypatch):
    monkeypatch.setattr(settings, "github_token", "")
    assert copilot_usage.refresh(s) == {}
    assert TestClient(app).get("/api/copilot-usage").json() == {"configured": False}


@pytest.fixture()
def unset(s, monkeypatch):
    """No token yet, as for someone going through setup; whatever's saved is put back afterwards."""
    monkeypatch.setattr(settings, "github_token", "")
    monkeypatch.setitem(appconfig.ENV, "github_token", "")
    return s


def test_a_working_token_is_saved_encrypted_with_its_first_numbers(unset):
    now = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)
    out = copilot_usage.connect(unset, "  github_pat_good1234  ", now=now, http=client_returning())
    unset.commit()
    assert settings.github_token == "github_pat_good1234"
    assert out["configured"] and out["login"] == "someone" and out["used"] == 18000 and out["per_day"] == 4320
    stored = get_state(unset, appconfig.KEY)
    assert secret.unprotect(stored["github_token"]) == settings.github_token
    assert stored["github_token"].startswith(secret.DPAPI if secret.encrypted() else secret.PLAIN)
    if secret.encrypted():
        assert "good1234" not in json.dumps(stored)
    assert settings.github_token not in json.dumps(appconfig.view(unset))
    assert appconfig.view(unset)["github_token_hint"] == "…1234"


@pytest.mark.parametrize("status,said", [(401, "rejected the token"), (403, "rejected the token"), (404, "no Copilot details")])
def test_a_token_github_refuses_is_not_saved(unset, status, said):
    with pytest.raises(copilot_usage.TokenError, match=said):
        copilot_usage.connect(unset, "github_pat_bad", http=client_returning(status=status, body={"message": "no"}))
    assert settings.github_token == "" and not appconfig.view(unset)["github_token_set"]
    assert get_state(unset, copilot_usage.KEY) is None


def test_github_unreachable_says_so(unset):
    def down(req):
        raise httpx.ConnectError("no route")

    with pytest.raises(copilot_usage.TokenError, match="Couldn't reach GitHub"):
        copilot_usage.connect(unset, "github_pat_x", http=httpx.Client(transport=httpx.MockTransport(down)))
    with pytest.raises(copilot_usage.TokenError, match="Paste the token"):
        copilot_usage.connect(unset, "   ")


def test_another_account_starts_a_fresh_history(unset):
    copilot_usage.connect(unset, "github_pat_one", now=datetime(2026, 10, 4, tzinfo=timezone.utc), http=client_returning())
    other = {**BODY, "login": "someone-else"}
    out = copilot_usage.connect(unset, "github_pat_two", now=datetime(2026, 10, 5, tzinfo=timezone.utc), http=client_returning(body=other))
    assert out["login"] == "someone-else" and out["history"] == [{"date": "2026-10-05", "used": 18000}]


def test_token_endpoint(unset, monkeypatch):
    real = copilot_usage.fetch
    monkeypatch.setattr(copilot_usage, "fetch", lambda token, http=None: real(
        token, client_returning(status=200 if token == "github_pat_good" else 401, body=BODY if token == "github_pat_good" else {})))
    c = TestClient(app)
    bad = c.post("/api/copilot-usage/token", json={"token": "github_pat_nope"})
    assert bad.status_code == 400 and "rejected the token" in bad.json()["detail"]
    assert c.get("/api/copilot-usage").json() == {"configured": False}
    good = c.post("/api/copilot-usage/token", json={"token": "github_pat_good"}).json()
    assert good["configured"] and good["login"] == "someone"
    assert c.get("/api/copilot-usage").json()["entitlement"] == 50000
