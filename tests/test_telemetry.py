"""The daily usage summary (#155): what's counted, what's sent (contract v1), when, and turning it off."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-telemetry-test.db")

import json  # noqa: E402
import re
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import appconfig, telemetry
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import Run
from saw.state import get_state, set_state

NOW = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)  # a Wednesday
YESTERDAY = date(2026, 12, 1)
KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
FIELDS = {"v", "app", "id", "installation_id", "day", "ver", "dist", "os", "open", "weekday", "mins", "days7", "pages", "feat", "runs", "model", "ai"}


@pytest.fixture()
def s(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "telemetry", True)
    monkeypatch.setattr(settings, "telemetry_file", str(tmp_path / "telemetry.txt"))
    monkeypatch.setitem(appconfig.ENV, "telemetry", True)
    monkeypatch.setattr(telemetry, "_unsaved", {})
    for f in ("base_url", "model", "api_key"):
        monkeypatch.setattr(settings, f"llm_{f}", "")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, telemetry.SENT_KEY, {"day": "2026-11-27"})  # it's been running a while
        session.commit()
        yield session


def http_recording(sent: list, status: int = 204) -> httpx.Client:
    def handle(req: httpx.Request) -> httpx.Response:
        sent.append({"url": str(req.url), "headers": dict(req.headers), "body": json.loads(req.content)})
        return httpx.Response(status)

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_pages_are_counted_by_name_never_by_address():
    assert telemetry.page_of("/") == "today"
    assert telemetry.page_of("/topics/42") == "topic"
    assert telemetry.page_of("/clients/7?tab=files#x") == "client"
    assert telemetry.page_of("/name-crimes") == "name_crimes"
    assert telemetry.page_of("/somewhere/else") is None
    assert all(KEY.match(name) for _, name in telemetry.PAGES)


def test_features_are_the_api_calls_that_do_them():
    assert telemetry.feature_of("POST", "/api/drafts/write") == "draft_written"
    assert telemetry.feature_of("POST", "/api/ask/sessions/12/messages") == "ask_question"
    assert telemetry.feature_of("POST", "/api/events/AAMk=/abc/prep") == "meeting_prep"
    assert telemetry.feature_of("POST", "/api/day/wrap") == "wrap_up_my_day"
    assert telemetry.feature_of("GET", "/api/drafts/write") is None
    assert telemetry.feature_of("GET", "/api/search") is None  # search-as-you-type would count keystrokes
    assert all(KEY.match(name) for *_, name in telemetry.FEATURES)


def test_counts_today_and_nothing_while_off(s, monkeypatch):
    telemetry.record(s, page="today", now=NOW)
    telemetry.record(s, page="today", now=NOW)
    telemetry.record(s, feature="draft_written", now=NOW)
    telemetry.record(s, minute=True, now=NOW)
    telemetry.record(s, page="Not a name", now=NOW)
    day = get_state(s, telemetry.DAYS_KEY)["2026-12-02"]
    assert day == {"pages": {"today": 2}, "feat": {"draft_written": 1}, "mins": 1}

    monkeypatch.setattr(settings, "telemetry", False)
    assert not telemetry.record(s, page="asks", now=NOW)
    assert "asks" not in get_state(s, telemetry.DAYS_KEY)["2026-12-02"]["pages"]


def test_the_summary_holds_only_contract_fields(s):
    for d in range(3):  # opened on 3 of the last 7 days, counting yesterday
        telemetry.record(s, page="today", now=NOW - timedelta(days=1 + d * 2))
    for _ in range(70):
        telemetry.record(s, minute=True, now=NOW - timedelta(days=1))
    telemetry.record(s, feature="find_topics", now=NOW - timedelta(days=1))
    finished = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
    s.add_all([Run(status="ok", finished_at=finished), Run(status="ok", finished_at=finished),
               Run(status="partial", finished_at=finished), Run(status="error", finished_at=finished),
               Run(status="ok", finished_at=finished + timedelta(days=1))])
    s.commit()

    p = telemetry.build(s, YESTERDAY)
    assert set(p) == FIELDS - {"id", "installation_id"}
    assert p["v"] == 1 and p["app"] == "workstation" and p["day"] == "2026-12-01"
    assert re.match(r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.]+)?$", p["ver"])
    assert p["open"] is True and p["weekday"] is True and p["mins"] == "1-4h" and p["days7"] == 3
    assert p["pages"] == {"today": 1} and p["feat"] == {"find_topics": 1}
    assert p["runs"] == {"ok": 2, "partial": 1, "failed": 1}
    assert p["model"] == "" and p["ai"] == "none"
    assert p["dist"] in ("desktop", "other") and p["os"] in ("windows-10", "windows-11", "linux", "macos", "other")


def test_a_model_someone_named_themselves_is_other(s, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://kestrel-ai.services.ai.azure.com/openai/v1")
    monkeypatch.setattr(settings, "llm_api_key", "not-a-real-key")  # gitleaks:allow
    from saw import llmconfig

    monkeypatch.setitem(llmconfig.ENV, "base_url", settings.llm_base_url)
    monkeypatch.setitem(llmconfig.ENV, "api_key", settings.llm_api_key)
    for named in ("kestrel-prod-chat", "gpt-4o-kestrel-legal", "phil-smith", "deepseek-r1-distill-qwen-32b-kestrel-eastus"):
        monkeypatch.setitem(llmconfig.ENV, "model", named)
        assert telemetry.ai(s) == ("other", "own")
    monkeypatch.setitem(llmconfig.ENV, "model", "GPT-5-mini")  # one of setup's
    assert telemetry.ai(s) == ("gpt-5-mini", "own")


def test_the_first_look_starts_from_today(s):
    set_state(s, telemetry.SENT_KEY, {})
    s.add(Run(status="ok", finished_at=datetime(2026, 12, 1, 5, tzinfo=timezone.utc)))  # before this version
    s.commit()
    sent: list = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) is None
    assert telemetry.send_due(s, now=NOW + timedelta(hours=1), http=http_recording(sent)) is None
    assert sent == [] and get_state(s, telemetry.SENT_KEY)["day"] == "2026-12-02"  # today is partly before it, too


def test_while_its_off_however_it_was_turned_off_those_days_never_go(s, monkeypatch):
    monkeypatch.setattr(settings, "telemetry", False)  # e.g. SAW_TELEMETRY=false, not Settings
    s.add(Run(status="ok", finished_at=datetime(2026, 12, 1, 5, tzinfo=timezone.utc)))
    s.commit()
    sent: list = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) is None
    monkeypatch.setattr(settings, "telemetry", True)  # back on later the same day
    telemetry.record(s, page="asks", now=NOW + timedelta(hours=2))
    assert telemetry.send_due(s, now=NOW + timedelta(days=1), http=http_recording(sent)) in (None, "nothing")
    assert sent == []  # yesterday and today were (partly) off
    telemetry.record(s, page="asks", now=NOW + timedelta(days=1))
    assert telemetry.send_due(s, now=NOW + timedelta(days=2), http=http_recording(sent)) == "sent"
    assert [x["body"]["day"] for x in sent] == ["2026-12-03"]


def test_days_it_was_off_are_never_sent(s):
    finished = datetime(2026, 11, 30, 5, tzinfo=timezone.utc)
    telemetry.set_enabled(s, False, now=NOW - timedelta(days=3))
    s.add_all([Run(status="ok", finished_at=finished), Run(status="ok", finished_at=finished + timedelta(days=1))])
    s.commit()
    telemetry.set_enabled(s, True, now=NOW)  # back on: it collected while off, but those days aren't sent
    sent: list = []
    telemetry.send_due(s, now=NOW, http=http_recording(sent))
    assert sent == []


def test_a_save_waiting_when_its_turned_off_doesnt_bring_counts_back(s):
    telemetry.count(page="asks", now=NOW)  # counted, not saved yet
    telemetry.set_enabled(s, False, now=NOW)
    telemetry.save(s, now=NOW)
    assert get_state(s, telemetry.DAYS_KEY) == {}


def test_mins_bands():
    assert [telemetry.mins_band(m) for m in (0, 1, 14, 15, 59, 60, 239, 240, 479, 480)] == \
        ["0", "1-15", "1-15", "15-60", "15-60", "1-4h", "1-4h", "4-8h", "4-8h", "8h+"]


def test_sends_yesterday_once_with_a_fresh_id(s):
    telemetry.record(s, page="asks", now=NOW - timedelta(days=1))
    sent: list = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) == "sent"
    assert len(sent) == 1
    body = sent[0]["body"]
    assert sent[0]["url"] == settings.telemetry_url
    assert sent[0]["headers"]["content-type"] == "application/json"
    assert sent[0]["headers"]["user-agent"].startswith("WorkStation/")
    assert set(body) == FIELDS and body["day"] == "2026-12-01" and body["pages"] == {"asks": 1}
    assert uuid.UUID(body["id"]).version == 4
    assert uuid.UUID(body["installation_id"]).version == 4
    assert body["installation_id"] != body["id"]
    assert len(json.dumps(body).encode()) <= telemetry.MAX_BYTES

    assert telemetry.send_due(s, now=NOW + timedelta(hours=5), http=http_recording(sent)) is None  # once a day
    assert len(sent) == 1
    assert get_state(s, telemetry.SENT_KEY)["last"]["summary"] == body  # shown on About


def test_a_day_it_didnt_run_isnt_sent(s):
    sent: list = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) == "nothing"
    assert sent == []


def test_a_failed_send_is_retried_with_the_same_id(s):
    telemetry.record(s, page="asks", now=NOW - timedelta(days=1))
    failed: list = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(failed, status=503)) == "failed"
    assert telemetry.send_due(s, now=NOW + timedelta(minutes=10), http=http_recording(failed, status=503)) == "failed"
    assert len(failed) == 1  # waits an hour

    sent: list = []
    assert telemetry.send_due(s, now=NOW + timedelta(hours=2), http=http_recording(sent)) == "sent"
    assert sent[0]["body"]["id"] == failed[0]["body"]["id"]
    assert sent[0]["body"]["installation_id"] == failed[0]["body"]["installation_id"]


def test_the_day_before_yesterday_goes_first_if_it_was_missed(s):
    telemetry.record(s, page="asks", now=NOW - timedelta(days=2))
    telemetry.record(s, page="today", now=NOW - timedelta(days=1))
    sent: list = []
    telemetry.send_due(s, now=NOW, http=http_recording(sent))
    assert [x["body"]["day"] for x in sent] == ["2026-11-30", "2026-12-01"]
    assert sent[0]["body"]["id"] != sent[1]["body"]["id"]
    assert sent[0]["body"]["installation_id"] == sent[1]["body"]["installation_id"]


def test_nothing_is_sent_while_off(s, monkeypatch):
    telemetry.record(s, page="asks", now=NOW - timedelta(days=1))
    monkeypatch.setattr(settings, "telemetry", False)
    sent: list = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) is None
    assert sent == []


def test_turning_it_off_forgets_the_counts(s):
    telemetry.record(s, page="asks", now=NOW)
    out = telemetry.set_enabled(s, False)
    assert out["enabled"] is False and out["source"] == "saved" and out["next"] is None
    assert get_state(s, telemetry.DAYS_KEY) == {}
    assert telemetry.set_enabled(s, True)["enabled"] is True


def test_the_installers_off_holds_until_its_turned_on_in_settings(s, tmp_path):
    (tmp_path / "telemetry.txt").write_text("off\n", encoding="utf-8")
    values, sources = appconfig.effective(s)
    assert values["telemetry"] is False and sources["telemetry"] == "installer"
    appconfig.save(s, telemetry=True)
    values, sources = appconfig.effective(s)
    assert values["telemetry"] is True and sources["telemetry"] == "saved"


def test_the_app_counts_pages_and_features(s):
    with TestClient(app) as c:
        assert c.post("/api/usage", json={"path": "/topics/9"}).status_code == 200
        assert c.post("/api/usage", json={"minute": True}).status_code == 200
        assert c.post("/api/run").status_code == 200
        assert c.post("/api/updates/apply").status_code == 400  # failed: not counted
        info = c.get("/api/telemetry").json()
    assert info["enabled"] is True
    assert info["next"]["pages"] == {"topic": 1} and info["next"]["feat"] == {"collect_now": 1}
    assert info["next"]["id"] == "a new random ID"


def test_preview_uses_the_persisted_installation_id(s):
    first = telemetry.view(s, now=NOW)["next"]
    again = telemetry.view(s, now=NOW + timedelta(days=1))["next"]
    assert first["installation_id"] == again["installation_id"]
    assert get_state(s, telemetry.INSTALLATION_KEY) == {"id": first["installation_id"]}


def test_off_does_not_create_an_identity(s, monkeypatch):
    monkeypatch.setattr(settings, "telemetry", False)
    assert telemetry.view(s, now=NOW)["next"] is None
    assert get_state(s, telemetry.INSTALLATION_KEY) is None
    with pytest.raises(ValueError, match="reporting is off"):
        telemetry.installation_id(s)


def test_unused_day_does_not_create_an_identity(s):
    assert telemetry.send_due(s, now=NOW, http=http_recording([])) == "nothing"
    assert get_state(s, telemetry.INSTALLATION_KEY) is None


def test_off_on_keeps_identity_but_discards_pending_report(s):
    telemetry.record(s, page="asks", now=NOW - timedelta(days=1))
    failed = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(failed, status=503)) == "failed"
    identity = failed[0]["body"]["installation_id"]
    telemetry.set_enabled(s, False, now=NOW)
    assert get_state(s, telemetry.SENT_KEY).get("pending") is None
    assert get_state(s, telemetry.INSTALLATION_KEY) == {"id": identity}
    assert telemetry.set_enabled(s, True, now=NOW)["next"]["installation_id"] == identity
    sent = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) is None
    assert sent == []
    telemetry.record(s, page="today", now=NOW + timedelta(days=1))
    assert telemetry.send_due(s, now=NOW + timedelta(days=2), http=http_recording(sent)) == "sent"
    assert sent[0]["body"]["installation_id"] == identity
    assert sent[0]["body"]["id"] != failed[0]["body"]["id"]


@pytest.mark.parametrize("value", [None, {}, {"id": "not-an-id"}, {"id": 123},
                                    {"id": "a1111111-1111-1111-8111-111111111111"}])
def test_invalid_saved_identity_is_not_replaced_or_sent(s, value):
    telemetry.record(s, page="today", now=NOW - timedelta(days=1))
    set_state(s, telemetry.INSTALLATION_KEY, value)
    s.commit()
    sent = []
    with pytest.raises(ValueError, match="installation ID is invalid"):
        telemetry.send_due(s, now=NOW, http=http_recording(sent))
    assert sent == []
    assert get_state(s, telemetry.INSTALLATION_KEY) == value


def test_identity_commit_failure_sends_nothing(s, monkeypatch):
    from sqlalchemy.exc import OperationalError

    telemetry.record(s, page="today", now=NOW - timedelta(days=1))
    commit = s.commit
    attempts = []
    def fail():
        from sqlalchemy import select
        from saw.models import SyncState

        identity = s.execute(select(SyncState.value).where(SyncState.key == telemetry.INSTALLATION_KEY)).scalar_one_or_none()
        if identity is not None:
            attempts.append(True)
            raise OperationalError("commit", {}, RuntimeError("offline test failure"))
        commit()
    monkeypatch.setattr(s, "commit", fail)
    sent = []
    with pytest.raises(OperationalError):
        telemetry.send_due(s, now=NOW, http=http_recording(sent))
    assert sent == [] and attempts == [True]
    s.rollback()
    assert get_state(s, telemetry.INSTALLATION_KEY) is None


def test_independent_databases_have_different_ids(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from saw.models import SyncState

    monkeypatch.setattr(settings, "telemetry", True)
    identities = []
    for name in ("first.db", "second.db"):
        db = create_engine(f"sqlite:///{tmp_path / name}")
        try:
            SyncState.__table__.create(db)
            with Session(db) as session:
                identities.append(telemetry.installation_id(session))
        finally:
            db.dispose()
    assert identities[0] != identities[1]


def test_restart_and_version_change_keep_identity_on_disk(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    monkeypatch.setattr(settings, "telemetry", True)
    monkeypatch.setattr(telemetry, "_unsaved", {})
    url = f"sqlite:///{tmp_path / 'installation.db'}"
    first_db = create_engine(url)
    Base.metadata.create_all(first_db)
    sent = []
    try:
        with Session(first_db) as session:
            set_state(session, telemetry.SENT_KEY, {"day": "2026-11-27"})
            session.commit()
            telemetry.record(session, page="today", now=NOW - timedelta(days=1))
            assert telemetry.send_due(session, now=NOW, http=http_recording(sent, 503)) == "failed"
    finally:
        first_db.dispose()
    monkeypatch.setattr(telemetry, "APP_VERSION", "9.9.9")
    second_db = create_engine(url)
    try:
        with Session(second_db) as session:
            assert telemetry.send_due(session, now=NOW + timedelta(hours=2), http=http_recording(sent)) == "sent"
            telemetry.record(session, page="asks", now=NOW)
            assert telemetry.send_due(session, now=NOW + timedelta(days=1), http=http_recording(sent)) == "sent"
    finally:
        second_db.dispose()
    assert len({p["body"]["installation_id"] for p in sent}) == 1
    assert sent[0]["body"]["id"] == sent[1]["body"]["id"] != sent[2]["body"]["id"]
    assert sent[0]["body"]["ver"] != sent[1]["body"]["ver"] == "9.9.9"


@pytest.mark.parametrize("backend", ["sqlite", "postgresql"])
def test_concurrent_sessions_initialise_one_committed_identity(tmp_path, monkeypatch, backend):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from saw.models import SyncState

    monkeypatch.setattr(settings, "telemetry", True)
    if backend == "postgresql":
        url = os.environ.get("SAW_IDENTITY_TEST_DATABASE_URL")
        if not url:
            pytest.skip("set SAW_IDENTITY_TEST_DATABASE_URL to an empty disposable Postgres database")
        db = create_engine(url)
    else:
        db = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 15})
    SyncState.__table__.create(db)
    barrier = Barrier(4)
    def initialise(_):
        with Session(db) as session:
            barrier.wait(timeout=10)
            return telemetry.installation_id(session)
    try:
        with ThreadPoolExecutor(max_workers=4) as workers:
            ids = list(workers.map(initialise, range(4)))
        with Session(db) as session:
            stored = session.execute(select(SyncState.value).where(SyncState.key == telemetry.INSTALLATION_KEY)).scalar_one()
        assert all(identity == stored["id"] for identity in ids)
        assert uuid.UUID(stored["id"]).version == 4
    finally:
        db.dispose()


def test_invalid_identity_keeps_privacy_status_and_opt_out_available(s):
    set_state(s, telemetry.INSTALLATION_KEY, {"id": "invalid-saved-id"})
    s.commit()
    with TestClient(app) as client:
        response = client.get("/api/telemetry")
        assert response.status_code == 200
        info = response.json()
        assert info["enabled"] is True and info["next"] is None
        assert "cannot be sent" in info["identity_error"]
        off = client.put("/api/telemetry", json={"enabled": False})
        assert off.status_code == 200 and off.json()["enabled"] is False
        assert off.json()["identity_error"] is None
    assert get_state(s, telemetry.INSTALLATION_KEY) == {"id": "invalid-saved-id"}
    sent = []
    assert telemetry.send_due(s, now=NOW, http=http_recording(sent)) is None
    assert sent == []


def test_identity_write_failure_keeps_preview_status_available(s, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def fail(_session):
        raise OperationalError("commit", {}, RuntimeError("offline test failure"))
    monkeypatch.setattr(telemetry, "installation_id", fail)
    info = telemetry.view(s, now=NOW)
    assert info["enabled"] is True and info["next"] is None
    assert "cannot be sent" in info["identity_error"]
    assert telemetry.set_enabled(s, False, now=NOW)["enabled"] is False
