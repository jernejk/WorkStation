import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-check-test.db")

from fastapi.testclient import TestClient  # noqa: E402
from api import main  # noqa: E402

from saw import followup_check as fc  # noqa: E402
from saw import followup_rules as rules  # noqa: E402
from saw.actions import ActionLog  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.followup import Followup, sync_threads  # noqa: E402
from saw.followup_evidence import MAX_PLAIN, candidates, keywords, load_pool, passage, target  # noqa: E402
from saw.models import Event, Item, Thread  # noqa: E402
from saw.state import set_state  # noqa: E402

NOW = datetime(2026, 11, 10, 1, 0, tzinfo=timezone.utc)
ME = {"email": "loryan@example.com", "name": "Loryan Strant", "given": "Loryan"}


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def person(name):
    return {"name": name, "email": name.split()[0].lower() + "@example.com"}


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        set_state(s, "me", ME)
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


@pytest.fixture()
def model_on(monkeypatch):
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: True))


n = {"i": 0}


def msg(s, key, ts, body, sender="Loryan Strant", people=(), title=None):
    """One message; from me unless someone else sent it. A conversation is made for it if there isn't one."""
    n["i"] += 1
    mine = sender == "Loryan Strant"
    parts = [person(p) for p in people] + [{"name": "Loryan Strant", "email": ME["email"]}]
    if s.get(Thread, key) is None:
        s.add(Thread(key=key, source="email", title=title or key, last_ts=ts, status="unknown", participants=parts,
                     item_count=1))
    s.add(Item(id=f"m{n['i']}", source="email", thread_key=key, from_me=mine, sender_name=sender,
               sender_email=None if mine else person(sender)["email"], participants=parts, ts=ts, body=body))
    s.flush()


def listed(s, key, said, people, mine=(), asks=(), theirs=(), client_id=None, source_body=None):
    """A conversation with things listed from it, said in a message at `said` and analysed ten minutes later."""
    text = (mine or asks or theirs)[0]
    text = text if isinstance(text, str) else text["text"]
    who = asks[0].get("from") if asks and isinstance(asks[0], dict) else "Loryan Strant"
    msg(s, key, said, source_body or text, sender=who, people=people)
    t = s.get(Thread, key)
    t.analysed_at, t.last_ts, t.status, t.client_id = said + timedelta(minutes=10), said, "waiting_on_me", client_id
    t.my_commitments = [m if isinstance(m, dict) else {"text": m} for m in mine]
    t.asks, t.their_commitments = list(asks), list(theirs)
    sync_threads(s, [t], said)
    s.commit()
    return t


def row(s, text):
    s.expire_all()
    return s.query(Followup).filter(Followup.text.like(f"{text}%")).one()


def stub(expect: dict, calls: list):
    """A stand-in for the model: for an item whose wording contains a key, if the evidence contains the expected
    words, answers with that verdict, citing that evidence."""

    def complete(system, user):
        data = json.loads(user)
        calls.append(data)
        out = []
        for it in data["items"]:
            hit = next(((v, words) for k, (v, words) in expect.items() if k in it["text"]), None)
            ev = [e["id"] for e in it["evidence"] if hit and hit[1] in (e["text"] or "")]
            if hit and ev:
                out.append({"id": it["id"], "verdict": hit[0], "reason": f"You did it ({hit[1]}).", "evidence": ev,
                            "confidence": "high", "same_as": None})
            else:
                out.append({"id": it["id"], "verdict": "unclear", "reason": "", "evidence": [], "confidence": "low"})
        return {"items": out}

    return complete


# --- Loryan's ground truth (plan.md, 10 Nov) ------------------------------------------------------------------------

RHYS = "Join a call with Rhys about Station @ Work tomorrow."
SOPHIE = "Send the Cowork doc to Sophie before Monday."
LEO = "Show Leo the Kestrel solution."
JD = "Try to review the Job Description App today; timing is tentative."
DANA = "Update Dana on Transport staffing."
MAX = "Reply to Max: the security work waits on permissions."
DEPLOY = "Try to get on a call with Max to help with deployment directly."
PROTO = "Try to get a working Transport prototype ready by the afternoon"
THEO = "Join a call with Theo about the Kestrel reporting changes tomorrow."

EXPECT = {
    "Cowork doc": ("done", "v1.3.0"),
    "Show Leo": ("done", "page for the Kestrel solution"),
    "Dana": ("done", "Dana know"),
    "Reply to Max": ("done", "waiting on the permissions"),
    "deployment": ("not_needed", "No need for a call"),
    "prototype": ("done", "prototype is up"),
    "Theo": ("done", "Kestrel Reporting changes"),
    "Rhys": ("done", "Rhys"),  # would say done if anything about Rhys turned up
    "Job Description": ("done", "Job Description"),
}


def seed_ground_truth(s):
    listed(s, "rhys", utc(2026, 10, 28, 2), ["Rhys Carter"], mine=[{"text": RHYS, "due": "2026-10-29"}])
    listed(s, "sophie-chat", utc(2026, 11, 5, 3), ["Sophie Tran"], mine=[SOPHIE])
    msg(s, "sophie-guides", utc(2026, 11, 6, 2), "Hi Sophie, attached are the guides and release notes for v1.3.0.",
        people=["Sophie Tran"], title="Kestrel guides")
    listed(s, "leo-chat", utc(2026, 11, 3, 1), ["Leo Burns"], mine=[LEO])
    msg(s, "leo-chat", utc(2026, 11, 3, 6), "Here's the page for the Kestrel solution: https://example.com/kestrel",
        people=["Leo Burns"])
    listed(s, "jd", utc(2026, 11, 3, 0), ["Eleanor Ngo"], mine=[{"text": JD, "due": "2026-11-03"}])
    listed(s, "dhil", utc(2026, 11, 2, 1), ["Dana Price"],
           asks=[{"text": DANA, "from": "Dana Price"}], source_body="Can you update me on Transport staffing?")
    msg(s, "nikhil", utc(2026, 11, 4, 3), "I've let Dana know where we are with the Transport staffing plan.",
        people=["Nikhil Kapoor"], title="Nikhil")
    listed(s, "max-chat", utc(2026, 11, 4, 1), ["Max Jordan"], mine=[MAX])
    msg(s, "max-email", utc(2026, 11, 6, 4), "Max, the security changes are waiting on the permissions being granted "
        "in the tenant. I'll pick them up once they are.", people=["Max Jordan"], title="Security changes")
    listed(s, "max-deploy", utc(2026, 11, 5, 1), ["Max Jordan"], mine=[DEPLOY])
    msg(s, "kestrel-deploy", utc(2026, 11, 7, 2), "All deployed now and the deployment is working. No need for a call.",
        sender="Max Jordan", people=["Max Jordan"], title="Kestrel deployment")
    listed(s, "transport", utc(2026, 11, 2, 0), ["Nikhil Kapoor"], mine=[PROTO])
    msg(s, "transport-team", utc(2026, 11, 2, 5), "The Transport prototype is up, screenshots attached.",
        people=["Nikhil Kapoor", "Aria Patil"], title="Transport team")
    listed(s, "theo", utc(2026, 11, 4, 2), ["Theo Grant"], mine=[{"text": THEO, "due": "2026-11-05"}])
    s.add(Event(id="ev-theo", subject="Kestrel Reporting changes", start=utc(2026, 11, 6, 3), end=utc(2026, 11, 6, 4),
                attendees=[person("Theo Grant"), person("Anika Rai"), {"name": "Loryan Strant", "email": ME["email"]}]))
    # noise: the same people about other things
    msg(s, "rhys-other", utc(2026, 11, 3, 2), "Thanks for the lunch.", sender="Eleanor Ngo", people=["Eleanor Ngo"])
    s.commit()


def test_ground_truth(s, model_on, monkeypatch):
    # The list is checked on Tuesday here. In Los Angeles the same instant is still Monday.
    monkeypatch.setattr(settings, "timezone", "Australia/Brisbane")
    seed_ground_truth(s)
    rules.apply(s, s.query(Followup).all(), NOW)
    s.commit()
    calls = []
    stats = fc.check(s, s.query(Followup).all(), NOW, complete=stub(EXPECT, calls))["stats"]
    s.commit()
    assert stats["proposed"] == 7 and stats["model_calls"] == len(calls) == 1
    for text, verdict, words in ((SOPHIE, "done", "v1.3.0"), (LEO, "done", "page for the Kestrel"),
                                 (DANA, "done", "Dana know"), (MAX, "done", "waiting on the permissions"),
                                 (PROTO, "done", "prototype is up"), (DEPLOY, "not_needed", "No need for a call"),
                                 (THEO, "done", "Kestrel Reporting changes")):
        f = row(s, text)
        assert (f.state, f.decided_by, f.proposal["verdict"]) == ("proposed", "auto", verdict), text
        assert f.proposal["confidence"] == "high" and f.proposal["evidence_hash"]
        assert f.proposal["prompt_version"] == f.proposal["check"]["prompt_version"] == fc.PROMPT_VERSION
        assert any(words in e["quote"] for e in f.proposal["evidence"]), text
        # the evidence says who and when, and links its conversation
        assert all(e["when"] and e["who"] for e in f.proposal["evidence"])
    assert row(s, MAX).proposal["evidence"][0]["thread_key"] == "max-email"  # a different conversation
    assert row(s, THEO).proposal["evidence"][0]["kind"] == "meeting"  # the meeting the rules found
    assert row(s, SOPHIE).proposal["was"] == "overdue"  # replaced the rules' question
    # 1 and 4 have nothing to show for them: still the rules' questions
    assert row(s, RHYS).proposal["verdict"] == "did_it_happen"
    assert row(s, JD).proposal["verdict"] == "overdue"
    # nothing is closed without me
    assert s.query(Followup).filter(Followup.state.in_(("done", "not_needed", "on_hold", "tidied", "merged"))).count() == 0
    logged = s.query(ActionLog).filter(ActionLog.action == "proposed", ActionLog.actor == "workstation",
                                       ActionLog.followup_id == row(s, LEO).id).one()
    assert logged.to_state == "proposed" and "page for the Kestrel" in logged.evidence[0]["quote"]
    # nothing changed: nothing is asked again
    assert fc.check(s, s.query(Followup).all(), NOW, complete=stub(EXPECT, calls))["stats"]["model_calls"] == 0
    # the rules leave the proposals alone
    rules.apply(s, s.query(Followup).all(), NOW)
    assert row(s, SOPHIE).proposal["verdict"] == "done"


def test_prompt_has_my_corrections_and_evidence(s, model_on):
    from saw.knowledge import Feedback

    seed_ground_truth(s)
    s.add(Feedback(kind="followup", thread_key="x", detail={"item": "Send the deck", "list": "I said I'd",
                                                             "from": "asked about", "to": "open",
                                                             "explanation": "Sending a link isn't the same as presenting."}))
    s.commit()
    rows = [row(s, MAX)]
    system, user = fc.prompt(s, fc.prepare(s, rows, NOW), NOW)
    assert "presenting" in system and "Loryan" in system
    item = json.loads(user)["items"][0]
    assert item["id"] == rows[0].id and item["evidence"][0]["id"] == f"{rows[0].id}.1"
    assert any("Fri 6 Nov" in e["when"] for e in item["evidence"])


def test_model_off_or_failing_proposes_nothing(s, monkeypatch):
    seed_ground_truth(s)
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: False))
    called = []
    monkeypatch.setattr(fc, "_complete", lambda system, user: called.append(1))
    assert fc.run(s, NOW) == {} and not called
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: True))

    def broken(system, user):
        raise RuntimeError("model down")

    monkeypatch.setattr(fc, "_complete", broken)
    out = fc.run(s, NOW)
    s.commit()
    assert out["followup_check_proposed"] == 0 and out["followup_check_checked"] == 0
    assert s.query(Followup).filter(Followup.state == "proposed").count() == 0


def test_evidence_it_was_not_given_is_ignored(s, model_on):
    seed_ground_truth(s)
    f = row(s, MAX)
    calls = []

    def liar(system, user):
        calls.append(1)
        return {"items": [{"id": f.id, "verdict": "done", "reason": "You did it.", "evidence": ["999.1", "x"],
                           "confidence": "high"}]}

    fc.check(s, [f], NOW, complete=liar)
    s.commit()
    f = row(s, MAX)
    assert f.state == "open" and f.proposal["check"]["verdict"] == "done" and "verdict" not in f.proposal
    fc.check(s, [f], NOW, complete=liar)
    assert len(calls) == 1  # noted, so not asked again until something new turns up


def test_mixed_citations_block_only_the_affected_item(s, model_on):
    seed_ground_truth(s)
    mx, leo = row(s, MAX), row(s, LEO)

    def answer(system, user):
        refs = {it["id"]: it["evidence"][0]["id"] for it in json.loads(user)["items"]}
        return {"items": [
            {**DONE, "id": mx.id, "evidence": [refs[mx.id], refs[leo.id]]},
            {**DONE, "id": leo.id, "reason": "You showed Leo.", "evidence": [refs[leo.id]]}]}

    fc.check(s, [mx, leo], NOW, complete=answer)
    s.commit()
    f = row(s, MAX)
    assert f.state == "open" and "verdict" not in f.proposal and f.proposal["check"]["verdict"] == "done"
    assert row(s, LEO).state == "proposed"


def _given(*ids):
    return {"evidence": [{"id": i, "quote": f"Quote {i}"} for i in ids],
            "same": [Followup(id=3, text=DEPLOY)]}


DONE = {"verdict": "done", "reason": "You told Max on Fri 6 Nov.", "confidence": "high"}


@pytest.mark.parametrize("cited", [
    ["7.1", "7.99"], ["8.1"], [7.1], ["7.1", {"id": "7.1"}], [["7.1"]],
    "7.1", {"7.1": "Quote 7.1"}, 7.1, True, None, [],
])
def test_bad_or_missing_citations_leave_only_a_check_note(cited):
    got = fc.interpret(_given("7.1", "7.10"), {**DONE, "evidence": cited}, "balanced")
    assert got == {"verdict": "done", "confidence": "high", "invalid": True}


@pytest.mark.parametrize("verdict", ["done", "not_needed", "on_hold"])
def test_even_keen_rejects_one_stray_citation(verdict):
    answer = {**DONE, "verdict": verdict, "evidence": ["7.1", "8.1"]}
    assert not fc.interpret(_given("7.1"), answer, "keen").get("propose")


def test_good_citations_are_kept_once_each_with_the_stored_quotes():
    got = fc.interpret(_given("7.1", "7.10"), {**DONE, "evidence": ["7.10", "7.1", "7.10"]}, "balanced")
    assert got["propose"] and [e["id"] for e in got["evidence"]] == ["7.10", "7.1"]
    assert got["evidence"][0]["quote"] == "Quote 7.10" and got["reason"] == DONE["reason"]


@pytest.mark.parametrize("cited,same", [(..., True), ([], True), (None, True), (["7.1"], True),
                                        (["7.1", "7.99"], False), ([7.1], False), ("7.1", False)])
def test_same_as_needs_no_citation_but_a_bad_one_stops_it(cited, same):
    answer = {"verdict": "unclear", "confidence": "medium", "same_as": 3}
    if cited is not ...:  # also check an omitted evidence field
        answer["evidence"] = cited
    got = fc.interpret(_given("7.1"), answer, "balanced")
    assert (got["verdict"], bool(got.get("propose"))) == (("duplicate_of", True) if same else ("unclear", False))


def test_not_yet_is_remembered_until_new_evidence(s, model_on, monkeypatch):
    seed_ground_truth(s)
    calls = []
    fc.check(s, [row(s, LEO)], NOW, complete=stub(EXPECT, calls))
    s.commit()
    f = row(s, LEO)
    fc.review(s, f, "not_yet", now=NOW)
    s.commit()
    f = row(s, LEO)
    assert (f.state, f.decided_by) == ("open", "me")
    fc.check(s, [f], NOW + timedelta(hours=1), complete=stub(EXPECT, calls), force=True)
    assert len(calls) == 1  # even --all leaves it: nothing newer than "not yet"
    msg(s, "leo-chat", NOW + timedelta(hours=2), "Leo, the page for the Kestrel solution has moved: https://x",
        people=["Leo Burns"])
    s.commit()
    fc.check(s, [row(s, LEO)], NOW + timedelta(hours=3), complete=stub(EXPECT, calls))
    s.commit()
    assert len(calls) == 2 and row(s, LEO).state == "proposed"


def test_answers_and_undo(s, model_on):
    seed_ground_truth(s)
    fc.check(s, s.query(Followup).all(), NOW, complete=stub(EXPECT, []))
    s.commit()
    e = fc.review(s, row(s, MAX), "done", now=NOW)
    s.commit()
    assert row(s, MAX).state == "done" and (e.actor, e.action, e.from_state) == ("me", "confirmed", "proposed")
    from saw.actions import undo

    undo(s, e, NOW)
    s.commit()
    f = row(s, MAX)
    assert f.state == "proposed" and f.proposal["verdict"] == "done"
    # a different answer from the suggestion is a change, not a confirmation
    e = fc.review(s, row(s, DEPLOY), "on_hold", now=NOW)
    assert (e.action, row(s, DEPLOY).state) == ("changed", "on_hold")
    with pytest.raises(Exception):
        fc.review(s, row(s, LEO), "same", now=NOW)


KESTREL = ["Prepare an updated build incorporating Max's security items and Sophie's suggestions.",
           "Make further solution changes based on the conversation with Sophie.",
           "Work on implementing Kestrel's security changes on Monday."]


def test_same_work_in_different_words(s, model_on):
    from saw.models import Client

    s.add(Client(id=1, name="Kestrel"))
    s.commit()
    for i, text in enumerate(KESTREL):
        listed(s, f"g{i}", utc(2026, 11, 3 + i, 1), ["Sophie Tran", "Max Jordan"], mine=[text], client_id=1)
    first, second, third = (row(s, t[:30]) for t in KESTREL)

    def same(system, user):
        out = []
        for it in json.loads(user)["items"]:
            ids = [o["id"] for o in it["maybe_same"]]
            out.append({"id": it["id"], "verdict": "unclear", "evidence": [], "confidence": "medium",
                        "same_as": ids[0] if ids else 4242})
        return {"items": out}

    fc.check(s, s.query(Followup).all(), NOW, complete=same)
    s.commit()
    first, second, third = (row(s, t[:30]) for t in KESTREL)
    assert first.state == "open"  # the oldest is the one kept
    assert second.state == third.state == "proposed"
    assert second.proposal["verdict"] == "duplicate_of" and second.proposal["duplicate_of"] == first.id
    assert len(second.proposal["evidence"]) == 2  # where each was said
    e = fc.review(s, second, "same", now=NOW)
    s.commit()
    second = row(s, KESTREL[1][:30])
    assert (second.state, second.merged_into, e.action) == ("merged", first.id, "confirmed")
    fc.review(s, third, "different", now=NOW)
    s.commit()
    third = row(s, KESTREL[2][:30])
    assert third.state == "open" and third.proposal["not_same"]
    # not offered as the same again
    others = [(o, s.get(Thread, o.thread_key)) for o in s.query(Followup).filter(Followup.state.in_(("open", "proposed")))]
    offered = fc._maybe_same(third, s.get(Thread, third.thread_key), others, set(third.proposal["not_same"]))
    assert not {o.id for o in offered} & set(third.proposal["not_same"])


def test_api_review_done_all_and_wrap_count(s, model_on):
    from saw import daybrief

    seed_ground_truth(s)
    for t in s.query(Thread):
        t.last_ts = datetime.now(timezone.utc) - timedelta(days=1)  # within the page's 30 days
    s.commit()
    fc.check(s, s.query(Followup).all(), NOW, complete=stub(EXPECT, []))
    f = row(s, PROTO)
    f.proposal = {**f.proposal, "confidence": "medium"}
    s.commit()
    assert daybrief.looks_done(s) == 7
    from api.main import app

    c = TestClient(app)
    assert c.get("/api/day/wrap").json()["looks_done"] == 7
    mine = c.get("/api/asks").json()["mine"]
    tags = {a["text"]: a["proposal"] for a in mine if a.get("proposal")}
    assert tags[LEO]["verdict"] == "done" and tags[LEO]["confidence"] == "high" and tags[LEO]["evidence"]
    ids = [a["id"] for a in mine]
    out = c.post("/api/followups/done-all", json={"ids": ids}).json()
    assert out["count"] == 4  # done with high confidence, in this list: Sophie, Leo, Max and Theo
    assert row(s, PROTO).state == "proposed"  # medium: left for me to look at
    assert row(s, DEPLOY).state == "proposed"  # not needed isn't "done"
    assert c.post(f"/api/actions/{out['action_ids'][0]}/undo").status_code == 200
    s.expire_all()
    assert s.get(Followup, out["ids"][0]).state == "proposed"
    r = c.post(f"/api/followups/{row(s, DEPLOY).id}/review", json={"answer": "not_yet"})
    assert r.status_code == 200 and r.json()["state"] == "open"
    assert c.post(f"/api/followups/{row(s, DEPLOY).id}/review", json={"answer": "done"}).status_code == 409
    # the row buttons answer the question the same way
    r = c.patch(f"/api/followups/{row(s, PROTO).id}", json={"state": "done"})
    assert r.status_code == 200
    e = s.query(ActionLog).filter(ActionLog.id == r.json()["action_id"]).one()
    assert e.action == "confirmed"


def test_candidates_are_pure():
    said = utc(2026, 11, 1)
    tg = {"id": 7, "list": "mine", "text": DEPLOY, "thread_key": "a", "said": said, "names": {"max"},
          "people": {"max", "max@example.com"}, "keywords": keywords(DEPLOY, {"max"}), "met": [],
          "now": utc(2026, 11, 10)}
    base = {"title": "t", "from_me": False, "who": "Max Jordan", "sender": {"max"}, "people": {"max"},
            "crowd": False}
    pool = [
        {**base, "id": "old", "thread_key": "b", "ts": utc(2026, 10, 30), "body": "deployed", "words": {"deploy"}},
        {**base, "id": "done", "thread_key": "b", "ts": utc(2026, 11, 7), "body": "All deployed now",
         "words": {"all", "deploy", "now"}},
        {**base, "id": "noise", "thread_key": "c", "ts": utc(2026, 11, 8), "body": "Lunch?", "words": {"lunch"},
         "sender": {"ann"}, "people": {"ann"}, "who": "Ann"},
    ]
    ev = candidates(tg, pool)
    assert [e["item_id"] for e in ev] == ["done"] and ev[0]["kind"] == "said_done" and ev[0]["id"] == "7.1"


# --- tuning on real data (step 5) -------------------------------------------------------------------------------------

def _tg(text, **kw):
    names = kw.pop("names", set())
    return {"id": 9, "list": "mine", "text": text, "thread_key": "a", "said": utc(2026, 11, 1), "names": names,
            "people": set(), "counterparts": set(), "keywords": keywords(text, names), "met": [],
            "now": utc(2026, 11, 10), **kw}


def _m(id, body, thread="b", day=5, mine=False, who="max", **kw):
    from saw.followup_evidence import tokens
    return {"id": id, "title": "t", "thread_key": thread, "ts": utc(2026, 11, day), "body": body, "words": tokens(body),
            "from_me": mine, "who": who, "sender": {who}, "people": {who}, "crowd": False, **kw}


def test_quote_is_the_part_about_the_item():
    filler = "Thanks for the update on the budget and the offsite plans for next month. " * 8
    text = filler + "The deployment guide went out on Friday. " + filler
    got = passage(text, keywords("Send the deployment guide", set()))
    assert got.startswith("…") and "deployment guide went out" in got


def test_done_counts_only_near_the_matter():
    tg = _tg(DEPLOY, names={"max"}, people={"max"})
    far = "Can we talk about the deployment on Tuesday? " + "Other news. " * 60 + "The lunch order is done."
    near = "Deployment is done, all working."
    ev = {e["item_id"]: e["kind"] for e in candidates(tg, [_m("far", far), _m("near", near, day=6)])}
    assert ev == {"far": "with_person", "near": "said_done"}


def test_long_chat_and_copies_do_not_crowd_out_evidence():
    tg = _tg("Send Sophie the dashboard guide")
    chat = [_m(f"c{i}", f"ok {i}", thread="a", mine=True, day=1 + i % 2) for i in range(8)]
    copies = [_m(f"x{i}", "Sophie, here is the dashboard guide.", thread="z", mine=True, who="me",
                 people={"sophie@example.com"}) for i in range(2)]
    tg["counterparts"] = {"sophie@example.com"}
    ev = candidates(tg, chat + copies)
    assert sum(e["thread_key"] == "a" for e in ev) == MAX_PLAIN
    assert [e["kind"] for e in ev if e["thread_key"] == "z"] == ["with_person"]  # one copy, to the person it was for


def test_the_person_writing_beats_a_copy():
    tg = _tg(DEPLOY, names={"max"}, people={"max"})
    ev = candidates(tg, [_m("wrote", "Thanks, was able to follow it"),
                         _m("cc", "Lunch is on Friday", who="ann", people={"ann", "max"})], limit=1)
    assert [e["item_id"] for e in ev] == ["wrote"]


def test_the_message_that_did_it_is_not_taken_as_where_it_was_said(s):
    said = utc(2026, 10, 28, 1)
    msg(s, "leo", said, "Happy to walk you through what I built for Kestrel.", people=["Liam Bell"])
    msg(s, "leo", said + timedelta(hours=20), "Show you: the Kestrel solution page.", people=["Liam Bell"])
    t = s.get(Thread, "leo")
    t.analysed_at, t.status, t.my_commitments = said + timedelta(days=1), "waiting_on_me", [{"text": LEO}]
    sync_threads(s, [t], said + timedelta(days=1))
    s.commit()
    f = row(s, LEO)
    tg = target(s, f, t, ME, NOW)
    assert tg["said"] == said and "walk you through" in tg["said_as"]
    pool = load_pool(s, said - timedelta(days=1), NOW)
    assert any("solution page" in e["quote"] for e in candidates(tg, pool))


# --- How keen (#188) and Check what I've done (#191) ---------------------------------------------------------------

GRADED = {"Cowork doc": "high", "Show Leo": "medium", "Dana": "low"}


def graded(conf: dict, calls: list):
    """The model saying an item is done, with the confidence given for words in its wording, citing its evidence."""

    def complete(system, user):
        data = json.loads(user)
        calls.append((system, data))
        out = []
        for it in data["items"]:
            c = next((v for k, v in conf.items() if k in it["text"]), None)
            ev = [e["id"] for e in it["evidence"]][:1]
            if c and ev:
                out.append({"id": it["id"], "verdict": "done", "reason": "You did it.", "evidence": ev, "confidence": c,
                            "same_as": None})
            else:
                out.append({"id": it["id"], "verdict": "unclear", "reason": "", "evidence": [], "confidence": "low"})
        return {"items": out}

    return complete


def suggested(s) -> set:
    s.expire_all()
    return {t for t in (SOPHIE, LEO, DANA) if (row(s, t).proposal or {}).get("source") == "model"}


@pytest.mark.parametrize("lv,want", [("cautious", {SOPHIE}), ("balanced", {SOPHIE, LEO}), ("keen", {SOPHIE, LEO, DANA})])
def test_how_keen_decides_what_is_put_to_me(s, model_on, lv, want):
    seed_ground_truth(s)
    fc.check(s, s.query(Followup).all(), NOW, complete=graded(GRADED, []), lv=lv)
    s.commit()
    assert suggested(s) == want
    assert all(row(s, t).proposal["level"] == lv for t in want)
    assert s.query(Followup).filter(Followup.state.in_(("done", "not_needed", "on_hold"))).count() == 0  # never closed


def test_keen_is_worded_differently_and_checks_sooner(s, model_on, monkeypatch):
    seed_ground_truth(s)
    calls = []
    fc.check(s, s.query(Followup).all(), NOW, complete=graded(GRADED, calls), lv="keen", dry_run=True)
    fc.check(s, s.query(Followup).all(), NOW, complete=graded(GRADED, calls), lv="balanced", dry_run=True)
    keen, balanced = calls[0][0], calls[-1][0]
    assert "makes it likely" in keen and "Be strict" not in keen
    assert "Be strict" in balanced and "makes it likely" not in balanced

    f = row(s, LEO)
    f.first_seen = NOW - timedelta(hours=2)
    assert not fc.eligible(f, NOW)  # Balanced (the default) waits 3 hours
    monkeypatch.setattr(settings, "done_check", "keen")
    assert fc.level() == "keen" and fc.eligible(f, NOW)  # Keen waits 1
    f.first_seen = NOW - timedelta(minutes=5)
    assert not fc.eligible(f, NOW) and fc.eligible(f, NOW, timedelta(0))  # Check what I've done doesn't wait
    monkeypatch.setattr(settings, "done_check", "eager")
    assert fc.level() == "balanced"


def test_turning_it_up_asks_again_about_what_was_too_unsure(s, model_on):
    seed_ground_truth(s)
    calls = []
    check = lambda lv: fc.check(s, s.query(Followup).all(), NOW, complete=graded(GRADED, calls), lv=lv)  # noqa: E731
    check("cautious")
    s.commit()
    assert suggested(s) == {SOPHIE} and row(s, LEO).proposal["check"]["level"] == "cautious"
    n = len(calls)
    check("cautious")
    assert len(calls) == n  # nothing new: not asked again
    check("balanced")
    s.commit()
    assert len(calls) == n + 1 and [i["text"] for i in calls[-1][1]["items"]] == [LEO]  # only the one now in reach
    assert suggested(s) == {SOPHIE, LEO}
    check("balanced")
    assert len(calls) == n + 1


def test_keen_done_all_takes_medium_and_the_log_says_how_keen(s, model_on, monkeypatch):
    seed_ground_truth(s)
    for t in s.query(Thread):
        t.last_ts = datetime.now(timezone.utc) - timedelta(days=1)  # within the page's 30 days
    s.commit()
    monkeypatch.setattr(settings, "done_check", "keen")
    fc.check(s, s.query(Followup).all(), NOW, complete=graded(GRADED, []))
    s.commit()
    from api.main import app

    c = TestClient(app)
    body = c.get("/api/asks").json()
    assert body["done_check"] == {"level": "keen", "confirm_all": ["high", "medium"]}
    ids = [a["id"] for lst in ("asks", "mine", "theirs") for a in body[lst]]
    out = c.post("/api/followups/done-all", json={"ids": ids}).json()
    assert set(out["ids"]) == {row(s, SOPHIE).id, row(s, LEO).id}  # high and medium, not low
    assert row(s, DANA).state == "proposed"

    logged = {e["item"]["text"]: e for e in c.get("/api/actions", params={"action": "proposed"}).json()["actions"]}
    assert logged[LEO]["check"] == {"level": "keen", "confidence": "medium"}
    assert logged[DANA]["check"] == {"level": "keen", "confidence": "low"}

    monkeypatch.setattr(settings, "done_check", "balanced")
    assert c.get("/api/asks").json()["done_check"] == {"level": "balanced", "confirm_all": ["high"]}


def test_how_keen_is_a_setting(s):
    from saw import appconfig

    try:
        assert appconfig.save(s, done_check="keen")["done_check"] == "keen" and settings.done_check == "keen"
        with pytest.raises(ValueError, match="cautious, balanced, keen"):
            appconfig.save(s, done_check="eager")
        assert appconfig.reset(s, "done_check")["done_check"] == "balanced"
    finally:
        settings.done_check = "balanced"


@pytest.fixture()
def job(monkeypatch):
    monkeypatch.setattr(fc, "_job", {"status": "idle", "step": None, "done": 0, "total": 0, "started_at": None,
                                     "finished_at": None, "outcome": None})
    yield
    assert fc.wait_checked()


@pytest.mark.parametrize("old_version", [None, "previous"])
def test_old_prompt_cannot_confirm_and_rechecks_unchanged_items(s, model_on, monkeypatch, job, old_version):

    monkeypatch.setattr(main, "_now", lambda: NOW)
    listed(s, "training", NOW - timedelta(days=3), ["Dana Whitfield"],
           mine=["Send Dana the training dates", "Send Dana the training plan"])
    msg(s, "training", NOW - timedelta(days=1), "Dana, here are the training dates and the training plan.",
        people=["Dana Whitfield"])
    s.commit()
    dates, plan = s.query(Followup).order_by(Followup.id)
    fc.check(s, [dates, plan], NOW, complete=stub({"dates": ("done", "training dates")}, []))
    assert dates.state == "proposed" and plan.state == "open"
    for item in (dates, plan):
        old = dict(item.proposal)
        old["check"] = dict(old["check"])
        for record in (old, old["check"]):
            if old_version is None:
                record.pop("prompt_version", None)
            else:
                record["prompt_version"] = old_version
        item.proposal = old
    s.commit()

    api = TestClient(main.app)
    assert api.post("/api/followups/done-all", json={"ids": [dates.id]}).json()["count"] == 0
    assert next(a for a in api.get("/api/asks").json()["mine"] if a["id"] == dates.id)["check_notice"] == {"kind": "older_prompt"}
    assert set(fc._touched(s, [dates, plan], NOW - timedelta(minutes=1), NOW)) == {dates, plan}

    calls = []
    monkeypatch.setattr(fc, "_complete", stub({"plan": ("done", "training plan")}, calls))
    fc.check_now(NOW)
    assert fc.wait_checked()
    s.expire_all()
    assert {item["id"] for call in calls for item in call["items"]} == {dates.id, plan.id}
    assert dates.state == "open" and "verdict" not in dates.proposal
    assert plan.state == "proposed" and plan.proposal["prompt_version"] == fc.PROMPT_VERSION
    assert all(item.proposal["check"]["prompt_version"] == fc.PROMPT_VERSION for item in (dates, plan))
    assert not fc.prepare(s, [dates, plan], NOW)
    assert len(fc.done_all(s, [dates.id, plan.id], NOW)) == 1 and plan.state == "done"


def test_check_what_ive_done_runs_the_rules_and_the_check_now(s, model_on, monkeypatch, job):
    seed_ground_truth(s)
    calls = []
    monkeypatch.setattr(fc, "_complete", stub(EXPECT, calls))
    from api.main import app

    c = TestClient(app)
    assert c.get("/api/followups/check").json()["status"] == "idle"
    fc.check_now(NOW)  # the page posts without a time; the evidence here is from early November
    assert fc.wait_checked()
    job_ = c.get("/api/followups/check").json()
    assert job_["status"] == "done" and job_["total"] == job_["done"] > 0
    out = job_["outcome"]
    assert out["rules"]["overdue"] >= 1 and out["proposed"] == 7 and out["failed"] == 0 and out["error"] is None
    assert out["level"] == "balanced" and not out["no_model"]
    assert row(s, LEO).state == "proposed" and row(s, JD).proposal["verdict"] == "overdue"
    assert s.query(Followup).filter(Followup.state.in_(("done", "not_needed", "on_hold"))).count() == 0
    # Nothing new since: a second click asks the model nothing.
    n = len(calls)
    fc.check_now(NOW)
    assert fc.wait_checked() and len(calls) == n
    assert fc.status()["outcome"]["checked"] == 0


def test_check_what_ive_done_says_when_the_model_failed(s, model_on, monkeypatch, job):
    seed_ground_truth(s)

    def broken(system, user):
        raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(fc, "_complete", broken)
    fc.check_now(NOW)
    assert fc.wait_checked()
    out = fc.status()["outcome"]
    assert out["failed"] > 0 and "Too Many Requests" in out["error"] and out["proposed"] == 0


def test_check_what_ive_done_waits_for_the_collection(s, model_on, job):
    from api.main import app

    assert rules.BUSY.acquire(blocking=False)
    try:
        r = TestClient(app).post("/api/followups/check")
        assert r.status_code == 429 and "already" in r.json()["detail"]
        assert rules.run(s, NOW) == {} and fc.run(s, NOW) == {}  # and the collection steps aside for it
    finally:
        rules.BUSY.release()


def test_production_check_uses_the_tested_looks_done_prompt(s, model_on, monkeypatch):
    # Pin both the UTF-8 template (including its final newline) and the actual call without prior corrections.
    template = Path(fc.__file__).parent / "data" / "looks-done.txt"
    text = template.read_text(encoding="utf-8")
    assert hashlib.sha256(text.encode()).hexdigest() == "2826fbbe630f12f78412a6e0d1d32fb4c2184ed49dda58bd8e9d9dbf494c8005"
    seed_ground_truth(s)
    set_state(s, "me", {**ME, "given": "Alex"})
    s.commit()
    monkeypatch.setattr(settings, "english", "Australian")
    monkeypatch.setattr(settings, "done_check", "balanced")
    calls = []

    def capture(system, user):
        calls.append(system)
        return {"items": []}

    fc.check(s, [row(s, MAX)], NOW, complete=capture)
    system, = calls
    assert hashlib.sha256(system.encode()).hexdigest() == "5b9af659a343d0ca326664aed8bfbd647f56fdc815256323587c0127c4de97cb"


@pytest.mark.parametrize("lv", ["cautious", "balanced", "keen"])
def test_stock_prompt_is_dry_run_only(s, model_on, lv):
    seed_ground_truth(s)
    rows = [row(s, MAX)]
    path = Path(__file__).parents[1] / "scripts/prompts/looks-done-stock.txt"
    template = path.read_text(encoding="utf-8").rstrip()
    calls = []

    def capture(system, user):
        calls.append((system, user))
        return {"items": []}

    fc.check(s, rows, NOW, dry_run=True, complete=capture, lv=lv)
    fc.check(s, rows, NOW, dry_run=True, complete=capture, lv=lv, template=template)
    (current, payload), (stock, other) = calls
    assert payload == other
    assert "Cancelling or moving" in current and "Cancelling or moving" not in stock
    assert "person responsible" in current and "Strongest first" in current
    assert fc.LEVELS[lv]["care"] in current and fc.LEVELS[lv]["care"] in stock
    with pytest.raises(ValueError, match="dry run"):
        fc.check(s, rows, NOW, complete=capture, template=template)
    assert len(calls) == 2 and not rows[0].proposal


@pytest.mark.parametrize("bad", [
    None, [], {"items": 7}, {"items": {"id": 1}}, {"items": []}, {"items": [None]},
    {"items": [{"id": True}]}, {"items": [{"id": "001"}]}, {"items": [{"id": 1.2}]},
    {"items": [{"id": 1}, {"id": "1"}]},
])
def test_unusable_batches_never_assign_an_answer_by_position(bad):
    assert fc._answers(bad).get(1) is None


@pytest.mark.parametrize("patch", [
    {"verdict": "finished"}, {"confidence": "sure"}, {"reason": []}, {"reason": " "},
    {"condition": {}}, {"same_as": True}, {"same_as": 3.1}, {"same_as": 7},
])
def test_malformed_fields_are_invalid_even_on_keen(patch):
    result = fc.interpret(_given("7.1"), {**DONE, "evidence": ["7.1"], **patch}, "keen")
    assert result["invalid"] and not result.get("propose")


def test_invalid_is_distinct_from_unclear_and_retryable(s, model_on):
    from api.main import app

    seed_ground_truth(s)
    mx, leo = row(s, MAX), row(s, LEO)
    for t in s.query(Thread):
        t.last_ts = datetime.now(timezone.utc) - timedelta(days=1)
    s.commit()

    def mixed(system, user):
        good = {"id": str(leo.id), "verdict": "unclear", "confidence": "low"}
        other = {**DONE, "id": mx.id, "reason": "Do not show this", "evidence": ["999.1"]}
        return {"items": [other, good]}

    out = fc.check(s, [mx, leo], NOW, complete=mixed)["stats"]
    s.commit()
    assert out["checked"] == out["invalid"] == 1 and out["proposed"] == out["failed"] == 0
    assert "Do not show" not in str(mx.proposal)
    assert not fc.prepare(s, [mx, leo], NOW)
    assert [x["row"] for x in fc.prepare(s, [mx, leo], NOW, retry_invalid=True)] == [mx]
    data = TestClient(app).get("/api/asks").json()
    item = next(x for x in data[mx.list] if x["id"] == mx.id)
    assert "proposal" not in item and item["check_notice"] == {"kind": "invalid"}
    out = fc.check(s, [mx, leo], NOW, complete=stub(EXPECT, []), retry_invalid=True)["stats"]
    assert out["checked"] == out["proposed"] == 1 and out["invalid"] == 0
    assert not fc.check_notice(mx) and not fc.check_notice(leo)


def test_bad_json_can_be_retried_from_check_now(s, model_on, monkeypatch, job):
    seed_ground_truth(s)

    def broken(system, user):
        return json.loads("{")

    monkeypatch.setattr(fc, "_complete", broken)
    fc.check_now(NOW)
    assert fc.wait_checked()
    outcome = fc.status()["outcome"]
    assert outcome["invalid"] > 0 and not outcome["checked"] and not outcome["failed"]
    assert outcome["error"] is None
    monkeypatch.setattr(fc, "_complete", stub(EXPECT, []))
    fc.check_now(NOW)
    assert fc.wait_checked()
    result = fc.status()["outcome"]
    assert result["checked"] == outcome["invalid"] and not result["invalid"]


@pytest.mark.parametrize("verdict", ["unclear", "not_done", "not_needed", "done"])
def test_bare_meeting_cancellation_keeps_promised_work_open(s, model_on, verdict):
    task = "Send the figures for the planning meeting"
    people = ["Sam Vale"]
    listed(s, "planning", NOW - timedelta(days=2), people, mine=[task])
    quote = "The planning meeting has been cancelled."
    msg(s, "planning", NOW - timedelta(days=1), quote, sender=people[0], people=people)
    s.commit()
    f = row(s, task)

    def cancelled(system, user):
        it = json.loads(user)["items"][0]
        cite = [it["evidence"][0]["id"]] if verdict in fc.LOOKS_DONE else []
        return {"items": [{**DONE, "id": f.id, "evidence": cite, "verdict": verdict}]}

    out = fc.check(s, [f], NOW, complete=cancelled)["stats"]
    assert out["checked"] == 1 and not out["invalid"] and not out["proposed"]
    notice = fc.check_notice(f)
    assert f.state == "open" and notice["kind"] == "meeting_cancelled"
    assert notice["source"]["quote"] == quote and notice["source"]["thread_key"] == "planning"
    f.due = "2027-01-01"
    assert fc.check_notice(f) is None


@pytest.mark.parametrize("quote,thread", [
    ("The planning meeting was not cancelled.", "a"), ("Planning meeting cancelled?", "a"),
    ("The planning meeting was cancelled.", "b"), ("The other meeting was cancelled.", "a"),
    ("If the planning meeting is cancelled, send it anyway.", "a"),
])
def test_cancellation_does_not_override_unrelated_evidence(quote, thread):
    f = Followup(text="Send the figures for the planning meeting", thread_key="a")
    evidence = [{"quote": quote, "thread_key": thread}]
    assert fc._cancellation({"row": f}, {"verdict": "not_needed", "evidence": evidence}) is None


@pytest.mark.parametrize("verdict,detail", [
    ("done", "The budget belongs to a different team."),
    ("not_needed", "No need for the figures."),
])
def test_other_text_alongside_a_cancellation_needs_individual_review(s, model_on, verdict, detail):
    task = "Share the figures before the planning meeting"
    people = ["Sam Vale"]
    listed(s, "planning", NOW - timedelta(days=2), people, mine=[task])
    quote = "The planning meeting was cancelled. " + detail
    msg(s, "planning", NOW - timedelta(days=1), quote, sender=people[0], people=people)
    s.commit()
    f = row(s, task)

    def reply(system, user):
        cite = json.loads(user)["items"][0]["evidence"][0]["id"]
        return {"items": [{**DONE, "id": f.id, "evidence": [cite], "verdict": verdict}]}

    fc.check(s, [f], NOW, complete=reply)
    s.commit()
    assert f.state == "proposed" and fc.check_notice(f)["source"]["quote"] == quote
    assert f.proposal["verdict"] == verdict and not fc.done_all(s, [f.id], NOW)
    assert fc.review(s, f, "not_yet", NOW) and f.state == "open"
    assert not fc.check_notice(f)


def test_manual_retry_rotates_when_replies_keep_failing(s, model_on):
    seed_ground_truth(s)
    rows = [row(s, MAX), row(s, LEO)]
    attempts = []

    def missing(system, user):
        attempts.append(json.loads(user)["items"][0]["id"])
        return {"items": []}

    for n in range(3):
        fc.check(s, rows, NOW + timedelta(minutes=n), retry_invalid=True, limit=1, complete=missing)
    assert attempts[0] != attempts[1] and attempts[2] == attempts[0]
