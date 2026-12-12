import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-followup-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw import analyse, schedule  # noqa: E402,F401 - register reminder tables before creating the test database
from saw.collect.base import Me  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup, sync_all, sync_threads  # noqa: E402
from saw.knowledge import Feedback  # noqa: E402
from saw.models import Item, Thread  # noqa: E402

pytestmark = pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="unit tests need a SQLite database")

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add(Thread(key="t1", source="mail", title="Kestrel SOW", last_ts=NOW - timedelta(hours=2), status="waiting_on_me",
                     analysed_at=NOW - timedelta(hours=1), item_count=1, participants=[],
                     asks=[{"text": "Review the SOW for Kestrel", "from": "Jo", "due": "2026-11-12"}],
                     my_commitments=[{"text": "Send Leo the Kestrel solution page"}, {"text": "Book a call with Max"}],
                     their_commitments=[{"text": "Theo will send the reporting changes", "who": "Theo", "due": None}]))
        s.add(Item(id="i1", source="mail", thread_key="t1", sender_name="Jo", ts=NOW - timedelta(hours=2), body="SOW?",
                   participants=[]))
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


def rows(s, lst=None):
    q = s.query(Followup).order_by(Followup.id)
    return [r for r in q if lst is None or r.list == lst]


def test_sync_creates_one_row_per_item_and_is_idempotent(s):
    assert sync_all(s) == 4
    s.commit()
    got = {(r.list, r.text, r.person, r.state) for r in rows(s)}
    assert got == {("asks", "Review the SOW for Kestrel", "Jo", "open"),
                   ("mine", "Send Leo the Kestrel solution page", None, "open"),
                   ("mine", "Book a call with Max", None, "open"),
                   ("theirs", "Theo will send the reporting changes", "Theo", "open")}
    assert rows(s, "asks")[0].due == "2026-11-12" and rows(s, "theirs")[0].due is None
    assert sync_all(s) == 0  # nothing new: nothing written
    assert len(rows(s)) == 4


def test_rewording_keeps_the_row_and_its_state(s):
    sync_all(s)
    leo = rows(s, "mine")[0]
    leo.state, leo.decided_by = "done", "me"
    s.commit()
    t = s.get(Thread, "t1")
    t.my_commitments = [{"text": "Book a call with Max"}, {"text": "Send Leo the Kestrel solution page today"}]
    t.analysed_at = NOW
    sync_threads(s, [t])
    s.commit()
    mine = rows(s, "mine")
    assert len(mine) == 2
    assert mine[0].id == leo.id and mine[0].state == "done" and mine[0].text.endswith("page today")
    assert mine[0].position == 1 and mine[1].position == 0


def test_an_item_no_longer_listed_is_gone_until_it_comes_back(s):
    sync_all(s)
    ask = rows(s, "asks")[0]
    ask.state = "on_hold"
    t = s.get(Thread, "t1")
    t.asks, t.analysed_at = [], NOW
    sync_threads(s, [t])
    s.commit()
    assert rows(s, "asks")[0].gone_at is not None
    t.asks, t.analysed_at = [{"text": "Review the Kestrel SOW", "from": "Jo"}], NOW + timedelta(minutes=5)
    sync_threads(s, [t])
    s.commit()
    back = rows(s, "asks")
    assert len(back) == 1 and back[0].id == ask.id and back[0].gone_at is None and back[0].state == "on_hold"


def test_matching_is_one_to_one(s):
    t = s.get(Thread, "t1")
    t.my_commitments = [{"text": "Send the deck to Sophie"}, {"text": "Send the deck to Sophie"}]
    sync_threads(s, [t])
    s.commit()
    assert len(rows(s, "mine")) == 2
    t.my_commitments = [{"text": "Send the deck to Sophie"}]
    sync_threads(s, [t])
    s.commit()
    assert sum(1 for r in rows(s, "mine") if r.gone_at is None) == 1


def test_different_items_are_not_matched(s):
    sync_all(s)
    t = s.get(Thread, "t1")
    t.their_commitments = [{"text": "Anika will book the room", "who": "Anika"}]
    sync_threads(s, [t])
    s.commit()
    theirs = rows(s, "theirs")
    assert len(theirs) == 2 and theirs[0].gone_at is not None and theirs[1].text == "Anika will book the room"


@pytest.mark.parametrize("partial", [
    {},
    {"asks_of_me": [], "my_commitments": [], "their_commitments": []},
    {"asks_of_me": None, "my_commitments": [], "their_commitments": [], "decisions": []},
    {"asks_of_me": [None], "my_commitments": [{}], "their_commitments": [False], "decisions": [None]},
    {"asks_of_me": ["Review"], "my_commitments": [], "their_commitments": [], "decisions": []},
    {"asks_of_me": [], "my_commitments": [{"text": "  "}], "their_commitments": [], "decisions": []},
    {"asks_of_me": [], "my_commitments": [], "their_commitments": [{"text": True}], "decisions": []},
    {"asks_of_me": [], "my_commitments": [], "their_commitments": [], "decisions": [None]},
])
def test_incomplete_analysis_keeps_work_for_retry(s, monkeypatch, partial):
    t = s.get(Thread, "t1")
    t.analysis_source, t.analysis_version = "llm", analyse.ANALYSIS_VERSION
    t.analysed_count, t.item_count = 1, 2
    t.decisions = ["Approve the plan"]
    s.add(Item(id="i2", source="mail", thread_key=t.key, ts=NOW, body="Any news?", participants=[]))
    sync_all(s)
    s.commit()
    original = (t.asks, t.my_commitments, t.their_commitments, t.decisions, t.analysed_at)
    monkeypatch.setattr(settings, "llm_base_url", "https://model.example")
    monkeypatch.setattr(settings, "llm_api_key", "demo")
    monkeypatch.setattr(settings, "llm_model", "demo")
    me = Me(id="me", email="me@strantheavy.example", name="Me", given="Me")
    reply = {"status": "fyi", "summary": "An update", **partial}
    monkeypatch.setattr(analyse, "complete_json", lambda *_: reply)
    result = analyse.analyse_threads(s, me)
    s.commit()
    assert (t.asks, t.my_commitments, t.their_commitments, t.decisions, t.analysed_at) == original
    assert t.analysed_count == 1 and result["analysis_errors"] == 1
    assert all(r.gone_at is None for r in rows(s))

    reply.update(asks_of_me=[], my_commitments=[], their_commitments=[], decisions=[])
    assert analyse.analyse_threads(s, me)["analysed_llm"] == 1
    s.commit()
    assert t.analysed_count == 2 and not (t.asks or t.my_commitments or t.their_commitments or t.decisions)
    assert all(r.gone_at is not None for r in rows(s))


def test_analysis_accepts_dated_decisions_but_requires_their_text():
    reply = {"asks_of_me": [], "my_commitments": [], "their_commitments": [],
             "decisions": [{"text": "Approve the plan", "msg": "m1", "quote": "approved"}]}
    assert analyse._has_work_lists(reply)
    del reply["decisions"][0]["text"]
    assert not analyse._has_work_lists(reply)


def test_analysis_carries_decisions_forward(s, monkeypatch):
    sync_all(s)
    leo = rows(s, "mine")[0]
    leo.state = "done"
    t = s.get(Thread, "t1")
    t.item_count = 2  # a new message: analysis reads it again
    s.commit()
    monkeypatch.setattr(settings, "llm_base_url", "http://model")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_model", "m")
    monkeypatch.setattr(analyse, "_safe_complete", lambda system, user: ({
        "status": "waiting_on_me", "summary": "x", "importance": 3,
        "asks_of_me": [{"text": "Review the SOW for Kestrel", "from": "Jo"}],
        "my_commitments": [{"text": "Send Leo the Kestrel solution page"}, {"text": "Write up the notes"}],
        "their_commitments": [], "decisions": []}, None))
    analyse.analyse_threads(s, Me(id="me", email="me@strantheavy.example", name="Me", given="Me"))
    s.commit()
    mine = {r.text: r for r in rows(s, "mine")}
    assert mine["Send Leo the Kestrel solution page"].state == "done"
    assert mine["Write up the notes"].state == "open" and mine["Book a call with Max"].gone_at is not None
    assert all(r.gone_at is not None for r in rows(s, "theirs"))


@pytest.fixture()
def api(s):
    sync_all(s)
    s.add(Thread(key="t2", source="chat", title="Closed one", last_ts=NOW - timedelta(hours=3), status="done",
                 participants=[], asks=[{"text": "Approve the timesheet", "from": "Sam"}]))
    s.add(Thread(key="t3", source="chat", title="Old one", last_ts=NOW - timedelta(days=40), status="waiting_on_me",
                 participants=[], asks=[{"text": "Old ask", "from": "Sam"}]))
    s.commit()
    sync_all(s)
    s.commit()
    from api.main import app

    return TestClient(app)


def test_asks_reads_rows_with_ids(api):
    out = api.get("/api/asks?days=30").json()
    assert [a["text"] for a in out["asks"]] == ["Review the SOW for Kestrel"]
    a = out["asks"][0]
    assert a["from"] == "Jo" and a["due"] == "2026-11-12" and a["state"] == "open" and isinstance(a["id"], int)
    assert a["thread"] == "t1" and a["title"] == "Kestrel SOW" and a["source"] == "mail" and "copilot" in a
    assert [m["text"] for m in out["mine"]] == ["Send Leo the Kestrel solution page", "Book a call with Max"]
    assert out["theirs"][0]["who"] == "Theo" and "copilot" not in out["theirs"][0]
    assert out["hidden"]["mine"] == {"done": 0, "not_needed": 0, "on_hold": 0}


def test_patch_hides_the_item_and_teaches(api, s):
    out = api.get("/api/asks").json()
    fid = out["mine"][0]["id"]
    r = api.patch(f"/api/followups/{fid}", json={"state": "done"})
    assert r.status_code == 200 and r.json()["state"] == "done" and r.json()["decided_by"] == "me"
    out = api.get("/api/asks").json()
    assert [m["text"] for m in out["mine"]] == ["Book a call with Max"]
    assert out["hidden"]["mine"]["done"] == 1
    s.expire_all()
    fb = s.query(Feedback).filter(Feedback.kind == "followup").all()
    assert len(fb) == 1 and fb[0].detail["item"] == "Send Leo the Kestrel solution page"
    assert fb[0].detail["from"] == "open" and fb[0].detail["to"] == "done" and fb[0].detail["list"] == "I said I'd"
    # Re-analysis still listing it doesn't bring it back.
    t = s.get(Thread, "t1")
    t.analysed_at = NOW
    sync_threads(s, [t])
    s.commit()
    assert [m["text"] for m in api.get("/api/asks").json()["mine"]] == ["Book a call with Max"]
    # Today's counts leave it out too.
    assert api.get("/api/today").json()["counts"]["my_commitments"] == 1


def test_undo_straight_away_takes_back_the_feedback(api, s):
    fid = api.get("/api/asks").json()["asks"][0]["id"]
    api.patch(f"/api/followups/{fid}", json={"state": "not_needed"})
    r = api.patch(f"/api/followups/{fid}", json={"state": "open"})
    assert r.json()["state"] == "open"
    assert [a["id"] for a in api.get("/api/asks").json()["asks"]] == [fid]
    s.expire_all()
    assert s.query(Feedback).filter(Feedback.kind == "followup").count() == 0


def test_patch_rejects_unknown_state_and_item(api):
    fid = api.get("/api/asks").json()["asks"][0]["id"]
    assert api.patch(f"/api/followups/{fid}", json={"state": "maybe"}).status_code == 422
    assert api.patch("/api/followups/99999", json={"state": "done"}).status_code == 404


def test_item_done_and_undo_preserve_the_rest_of_the_conversation(api):
    before = api.get("/api/asks").json()
    ask = before["asks"][0]
    action = api.patch(f"/api/followups/{ask['id']}", json={"state": "done"}).json()["action_id"]
    after = api.get("/api/asks").json()
    assert after["asks"] == []
    for kind in ("mine", "theirs"):
        assert after[kind] == before[kind] and after[kind]
    assert api.post(f"/api/actions/{action}/undo").status_code == 200
    restored = api.get("/api/asks").json()
    for kind in ("asks", "mine", "theirs"):
        assert restored[kind] == before[kind]


def test_closing_the_conversation_still_hides_its_items(api):
    api.patch("/api/threads/t1", json={"status": "done"})
    out = api.get("/api/asks").json()
    assert out["asks"] == [] and out["mine"] == [] and out["theirs"] == []


def test_rows_for_deleted_conversations_are_cleared(s):
    sync_all(s)
    s.commit()
    s.query(Thread).filter(Thread.key == "t1").delete()
    s.commit()
    sync_all(s)
    s.commit()
    assert rows(s) == []


def test_topic_item_change_and_undo_leave_its_sibling_open(s):
    from api.main import app

    sync_all(s)
    s.commit()
    api = TestClient(app)

    def promises():
        return [row["id"] for row in api.get("/api/projects/0").json()["loops"]["mine"]]

    first, second = promises()
    for state in ("done", "on_hold"):
        action = api.patch(f"/api/followups/{first}", json={"state": state}).json()["action_id"]
        assert promises() == [second]
        assert api.post(f"/api/actions/{action}/undo").is_success
        assert promises() == [first, second]
        assert api.get("/api/projects/0").json()["threads"][0]["status"] == "waiting_on_me"


def test_v3_refresh_keeps_work_on_timeout_and_only_backfills_decision_dates(s, monkeypatch):
    t = s.get(Thread, "t1")
    t.analysis_source, t.analysis_version, t.analysed_count = "llm", 3, t.item_count
    t.decisions = ["Approve the plan"]
    t.summary = "The plan was approved."
    s.get(Item, "i1").body = "We approved the plan."
    sync_all(s)
    s.commit()
    original = (t.asks, t.my_commitments, t.their_commitments, t.decisions, t.summary, t.analysed_at)
    monkeypatch.setattr(settings, "llm_base_url", "https://model.example")
    monkeypatch.setattr(settings, "llm_api_key", "demo")
    monkeypatch.setattr(settings, "llm_model", "demo")
    me = Me(id="me", email="me@strantheavy.example", name="Me", given="Me")

    def timeout(*args):
        raise TimeoutError("Timed out")

    monkeypatch.setattr(analyse, "complete_json", timeout)
    assert analyse.analyse_threads(s, me)["analysis_errors"] == 1
    s.commit()
    assert (t.asks, t.my_commitments, t.their_commitments, t.decisions, t.summary, t.analysed_at) == original
    assert t.analysis_version == 3 and all(r.gone_at is None for r in rows(s))

    def date_only(system, prompt):
        assert "Approve the plan" in prompt
        return {"decisions": [{"text": "Approve the plan", "msg": "m1", "quote": "approved the plan"},
                              {"text": "Extra", "msg": "m1", "quote": "the plan"}], "asks_of_me": []}

    monkeypatch.setattr(analyse, "complete_json", date_only)
    assert analyse.analyse_threads(s, me)["analysed_llm"] == 1
    s.commit()
    assert t.analysis_version == 4 and set(t.meta["decision_dates"]) == {"Approve the plan"}
    assert (t.asks, t.my_commitments, t.their_commitments, t.decisions, t.summary, t.analysed_at) == original
    assert all(r.gone_at is None for r in rows(s))


def test_v3_without_decisions_needs_no_refresh_call(s, monkeypatch):
    t = s.get(Thread, "t1")
    t.analysis_source, t.analysis_version, t.analysed_count = "llm", 3, t.item_count
    monkeypatch.setattr(settings, "llm_base_url", "https://model.example")
    monkeypatch.setattr(settings, "llm_api_key", "demo")
    monkeypatch.setattr(settings, "llm_model", "demo")
    monkeypatch.setattr(analyse, "complete_json", lambda *_: pytest.fail("No decisions to date"))
    analyse.analyse_threads(s, Me(id="me", email="me@strantheavy.example", name="Me", given="Me"))
    assert t.analysis_version == 4 and t.asks[0]["text"] == "Review the SOW for Kestrel"
