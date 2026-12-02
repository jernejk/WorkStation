from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import APP_VERSION
from saw.db import Base, SessionLocal, engine
from saw.models import Run


@pytest.fixture()
def c():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return TestClient(app)


def test_a_new_install_gets_every_intro_once(c):
    assert c.get("/api/intros").json() == {"since": None, "seen": {}, "current": APP_VERSION}
    out = c.post("/api/intros", json={"path": "/asks"}).json()
    assert out["seen"] == {"/asks": APP_VERSION} and out["since"] is None
    assert c.get("/api/intros").json()["seen"] == {"/asks": APP_VERSION}


def test_someone_who_used_it_before_only_hears_whats_changed(c):
    with SessionLocal() as s:
        s.add(Run(started_at=datetime.now(timezone.utc)))
        s.commit()
    assert c.get("/api/intros").json()["since"] == "0.6.0"


def test_intros_can_start_again(c):
    c.post("/api/intros", json={"path": "/asks"})
    assert c.post("/api/intros/reset").json() == {"since": None, "seen": {}, "current": APP_VERSION}
