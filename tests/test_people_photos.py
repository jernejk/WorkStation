"""Profile photos are fetched once and cached; people say whether they're internal."""
from fastapi.testclient import TestClient

from api import main
from saw.db import Base, SessionLocal, engine
from saw.models import PersonPhoto


class FakeClient:
    calls = []

    def __init__(self, *a, **k):
        pass

    def rest_bytes(self, server, path):
        FakeClient.calls.append(path)
        return (b"JPEG", "image/jpeg") if ("anika" in path or "c.vm@strantheavy" in path) else (None, None)

    def close(self):
        pass


def test_photos_cached(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "m365_client", FakeClient)
    monkeypatch.setattr(main.settings, "proxy_url", "http://proxy")
    c = TestClient(main.app)
    r = c.get("/api/people/photo?email=Anika@strantheavy.example")
    assert r.status_code == 200 and r.content == b"JPEG" and r.headers["content-type"] == "image/jpeg"
    assert c.get("/api/people/photo?email=ravi@kestrel.example").status_code == 404
    c.get("/api/people/photo?email=anika@strantheavy.example")
    c.get("/api/people/photo?email=ravi@kestrel.example")
    assert len(FakeClient.calls) == 2  # each asked once
    with SessionLocal() as s:
        assert s.get(PersonPhoto, "ravi@kestrel.example").data is None
    assert c.get("/api/people/photo?email=nope").status_code == 400


def test_people_say_which_organisation_they_are_with(monkeypatch):
    """Internal, partner or external from Settings → Your organisation; nobody's addresses are merged by name."""
    from datetime import datetime, timezone

    from saw.models import Client, Item
    from saw.state import set_state

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with SessionLocal() as s:
        set_state(s, "me", {"email": "pat@contoso.com", "name": "Pat"})
        set_state(s, "org.config", {"name": "Contoso", "internal_domains": ["fabrikam.com"],
                                    "partners": [{"name": "Northwind", "domains": ["northwind.com"]}]})
        s.add(Client(id=1, name="Adatum Corporation", domains=["adatum.com"], keywords=[]))
        for i, (email, name) in enumerate([("ana@contoso.com", "Ana"), ("ana@fabrikam.com", "Ana"), ("bo@northwind.com", "Bo"),
                                           ("cy@adatum.com", "Cy"), ("di@au.wingtip.com.au", "Di")]):
            s.add(Item(id=f"i{i}", source="mail", thread_key=f"t{i}", title="x", sender_name=name, sender_email=email,
                       ts=now, participants=[], automated=False, from_me=False))
        s.commit()
    rows = {p["email"]: (p["org"], p["org_name"], p["internal"]) for p in TestClient(main.app).get("/api/people").json()}
    assert rows == {
        "ana@contoso.com": ("internal", "Contoso", True),
        "ana@fabrikam.com": ("internal", "Contoso", True),
        "bo@northwind.com": ("partner", "Northwind", False),
        "cy@adatum.com": ("external", "Adatum Corporation", False),
        "di@au.wingtip.com.au": ("external", "Wingtip", False),
    }
