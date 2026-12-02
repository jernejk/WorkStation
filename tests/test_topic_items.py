"""Notes and links on a topic, and asking about a topic."""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import ask
from saw.db import Base, SessionLocal, engine
from saw.models import Project


@pytest.fixture()
def c():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add(Project(id=10, name="Meridian Q7 Transformation", kind="engagement", keywords=[]))
        s.commit()
    return TestClient(app)


def test_notes_and_links(c):
    assert c.post("/api/projects/10/items", json={"kind": "link", "url": "ftp://x"}).status_code == 400
    assert c.post("/api/projects/10/items", json={"kind": "note", "text": "  "}).status_code == 400
    assert c.post("/api/projects/99/items", json={"text": "x"}).status_code == 404
    link = c.post("/api/projects/10/items", json={"kind": "link", "title": "Tracker", "url": "https://meridian/tracker"}).json()
    note = c.post("/api/projects/10/items", json={"text": "Agnes owns the governance pack."}).json()
    assert [i["id"] for i in c.get("/api/projects/10/items").json()] == [note["id"], link["id"]]
    edited = c.put(f"/api/projects/10/items/{note['id']}", json={"text": "Agnes and Luca own it."}).json()
    assert edited["text"] == "Agnes and Luca own it." and edited["updated_at"]
    assert c.put(f"/api/projects/11/items/{note['id']}", json={"text": "x"}).status_code == 404

    sess = c.post("/api/ask/sessions", json={"project_id": 10}).json()
    c.post("/api/ask/sessions", json={})
    assert [x["id"] for x in c.get("/api/ask/sessions?project_id=10").json()] == [sess["id"]]
    with SessionLocal() as s:
        ctx = ask.topic_context(s, 10)
    assert "Meridian Q7 Transformation" in ctx and 'get_project("10")' in ctx
    assert "Agnes and Luca own it." in ctx and "<https://meridian/tracker>" in ctx

    c.delete(f"/api/projects/10/items/{link['id']}")
    assert len(c.get("/api/projects/10/items").json()) == 1
