"""One manager (#100): the directory's unless I pick someone; the old two-lead facts are tidied away."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-manager-test.db")

from datetime import datetime, timezone  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from saw import manager  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.knowledge import Fact  # noqa: E402
from saw.models import Item  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402

ME = "pat@contoso.com"


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": ME, "name": "Pat"})
        set_state(session, "people.profiles", {ME: {"displayName": "Pat", "manager": "Ray Dixon", "manager_email": "rob@contoso.com",
                                                    "manager_title": "Director"}})
        session.commit()
        yield session


def role_facts(s):
    return sorted(((f.meta or {}).get("source"), f.status, f.text) for f in s.query(Fact).filter(Fact.category == "role"))


def test_directory_manager_offered_once(s):
    manager.offer_from_directory(s)
    manager.offer_from_directory(s)
    s.commit()
    assert role_facts(s) == [("directory", "proposed", "Manager: Ray Dixon, Director")]
    assert manager.view(s)["source"] == "directory" and manager.current(s)["name"] == "Ray Dixon"


def test_picking_overrides_and_clearing_goes_back(s):
    manager.offer_from_directory(s)
    f = s.query(Fact).one()
    f.status = "confirmed"
    s.commit()
    v = manager.pick(s, {"name": "  Sam   Lee ", "email": "Sam@Contoso.com", "title": "Head of Delivery"})
    s.commit()
    assert v["source"] == "settings" and v["current"] == {"name": "Sam Lee", "email": "sam@contoso.com", "title": "Head of Delivery"}
    assert role_facts(s) == [("directory", "past", "Manager: Ray Dixon, Director"),
                             ("settings", "confirmed", "Manager: Sam Lee, Head of Delivery")]
    manager.offer_from_directory(s)  # nothing offered while I've chosen someone
    assert len(role_facts(s)) == 2
    v = manager.clear(s)
    s.commit()
    assert v["source"] == "directory" and v["current"]["name"] == "Ray Dixon"
    assert role_facts(s) == [("directory", "confirmed", "Manager: Ray Dixon, Director")]


def test_clearing_a_pick_made_before_the_directory_was_confirmed(s):
    manager.pick(s, {"name": "Sam Lee"})
    manager.clear(s)
    assert role_facts(s) == []
    manager.offer_from_directory(s)
    assert role_facts(s) == [("directory", "proposed", "Manager: Ray Dixon, Director")]


def test_picking_needs_a_name(s):
    with pytest.raises(ValueError):
        manager.pick(s, {"name": " "})
    with pytest.raises(ValueError):
        manager.pick(s, {"name": "Sam", "email": "not-an-email"})


def test_migration_removes_team_lead_and_renames_people_lead(s):
    now = datetime.now(timezone.utc)
    s.add_all([
        Fact(category="role", subject="Noah West", text="Team lead (day-to-day): Noah West, in the AI Workforce team",
             status="confirmed", meta={"directory": "team_lead", "source": "directory"}, confirmed_at=now),
        Fact(category="role", subject="Old Lead", text="Team lead (day-to-day): Old Lead", status="past", meta={"directory": "team_lead"}),
        Fact(category="role", subject="Ray Dixon", text="People lead (line manager): Ray Dixon, Director", status="confirmed",
             meta={"directory": "people_lead", "source": "directory"}, confirmed_at=now),
        Fact(category="role", subject=None, text="Leads the Copilot practice", status="confirmed", meta={}),
    ])
    s.commit()
    manager.migrate(s)
    s.commit()
    rows = sorted((f.text, (f.meta or {}).get("directory")) for f in s.query(Fact))
    assert rows == [("Leads the Copilot practice", None), ("Manager: Ray Dixon, Director", "manager")]
    s.add(Fact(category="role", subject="X", text="Team lead (day-to-day): X", status="proposed", meta={"directory": "team_lead"}))
    s.commit()
    manager.migrate(s)  # only once
    assert s.query(Fact).count() == 3
    manager.offer_from_directory(s)  # the renamed fact counts: nothing new
    assert s.query(Fact).count() == 3


def test_api_and_finding_people(s):
    from api.main import app

    s.add(Item(id="i1", source="mail", thread_key="t", title="x", sender_name="Sam Lee", sender_email="sam@contoso.com",
               ts=datetime.now(timezone.utc), participants=[]))
    s.add(Item(id="i2", source="mail", thread_key="t", title="x", sender_name="Pat", sender_email=ME,
               ts=datetime.now(timezone.utc), participants=[]))
    s.commit()
    c = TestClient(app)
    assert c.get("/api/people/find?q=s").json() == []
    assert [p["email"] for p in c.get("/api/people/find?q=sam").json()] == ["sam@contoso.com"]
    assert c.get("/api/people/find?q=pat").json() == []  # not me
    assert c.get("/api/settings/manager").json()["source"] == "directory"
    r = c.put("/api/settings/manager", json={"name": "Sam Lee", "email": "sam@contoso.com", "title": "Head of Delivery"})
    assert r.status_code == 200 and r.json()["source"] == "settings"
    s.expire_all()
    assert get_state(s, manager.KEY)["name"] == "Sam Lee"
    assert c.put("/api/settings/manager", json={"name": ""}).status_code == 400
    assert c.delete("/api/settings/manager").json()["source"] == "directory"


def test_ask_knows_who_i_picked(s):
    from saw.ask import person_profile

    manager.pick(s, {"name": "Sam Lee", "email": "sam@contoso.com"})
    me = person_profile(s, ME)["people"][0]
    assert me["manager"] == "Sam Lee" and me["manager_email"] == "sam@contoso.com"
