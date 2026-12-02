import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-actions-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw.actions import ActionLog, record  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup, decide, sync_all  # noqa: E402
from saw.knowledge import Feedback, _material  # noqa: E402
from saw.models import Thread  # noqa: E402

pytestmark = pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="unit tests need a SQLite database")

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add(Thread(key="t1", source="mail", title="Kestrel SOW", last_ts=NOW - timedelta(hours=2), status="waiting_on_me",
                     analysed_at=NOW - timedelta(hours=1), item_count=1, participants=[],
                     asks=[{"text": "Review the SOW for Kestrel", "from": "Jo"}],
                     my_commitments=[{"text": "Send Leo the Kestrel solution page"}],
                     their_commitments=[{"text": "Theo will send the reporting changes", "who": "Theo"}]))
        s.commit()
        sync_all(s)
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


@pytest.fixture()
def client(s):
    from api.main import app

    return TestClient(app)


def fid(s, text):
    return s.query(Followup).filter(Followup.text == text).one().id


def state(s, i):
    s.expire_all()
    return s.get(Followup, i).state


def followup_feedback(s):
    s.expire_all()
    return [f.detail for f in s.query(Feedback).filter(Feedback.kind == "followup").order_by(Feedback.id)]


def test_marking_an_item_is_logged_and_listed(s, client):
    i = fid(s, "Review the SOW for Kestrel")
    r = client.patch(f"/api/followups/{i}", json={"state": "done"}).json()
    assert r["action_id"]
    got = client.get("/api/actions").json()
    assert got["total"] == 1 and not got["has_more"]
    a = got["actions"][0]
    assert a["id"] == r["action_id"] and a["actor"] == "me" and a["action"] == "changed"
    assert (a["from_state"], a["to_state"]) == ("open", "done") and a["can_undo"] and a["undone_by"] is None
    assert a["item"] == {"id": i, "text": "Review the SOW for Kestrel", "list": "asks", "list_label": "Asked of me",
                         "thread": "t1", "title": "Kestrel SOW", "source": "mail", "state": "done", "gone": False,
                         "exists": True}
    # Setting the same state again logs nothing.
    assert client.patch(f"/api/followups/{i}", json={"state": "done"}).json()["action_id"] is None
    assert client.get("/api/actions").json()["total"] == 1


def test_undo_restores_and_undoing_the_undo_redoes(s, client):
    i = fid(s, "Send Leo the Kestrel solution page")
    first = client.patch(f"/api/followups/{i}", json={"state": "not_needed"}).json()["action_id"]
    u = client.post(f"/api/actions/{first}/undo")
    assert u.status_code == 200, u.text
    u = u.json()
    assert u["action"] == "undone" and u["about_id"] == first and (u["from_state"], u["to_state"]) == ("not_needed", "open")
    assert state(s, i) == "open"
    listed = {a["id"]: a for a in client.get("/api/actions").json()["actions"]}
    assert listed[first]["undone_by"] == u["id"] and not listed[first]["can_undo"] and listed[u["id"]]["can_undo"]
    # Undo straight away takes back the feedback too: the learning sees nothing.
    assert followup_feedback(s) == []
    redo = client.post(f"/api/actions/{u['id']}/undo").json()
    assert redo["action"] == "undone" and redo["to_state"] == "not_needed" and state(s, i) == "not_needed"
    # The first entry can be undone again while the item is as it left it, and not once it's moved on.
    assert client.post(f"/api/actions/{first}/undo").status_code == 200
    assert state(s, i) == "open"
    assert client.post(f"/api/actions/{first}/undo").status_code == 409


def test_undo_refuses_once_the_item_has_moved_on(s, client):
    i = fid(s, "Review the SOW for Kestrel")
    first = client.patch(f"/api/followups/{i}", json={"state": "done"}).json()["action_id"]
    client.patch(f"/api/followups/{i}", json={"state": "on_hold"})
    r = client.post(f"/api/actions/{first}/undo")
    assert r.status_code == 409 and "changed since" in r.json()["detail"]
    assert state(s, i) == "on_hold"
    assert client.post("/api/actions/999/undo").status_code == 404


def test_change_to_another_state(s, client):
    i = fid(s, "Theo will send the reporting changes")
    first = client.patch(f"/api/followups/{i}", json={"state": "done"}).json()["action_id"]
    r = client.post(f"/api/actions/{first}/change", json={"state": "on_hold"})
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["action"] == "changed" and r["about_id"] == first and (r["from_state"], r["to_state"]) == ("done", "on_hold")
    assert state(s, i) == "on_hold"
    assert client.post(f"/api/actions/{first}/change", json={"state": "on_hold"}).status_code == 400
    assert client.post(f"/api/actions/{first}/change", json={"state": "nonsense"}).status_code == 422


def test_explain_keeps_the_note_and_tells_the_learning(s, client):
    i = fid(s, "Review the SOW for Kestrel")
    first = client.patch(f"/api/followups/{i}", json={"state": "not_needed"}).json()["action_id"]
    r = client.post(f"/api/actions/{first}/explain", json={"note": "  Jo sorted it on the call  "})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == first and r.json()["note"] == "Jo sorted it on the call"
    s.expire_all()
    ex = s.query(ActionLog).filter(ActionLog.action == "explained").one()
    assert ex.about_id == first and ex.note == "Jo sorted it on the call" and ex.followup_id == i
    fb = followup_feedback(s)[-1]
    assert fb["explanation"] == "Jo sorted it on the call" and fb["item"] == "Review the SOW for Kestrel"
    assert (fb["from"], fb["to"], fb["list"], fb["by"]) == ("open", "no longer needed", "Asked of me", "me")
    # Explanations are shown on the entry they explain, so the list leaves them out unless asked.
    assert [a["action"] for a in client.get("/api/actions").json()["actions"]] == ["changed"]
    assert client.get("/api/actions?action=explained").json()["total"] == 1
    assert client.post(f"/api/actions/{first}/explain", json={"note": "  "}).status_code == 422
    # The nightly learning sees the reason.
    with SessionLocal() as s2:
        text, _ = _material(s2, NOW - timedelta(days=1), datetime.now(timezone.utc) + timedelta(days=1), True)
        assert 'my reason: "Jo sorted it on the call"' in text


def test_explain_works_after_the_item_has_gone(s, client):
    i = fid(s, "Send Leo the Kestrel solution page")
    first = client.patch(f"/api/followups/{i}", json={"state": "done"}).json()["action_id"]
    # The conversation goes, and its items with it.
    s.query(Thread).filter(Thread.key == "t1").delete()
    s.commit()
    sync_all(s)
    s.commit()
    s.expire_all()
    assert s.get(Followup, i) is None and s.get(ActionLog, first).followup_id is None
    a = client.get("/api/actions").json()["actions"][0]
    assert a["item"]["text"] == "Send Leo the Kestrel solution page" and a["item"]["title"] == "Kestrel SOW"
    assert a["item"]["exists"] is False and a["item"]["gone"] and a["item"]["thread"] is None and not a["can_undo"]
    assert client.post(f"/api/actions/{first}/undo").status_code == 410
    assert client.post(f"/api/actions/{first}/change", json={"state": "open"}).status_code == 410
    r = client.post(f"/api/actions/{first}/explain", json={"note": "Already sent last week"})
    assert r.status_code == 200, r.text
    fb = followup_feedback(s)[-1]
    assert fb["explanation"] == "Already sent last week" and fb["item"] == "Send Leo the Kestrel solution page"
    assert fb["title"] == "Kestrel SOW"


def test_explain_when_the_analysis_no_longer_lists_it(s, client):
    i = fid(s, "Theo will send the reporting changes")
    first = client.patch(f"/api/followups/{i}", json={"state": "on_hold"}).json()["action_id"]
    t = s.get(Thread, "t1")
    t.their_commitments = []
    s.commit()
    sync_all(s)
    s.commit()
    a = client.get("/api/actions").json()["actions"][0]
    assert a["item"]["gone"] is True and a["item"]["exists"] is True and a["item"]["thread"] == "t1"
    assert client.post(f"/api/actions/{first}/explain", json={"note": "Theo's away"}).status_code == 200
    assert followup_feedback(s)[-1]["explanation"] == "Theo's away"


def test_filters_and_paging(s, client):
    a, m, t = (fid(s, x) for x in ("Review the SOW for Kestrel", "Send Leo the Kestrel solution page",
                                   "Theo will send the reporting changes"))
    client.patch(f"/api/followups/{a}", json={"state": "done"})
    client.patch(f"/api/followups/{m}", json={"state": "on_hold"})
    # Something WorkStation did itself (later steps), with its reason and evidence.
    f = s.get(Followup, t)
    record(s, "tidied", "workstation", f, "open", "done", reason="Theo sent them",
           evidence=[{"quote": "Here are the reporting changes", "who": "Theo", "when": NOW.isoformat(),
                      "thread_key": "t1", "title": "Kestrel SOW"}])
    s.commit()
    got = client.get("/api/actions").json()
    assert got["total"] == 3 and got["actions"][0]["action"] == "tidied"
    assert got["actions"][0]["evidence"][0]["who"] == "Theo" and got["actions"][0]["reason"] == "Theo sent them"
    assert [x["item"]["list"] for x in client.get("/api/actions?list=mine").json()["actions"]] == ["mine"]
    assert [x["actor"] for x in client.get("/api/actions?who=workstation").json()["actions"]] == ["workstation"]
    assert client.get("/api/actions?who=me").json()["total"] == 2
    assert client.get("/api/actions?action=tidied").json()["total"] == 1
    p1 = client.get("/api/actions?limit=2").json()
    p2 = client.get("/api/actions?limit=2&offset=2").json()
    assert p1["has_more"] and not p2["has_more"] and len(p1["actions"]) == 2 and len(p2["actions"]) == 1
    assert {x["id"] for x in p1["actions"]}.isdisjoint({x["id"] for x in p2["actions"]})


def test_what_workstation_decides_is_logged_as_workstation(s):
    f = s.get(Followup, fid(s, "Review the SOW for Kestrel"))
    e = decide(s, f, "done", by="auto", action="tidied", reason="Sent", evidence=[{"quote": "Done"}])
    s.commit()
    assert e.actor == "workstation" and e.action == "tidied" and e.reason == "Sent" and e.subject["title"] == "Kestrel SOW"
    assert followup_feedback(s) == []  # only what I decide is feedback; explaining it adds one
    assert decide(s, f, "done") is None


def test_undo_of_workstation_action_records_my_correction(s, client):
    f = s.get(Followup, fid(s, "Review the SOW for Kestrel"))
    e = decide(s, f, "done", by="auto", action="tidied", reason="Sent")
    s.commit()
    u = client.post(f"/api/actions/{e.id}/undo").json()
    assert u["actor"] == "me" and u["to_state"] == "open"
    fb = followup_feedback(s)
    assert len(fb) == 1 and (fb[0]["from"], fb[0]["to"]) == ("done", "open")
