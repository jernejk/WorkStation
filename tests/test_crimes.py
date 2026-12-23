import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-crimes-test.db")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func  # noqa: E402

from saw import crimes  # noqa: E402
from saw.crimes import Matcher, NameCrime, bundled_entries, classify_author, parse_site, scan_crimes  # noqa: E402
from saw.db import Base, engine, session_scope  # noqa: E402
from saw.models import Event, File, Item  # noqa: E402
from saw.state import set_state  # noqa: E402

NOW = datetime.now(timezone.utc)
needs_sqlite = pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="needs a SQLite database")


@pytest.fixture(scope="module")
def matcher():
    return Matcher(bundled_entries())


def found(matcher, text):
    return [(m.product, m.variant) for m in matcher.find(text)]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("CoPilot CoWork rollout", [("Copilot", "CoPilot"), ("Cowork", "CoWork")]),
        ("Co Work reporting", [("Cowork", "Co Work")]),
        ("Agent365 config", [("Agent 365", "Agent365")]),
        ("Sharepoint site", [("SharePoint", "Sharepoint")]),
        ("Is PowerBI ready? Ask the Co-Pilot.", [("Power BI", "PowerBI"), ("Copilot", "Co-Pilot")]),
        ("Microsoft Copilot CoWork demo", [("Cowork", "CoWork")]),
        ("Move it to One Drive", [("OneDrive", "One Drive")]),
        ("Open Work Station, then Work-Station", [("WorkStation", "Work Station"), ("WorkStation", "Work-Station")]),
    ],
)
def test_positive_matches(matcher, text, expected):
    assert found(matcher, text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Copilot Cowork",
        "https://contoso.com/CoPilot/x",
        "m365copilot",
        "user@sharepoint.com",
        "Power BI",
        "Agent 365",
        "see contoso.sharepoint.com/sites/Sharepoint/x",
        r"C:\Users\me\CoPilot\notes.txt",
        "@CoPilot please summarise",
        "#CoPilot is trending",
        "run `Sharepoint-Sync` now",
        "CoPilotStudio and MyCoPilot",
        "copilot entraid",
        "Our Team site is new",
        "Autopilot rollout",
        "Workstation refresh for my workstation",
        "WorkStation is ready",
        "Work station bookings",
        "Azure AD groups",
        "Fabric is great",
        "CoPilot-enabled",
        "Deck_CoPilot.pptx",
        "the repeated \u201cPowerBI\u201d was painful",
        "it's spelt 'CoPilot' or \"Sharepoint\" by some",
    ],
)
def test_negative_matches(matcher, text):
    assert found(matcher, text) == []


def test_snippet_keeps_variant():
    text = "x" * 200 + " the Sharepoint thing " + "y" * 200
    m = Matcher(bundled_entries()).find(text)[0]
    snip = crimes.snippet(text, m.start, m.end)
    assert "Sharepoint" in snip and snip.startswith("…") and snip.endswith("…")
    assert len(snip) < 150


HTML = """
<html><body>
<article id="agent365" class="correction" data-letter="A" data-title="Agent 365"><div class="details">
<section class="field" aria-labelledby="agent365-incorrect"><ul class="wrong-list"><li>Agent365</li></ul></section>
<section class="field" aria-labelledby="agent365-why"><h4 id="agent365-why">Why</h4><p>I don&#39;t know.</p></section>
</div></article>
<article id="powerbi" class="correction" data-letter="P" data-title="Power BI"><ul class="wrong-list">
<li>PowerBI</li><li>Power Bi</li><li>Fabric (yeah, I&#8217;ll fight you on this one)</li></ul></article>
<article id="other" class="not-a-correction" data-title="Nope"><ul><li>Nah</li></ul></article>
</body></html>
"""


def test_parse_site():
    entries = parse_site(HTML)
    assert [e["anchor"] for e in entries] == ["agent365", "powerbi"]
    assert entries[0] == {"anchor": "agent365", "correct": "Agent 365", "wrong": ["Agent365"], "why": "I don't know."}
    assert entries[1]["wrong"][2] == "Fabric (yeah, I\u2019ll fight you on this one)"
    rules = {r.variant for r in Matcher(entries).rules}
    assert "PowerBI" in rules and "Power Bi" in rules
    assert not any("Fabric" in v for v in rules)
    # extras are merged in even when the site doesn't list them
    assert {"CoPilot", "Co Work", "Agent-365", "Share-Point", "One-Drive"} <= rules


def test_classify_author():
    internal = {"strantheavy.example", "tailspin.example"}
    me = "me@strantheavy.example"
    assert classify_author("x@contoso.com", True, me, internal) == ("me", "contoso.com")
    assert classify_author("ME@strantheavy.example", False, me, internal) == ("me", "strantheavy.example")
    assert classify_author("a@microsoft.com", False, me, internal) == ("microsoft", "microsoft.com")
    assert classify_author("a@europe.microsoft.com", False, me, internal) == ("microsoft", "europe.microsoft.com")
    assert classify_author("a@strantheavy.example", False, me, internal) == ("internal", "strantheavy.example")
    assert classify_author("a@au.tailspin.example", False, me, internal) == ("internal", "au.tailspin.example")
    assert classify_author("a@contoso.com", False, me, internal) == ("customer", "contoso.com")
    assert classify_author(None, False, me, internal) == ("unknown", None)


@pytest.fixture()
def seeded(monkeypatch):
    monkeypatch.setattr(crimes, "_fetch_site", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_scope() as s:
        set_state(s, "me", {"email": "me@strantheavy.example", "name": "Me Myself"})
        s.add_all([
            Item(id="m1", source="mail", thread_key="mail:t1", title="CoPilot rollout", sender_name="Cus Tomer",
                 sender_email="cus@contoso.com", ts=NOW - timedelta(days=2), body="Our Sharepoint and Co Work plan",
                 participants=[]),
            Item(id="m2", source="mail", thread_key="mail:t1", title="RE: CoPilot rollout", sender_name="Me Myself",
                 sender_email="me@strantheavy.example", from_me=True, ts=NOW - timedelta(days=1),
                 body="Forwarding their note: we love CoPilot and PowerBI.", participants=[]),
            Item(id="sys", source="mail", thread_key="mail:t3", title="CONFIRMATION: Co Work schedule",
                 sender_name="myScheduling", sender_email="myscheduling.sysadmin@staffing.tailspin.example",
                 ts=NOW - timedelta(days=1), body="Your CoWork booking changed", participants=[]),
            Item(id="m3", source="mail", thread_key="mail:t2", title="Newsletter", sender_name="Bot",
                 sender_email="news@contoso.com", ts=NOW - timedelta(days=1), body="PowerBI tips", automated=True,
                 participants=[]),
            Item(id="c1", source="chat", thread_key="chat:x", sender_name="Max", sender_email="max@microsoft.com",
                 ts=NOW - timedelta(hours=3), body="Agent365 is live", participants=[]),
            Item(id="old", source="chat", thread_key="chat:x", sender_name="Max", sender_email="max@microsoft.com",
                 ts=NOW - timedelta(days=200), body="Agent365 is coming", participants=[]),
        ])
        s.add(Event(id="e1", subject="Sharepoint sync", start=NOW - timedelta(days=3), end=NOW - timedelta(days=3),
                    organizer_name="Col League", organizer_email="col@strantheavy.example", attendees=[], seen_at=NOW))
        s.add(Event(id="e3", subject="CoPilot demo prep", start=NOW - timedelta(days=1), end=NOW - timedelta(days=1),
                    organizer_name="Me Myself", organizer_email="me@strantheavy.example", attendees=[], seen_at=NOW))
        s.add(Event(id="e2", subject="PowerBI dentist", start=NOW, end=NOW, personal=True, attendees=[], seen_at=NOW))
        s.add(File(id="f1", source="sharepoint", name="CoPilot_Plan.pptx", modified_at=NOW - timedelta(days=5),
                   modified_by="Cus Tomer", modified_by_email="cus@contoso.com", seen_at=NOW))
        s.add(File(id="f2", source="onedrive", name="Co Work notes.docx", modified_at=NOW - timedelta(days=5),
                   modified_by="Me Myself", modified_by_email="me@strantheavy.example", seen_at=NOW))
    yield
    Base.metadata.drop_all(engine)


@needs_sqlite
def test_scan_crimes(seeded):
    with session_scope() as s:
        stats = scan_crimes(s)
        assert stats["dictionary"] == "bundled"
        rows = s.query(NameCrime).all()
        got = sorted((r.source_id, r.field, r.variant, r.author_class) for r in rows)
    assert got == sorted([
        ("m1", "title", "CoPilot", "customer"),
        ("m1", "body", "Sharepoint", "customer"),
        ("m1", "body", "Co Work", "customer"),
        ("c1", "body", "Agent365", "microsoft"),
        ("old", "body", "Agent365", "microsoft"),
        ("e1", "subject", "Sharepoint", "internal"),
        ("f1", "name", "CoPilot", "customer"),
    ])
    with session_scope() as s:
        again = scan_crimes(s)
    assert again["full"] is False and again["crimes_found"] == 0 and again["total"] == 7


@needs_sqlite
def test_item_tied_with_watermark_is_still_scanned(seeded):
    from saw.crimes import SCAN_KEY
    from saw.state import get_state

    with session_scope() as s:
        scan_crimes(s)
        wm = datetime.fromisoformat(get_state(s, SCAN_KEY)["item"])
        s.add(Item(id="tie", source="chat", thread_key="chat:y", sender_name="Cus Tomer", sender_email="cus@contoso.com",
                   ts=NOW, body="One Drive please", participants=[], created_at=wm))
    with session_scope() as s:
        stats = scan_crimes(s)
    assert stats["full"] is False and stats["crimes_found"] == 1 and stats["total"] == 8
    with session_scope() as s:
        titles = s.query(NameCrime).filter(NameCrime.field == "title").count()
        assert titles == 1  # m1's title crime survives its thread being rescanned at the boundary


@needs_sqlite
def test_automated_sender_rule_change_forces_full_rescan(seeded):
    import re

    from saw.rules import Exclusions

    with session_scope() as s:
        scan_crimes(s, excl=Exclusions())
    with session_scope() as s:
        stats = scan_crimes(s, excl=Exclusions(automated_sender=[re.compile("cus@contoso", re.I)]))
    assert stats["full"] is True and stats["total"] == 3
    with session_scope() as s:
        assert not s.query(NameCrime).filter(NameCrime.author_email == "cus@contoso.com").count()


@pytest.mark.parametrize("email,system", [
    ("myScheduling.sysadmin@staffing.tailspin.example", True),
    ("noreply@contoso.com", True),
    ("no-reply@contoso.com", True),
    ("donotreply@contoso.com", True),
    ("notifications-abc@contoso.com", True),
    ("azure-alerts@contoso.com", True),
    ("mailer-daemon@contoso.com", True),
    ("jane.smith@contoso.com", False),
    ("systems.lead@contoso.com", False),
    ("alerta@contoso.com", False),
    (None, False),
])
def test_is_system_sender(email, system):
    assert crimes.is_system_sender(email) is system


@needs_sqlite
def test_api_shapes(seeded):
    from api.main import app

    with session_scope() as s:
        scan_crimes(s)
    c = TestClient(app)
    summ = c.get("/api/crimes/summary?days=90").json()
    assert set(summ) == {"total", "people", "products", "worst_product", "dictionary",
                         "coverage_from", "by_product", "by_class", "by_week", "by_source"}
    with session_scope() as s:
        earliest = s.query(func.min(Item.ts)).scalar()
    assert datetime.fromisoformat(summ["coverage_from"]).replace(tzinfo=None) == earliest.replace(tzinfo=None)
    assert summ["total"] == 6 and summ["people"] == 3
    assert summ["worst_product"] in {"SharePoint", "Copilot"}
    assert summ["dictionary"]["source"] == "bundled" and summ["dictionary"]["terms"] == 19
    assert set(summ["by_product"][0]) == {"product", "anchor", "count", "variants"}
    assert set(summ["by_product"][0]["variants"][0]) == {"variant", "count"}
    assert {r["source"] for r in summ["by_source"]} == {"mail", "chat", "event", "file"}
    wk = summ["by_week"][-1]
    assert set(wk) == {"week", "customer", "partner", "internal", "microsoft", "unknown"}
    assert datetime.fromisoformat(wk["week"]).weekday() == 0
    assert sum(w[k] for w in summ["by_week"] for k in ("customer", "partner", "internal", "microsoft", "unknown")) == 6

    offs = c.get("/api/crimes/offenders?days=90&limit=20").json()
    assert offs[0]["name"] == "Cus Tomer" and offs[0]["count"] == 4 and offs[0]["products"] == 3
    assert set(offs[0]) == {"name", "email", "author_class", "domain", "count", "messages", "favourite",
                            "crimes", "products", "last_ts"}
    assert offs[0]["favourite"]["product"] == "Copilot" and offs[0]["favourite"]["count"] == 2

    rows = c.get("/api/crimes?days=90").json()
    assert len(rows) == 6 and rows[0]["variant"] == "Agent365"
    assert set(rows[0]) == {"id", "ts", "product", "anchor", "variant", "times", "snippet", "author_name", "author_email",
                            "author_class", "source", "thread_key", "project", "web_url", "correction_url"}
    assert rows[0]["correction_url"] == "https://www.letmecorrectthatforyou.com/#agent365"
    assert [r["variant"] for r in c.get("/api/crimes?product=SharePoint&author_class=internal").json()] == ["Sharepoint"]
    assert len(c.get("/api/crimes?email=CUS@contoso.com").json()) == 4

    res = c.post("/api/crimes/rescan").json()
    assert res["full"] is True and res["total"] == 7


@needs_sqlite
def test_every_time_a_name_is_written_wrong_counts(seeded):
    """GH#39: Ravi writes "CoWork" five times and "CoPilot" once in one email, then "CoWork" in a chat: seven
    offences. Recent offences still shows one line per spelling per message, with how many times."""
    from api.main import app

    with session_scope() as s:
        s.add(Item(id="ravi", source="mail", thread_key="mail:l", title="Status", sender_name="Ravi", sender_email="ravi@kestrel.example",
                   ts=NOW - timedelta(hours=1), participants=[],
                   body="CoWork pilot. CoWork training. CoWork reporting. CoWork policy. CoWork costs. Also CoPilot."))
        s.add(Item(id="luis2", source="chat", thread_key="chat:l", sender_name="Ravi", sender_email="ravi@kestrel.example",
                   ts=NOW - timedelta(minutes=30), participants=[], body="CoWork again"))
    with session_scope() as s:
        scan_crimes(s)
    c = TestClient(app)
    ravi = next(o for o in c.get("/api/crimes/offenders?days=90&limit=50").json() if o["email"] == "ravi@kestrel.example")
    assert ravi["count"] == 7 and ravi["messages"] == 2 and ravi["products"] == 2
    assert ravi["crimes"] == [{"product": "Cowork", "variant": "CoWork", "count": 6},
                              {"product": "Copilot", "variant": "CoPilot", "count": 1}]
    assert ravi["favourite"] == {"product": "Cowork", "variant": "CoWork", "count": 6}
    summ = c.get("/api/crimes/summary?days=90").json()
    cowork = next(p for p in summ["by_product"] if p["product"] == "Cowork")
    assert {"variant": "CoWork", "count": 6} in cowork["variants"]
    feed = c.get("/api/crimes?email=ravi@kestrel.example").json()
    assert sorted((r["variant"], r["times"]) for r in feed) == [("CoPilot", 1), ("CoWork", 1), ("CoWork", 5)]


@needs_sqlite
def test_the_subject_and_the_body_both_count(seeded):
    """GH#39: "CoWork" in an email's subject and again in its body is two offences; the reply's "RE:" subject isn't."""
    from api.main import app

    with session_scope() as s:
        s.add(Item(id="eb1", source="mail", thread_key="mail:cw", title="CoWork Insights | Phase 1", sender_name="Eb",
                   sender_email="eb@kestrel.example", ts=NOW - timedelta(hours=2), participants=[], body="Approving the CoWork requirements."))
        s.add(Item(id="eb2", source="mail", thread_key="mail:cw", title="RE: CoWork Insights | Phase 1", sender_name="Al",
                   sender_email="al@kestrel.example", ts=NOW - timedelta(hours=1), participants=[], body="Thanks, approved."))
    with session_scope() as s:
        scan_crimes(s)
    c = TestClient(app)
    offs = {o["email"]: o for o in c.get("/api/crimes/offenders?days=90&limit=50").json()}
    assert offs["eb@kestrel.example"]["count"] == 2 and offs["eb@kestrel.example"]["messages"] == 1
    assert "al@kestrel.example" not in offs
