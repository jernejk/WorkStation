"""Several topics or clients made active or inactive at once, matched again once (#9)."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-active-test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import api.main as main  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import Client, Project  # noqa: E402


@pytest.fixture()
def c(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add_all([Client(id=1, name="Kestrel", domains=["kestrel.example"]),
                   Client(id=2, name="Meridian", domains=["meridian.example"], active=False)])
        s.add_all([Project(id=10, name="Data platform", client_id=1), Project(id=11, name="Intranet", client_id=1),
                   Project(id=12, name="Agent 365", kind="theme", active=False)])
        s.commit()
    asked = []
    monkeypatch.setattr(main.rematch, "request", lambda: asked.append(1))
    client = TestClient(main.app)
    client.asked = asked
    return client


def active(model):
    with SessionLocal() as s:
        return {r.id: r.active for r in s.query(model).all()}


def test_several_topics_change_with_one_save_and_one_rematch(c):
    r = c.post("/api/config/projects/active", json={"active": [12], "inactive": [10, 11]})
    assert r.status_code == 200, r.text
    assert r.json() == {"changed": 3}
    assert active(Project) == {10: False, 11: False, 12: True}
    assert c.asked == [1]


def test_nothing_to_change_matches_nothing_again(c):
    assert c.post("/api/config/projects/active", json={"active": [10], "inactive": [12]}).json() == {"changed": 0}
    assert c.asked == []


def test_clients_too(c):
    assert c.post("/api/config/clients/active", json={"active": [2], "inactive": [1]}).json() == {"changed": 2}
    assert active(Client) == {1: False, 2: True}


def test_unknown_or_contradictory_ids_change_nothing(c):
    assert c.post("/api/config/projects/active", json={"inactive": [10, 99]}).status_code == 404
    assert c.post("/api/config/projects/active", json={"active": [10], "inactive": [10]}).status_code == 422
    assert active(Project) == {10: True, 11: True, 12: False}
    assert c.asked == []
