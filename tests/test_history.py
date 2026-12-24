import os
import re
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-history-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import crimes, history  # noqa: E402
from saw.crimes import NameCrime  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Item, Thread  # noqa: E402
from saw.text import iso_z  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)
RETENTION = NOW - timedelta(days=30)  # chat search finds nothing older than this


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def z(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


MAIL = [
    {"id": "m-new", "subject": "Already collected", "days": 3},
    {"id": "m-40", "subject": "Kickoff", "days": 40, "body": "Let's demo CoPilot CoWork next week."},
    {"id": "m-45", "subject": "Re: Kickoff", "days": 45, "body": "Sounds good."},
    {"id": "m-70", "subject": "Too old", "days": 70, "body": "Before the target date."},
]
CHAT_MSGS = {
    "c-recent": [("r1", 1), ("r2", 35)],
    "c-found": [("f1", 20), ("f2", 50), ("f3", 80)],
}


class FakeClient:
    def __init__(self, *_a, **_k):
        self.calls = 0
        self.log: list[tuple[str, str]] = []

    def close(self):
        pass

    def call(self, server, tool, args=None):
        self.calls += 1
        self.log.append((server, tool))
        args = args or {}
        if tool == "GetMyDetails":
            return {"id": "u-me", "mail": "me@corp.com", "displayName": "Pat Me", "givenName": "Pat"}
        if tool == "SearchMessagesQueryParameters":
            q = args["queryParameters"]
            lo = datetime.strptime(re.search(r"ge (\S+?Z)", q).group(1), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            m = re.search(r"lt (\S+?Z)", q)
            hi = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if m else NOW
            return {"value": [self._mail(x) for x in MAIL if lo <= ago(x["days"]) < hi]}
        if tool == "ListChats":
            return {"chats": [{"id": "c-recent", "lastMessagePreview": {"createdDateTime": z(ago(1))}}]}
        if tool == "SearchTeamMessagesQueryParameters":
            lo, hi = re.findall(r"sent[<>]=?(\S+?Z)", args["queryString"])
            lo, hi = (datetime.strptime(x, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) for x in (lo, hi))
            hits = [{"resource": {"chatId": "chan", "channelIdentity": {"teamId": "t"}}}]
            if lo <= ago(20) < hi and lo >= RETENTION:
                hits.append({"resource": {"chatId": "c-found"}})
            if lo <= ago(5) < hi:
                hits.append({"resource": {"chatId": "c-stale"}})
            return {"value": [{"hitsContainers": [{"hits": hits, "total": len(hits), "moreResultsAvailable": False}]}]}
        if tool == "GetChat":
            last = ago(200) if args["chatId"] == "c-stale" else ago(1)
            return {"id": args["chatId"], "topic": f"Topic {args['chatId']}", "lastUpdatedDateTime": z(last)}
        if tool == "ListChatMembers":
            return {"members": [{"userId": "u-me", "displayName": "Pat Me", "email": "me@corp.com"},
                                {"userId": "u-sam", "displayName": "Sam Cust", "email": "sam@customer.com"}]}
        if tool == "ListChatMessages":
            msgs = CHAT_MSGS.get(args["chatId"], [])
            return {"messages": [
                {"id": mid, "createdDateTime": z(ago(d)), "from": {"id": "u-sam", "displayName": "Sam Cust"},
                 "body": {"content": f"<p>Chat {mid} about Sharepoint</p>"}}
                for mid, d in sorted(msgs, key=lambda x: x[1])
            ], "hasMoreResults": False}
        raise AssertionError(f"unexpected tool {tool}")

    @staticmethod
    def _mail(x):
        return {
            "id": x["id"], "subject": x["subject"], "receivedDateTime": z(ago(x["days"])),
            "from": {"emailAddress": {"name": "Sam Cust", "address": "sam@customer.com"}},
            "toRecipients": [{"emailAddress": {"name": "Pat Me", "address": "me@corp.com"}}],
            "conversationId": "conv-kickoff" if "Kickoff" in x["subject"] else x["id"],
            "uniqueBody": {"contentType": "text", "content": x.get("body", "Hello")},
        }


@pytest.fixture()
def fake(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    client = FakeClient()
    monkeypatch.setattr(history, "m365_client", lambda *_a, **_k: client)
    monkeypatch.setattr(history, "now", lambda: NOW)
    monkeypatch.setattr(crimes, "_fetch_site", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    with SessionLocal() as s:
        s.add(Item(id="mail:m-new", source="mail", thread_key="mail:m-new", title="Already collected",
                   from_me=False, participants=[], ts=ago(3), meta={}, automated=False))
        s.commit()
    return client


def test_backfill_runs_every_phase_to_the_target(fake):
    with SessionLocal() as s:
        history.request(s, 60)
        s.commit()
    assert history.pending()
    st = history.run_slice(budget_seconds=60)
    assert st["status"] == "done" and st["phase"] == "done"
    assert not history.pending()

    with SessionLocal() as s:
        ids = {i for (i,) in s.query(Item.id)}
        assert {"mail:m-40", "mail:m-45"} <= ids and "mail:m-70" not in ids
        # Found by search inside chat retention, then fetched all the way back to the target.
        assert {"chat:c-found:f1", "chat:c-found:f2", "chat:c-recent:r1", "chat:c-recent:r2"} <= ids
        assert "chat:c-found:f3" not in ids
        assert not any(i.startswith("chat:c-stale") or i.startswith("chat:chan") for i in ids)
        assert s.get(Thread, "mail:conv-kickoff") is not None
        assert s.get(Thread, "chat:c-found").title == "Topic c-found"
        variants = {v for (v,) in s.query(NameCrime.variant)}
        assert {"CoPilot", "CoWork", "Sharepoint"} <= variants

    stats = st["stats"]
    assert stats["chats_fetched"] == 2 and stats["chats_out_of_range"] == 1
    # Discovery stops after four empty weeks past chat retention instead of searching all 60 days.
    assert stats["search_pages"] < 30
    assert stats["proxy_calls"] == fake.calls - 1  # identity lookup happens before the first step
    p = history.progress(st)["progress"]
    assert p == {"mail": 1.0, "discover": 1.0, "chats": 1.0}


def test_backfill_resumes_and_respects_budget(fake):
    with SessionLocal() as s:
        history.request(s, 60)
        s.commit()
    st = history.run_slice(budget_seconds=0)
    assert st["status"] == "running" and st["phase"] == "mail" and st["mail_floor"] == iso_z(ago(3))
    st = history.run_slice(budget_seconds=60)
    assert st["status"] == "done"


def test_cancel_stops_the_backfill(fake):
    with SessionLocal() as s:
        history.request(s, 60)
        history.cancel(s)
        s.commit()
    assert not history.pending()
    with SessionLocal() as s:
        assert history.current(s)["status"] == "cancelled"
    assert history.run_slice()["status"] == "cancelled"
    assert fake.calls == 0


def test_errors_back_off_then_give_up(fake, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("proxy down")

    monkeypatch.setitem(history.STEPS, "mail", boom)
    with SessionLocal() as s:
        history.request(s, 60)
        s.commit()
    for i in range(1, history.MAX_CONSECUTIVE_ERRORS):
        st = history.run_slice()
        assert st["status"] == "running" and st["consecutive_errors"] == i
    st = history.run_slice()
    assert st["status"] == "error" and st["last_error"] == "mail: proxy down"


@pytest.mark.parametrize("item_id, fail_at", [
    ("mail:m-40", "scan_crimes"),
    ("chat:c-recent:r1", "scan_crimes"),
    ("mail:m-40", "set_state"),  # saving progress must be part of the same transaction
])
def test_backfill_retries_items_rolled_back_after_fetch(fake, monkeypatch, item_id, fail_at):
    with SessionLocal() as s:
        history.request(s, 60)
        s.commit()

    original = getattr(history, fail_at)

    def fail_after_flush(s, *args):
        if s.get(Item, item_id) is not None:
            raise RuntimeError("interrupted while processing history")
        return original(s, *args)

    with monkeypatch.context() as patch:
        patch.setattr(history, fail_at, fail_after_flush)
        st = history.run_slice()
    assert st["status"] == "running" and st["consecutive_errors"] == 1
    if item_id.startswith("chat:"):
        assert st["chat_failures"] == {"c-recent": 1}
    with SessionLocal() as s:
        assert s.get(Item, item_id) is None

    st = history.run_slice()
    assert st["status"] == "done"
    with SessionLocal() as s:
        assert s.get(Item, item_id) is not None
    assert st["stats"]["mail_stored"] == 2
    assert st["stats"]["chats_fetched"] == 2
    assert st["stats"]["proxy_calls"] == fake.calls - 1


def test_new_request_continues_from_previous_mail_floor(fake, monkeypatch):
    with SessionLocal() as s:
        history.request(s, 30)
        s.commit()
    history.run_slice()
    monkeypatch.setattr(history, "now", lambda: NOW + timedelta(seconds=5))
    with SessionLocal() as s:
        history.request(s, 60)
        st = history.current(s)
        s.commit()
    assert st["status"] == "running" and st["mail_floor"] == iso_z(ago(30))


def test_api(fake):
    from api.main import app

    c = TestClient(app)
    assert c.get("/api/history").json() is None
    r = c.post("/api/history", json={"days": 365}).json()
    assert r["status"] == "running" and r["days"] == 365 and "chats_todo" not in r
    assert 0 < r["progress"]["mail"] < 0.1  # the last two weeks are already collected
    assert c.post("/api/history", json={"days": 5}).status_code == 422
    assert c.post("/api/history/cancel").json()["status"] == "cancelled"


def test_a_failing_chat_is_skipped_not_fatal(fake, monkeypatch):
    real = history._chat_step

    def flaky(ctx, st):
        if st["chats_todo"] and st["chats_todo"][0] == "c-recent":
            raise ValueError("value too long for type character varying(128)")
        return real(ctx, st)

    monkeypatch.setitem(history.STEPS, "chats", flaky)
    with SessionLocal() as s:
        history.request(s, 60)
        s.commit()
    st = history.run_slice(budget_seconds=60)
    while st["status"] == "running":
        st = history.run_slice(budget_seconds=60)
    assert st["status"] == "done" and st["stats"]["chats_failed"] == 1 and st["stats"]["chats_fetched"] == 1
    with SessionLocal() as s:
        assert s.get(Item, "chat:c-found:f1") and not s.get(Item, "chat:c-recent:r1")
