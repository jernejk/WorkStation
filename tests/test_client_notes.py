"""#113: a client has its own Notes & links and Ask, as a topic does."""
import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import ask
from saw.db import Base, SessionLocal, engine
from saw.models import Client, Project, TopicItem


@pytest.fixture()
def c():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        cl = Client(name="Contoso", domains=["contoso.com"])
        s.add(cl)
        s.flush()
        s.add(Project(name="Contoso Migration", kind="engagement", client_id=cl.id))
        s.commit()
    return TestClient(app)


def ids():
    with SessionLocal() as s:
        return s.query(Client).one().id, s.query(Project).one().id


def test_a_client_has_its_own_notes_and_links(c):
    cid, pid = ids()
    note = c.post(f"/api/clients/{cid}/items", json={"kind": "note", "text": "Prefers Teams to email"}).json()
    c.post(f"/api/clients/{cid}/items", json={"kind": "link", "url": "https://contoso.sharepoint.com/sites/x", "title": "Their site"})
    c.post(f"/api/projects/{pid}/items", json={"kind": "note", "text": "Cutover in March"})
    assert [i["kind"] for i in c.get(f"/api/clients/{cid}/items").json()] == ["link", "note"]
    assert [i["text"] for i in c.get(f"/api/projects/{pid}/items").json()] == ["Cutover in March"]  # kept apart

    assert c.put(f"/api/clients/{cid}/items/{note['id']}", json={"kind": "note", "text": "Prefers Teams"}).json()["text"] == "Prefers Teams"
    assert c.put(f"/api/projects/{pid}/items/{note['id']}", json={"kind": "note", "text": "x"}).status_code == 404  # not the topic's
    c.delete(f"/api/clients/{cid}/items/{note['id']}")
    assert len(c.get(f"/api/clients/{cid}/items").json()) == 1
    assert c.post("/api/clients/999/items", json={"kind": "note", "text": "x"}).status_code == 404


def test_ask_on_a_client_is_about_that_client(c):
    cid, _ = ids()
    c.post(f"/api/clients/{cid}/items", json={"kind": "note", "text": "Prefers Teams to email"})
    sess = c.post("/api/ask/sessions", json={"client_id": cid}).json()
    assert sess["client_id"] == cid and sess["project_id"] is None
    assert [x["id"] for x in c.get(f"/api/ask/sessions?client_id={cid}").json()] == [sess["id"]]
    with SessionLocal() as s:
        ctx = ask.topic_context(s, None, cid)
    assert 'the client "Contoso"' in ctx and "Contoso Migration" in ctx and "Prefers Teams to email" in ctx
    assert 'get_project("Contoso")' in ctx


def test_the_conversation_drawer_still_reaches_its_items(c):
    assert c.get("/api/threads/some-thread/items").status_code != 422  # not caught by the topic/client item routes
