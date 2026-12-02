"""#129: the example clients and topics aren't seeded, and earlier installs' untouched ones are removed once."""
import pytest

from saw import pipeline
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import Client, Project, Thread, TopicItem
from saw.state import get_state


def seed_examples(s, theme=True):
    contoso = Client(name="Contoso", domains=["contoso.com"], keywords=["contoso"], active=True)
    fabrikam = Client(name="Fabrikam", domains=["fabrikam.com"], keywords=[], active=True)
    s.add_all([contoso, fabrikam])
    s.flush()
    s.add_all([
        Project(name="Contoso Copilot rollout", kind="engagement", client_id=contoso.id, domains=[], keywords=[], active=True),
        Project(name="Fabrikam governance", kind="opportunity", client_id=fabrikam.id, domains=[], keywords=["governance framework"], active=True),
    ])
    if theme:
        s.add(Project(name="Agent 365", kind="theme", domains=[], keywords=["agent 365", "agent365"], active=True))
    s.flush()
    return contoso, fabrikam


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def names(s):
    return sorted(c.name for c in s.query(Client)), sorted(p.name for p in s.query(Project))


def test_untouched_examples_are_removed_once(s):
    seed_examples(s)
    assert sorted(pipeline.remove_example_seed(s)) == ["Contoso", "Contoso Copilot rollout", "Fabrikam", "Fabrikam governance"]
    s.commit()
    assert names(s) == ([], ["Agent 365"])  # the theme is a real subject: kept
    assert get_state(s, pipeline.EXAMPLE_KEY)["removed"]
    seed_examples(s, theme=False)  # someone adds them back on purpose: left alone
    assert pipeline.remove_example_seed(s) == []


def test_examples_someone_has_used_are_kept(s):
    contoso, fabrikam = seed_examples(s)
    s.add(Thread(key="t1", source="mail", title="Kickoff", client_id=contoso.id, client_locked=True))
    gov = s.query(Project).filter(Project.name == "Fabrikam governance").one()
    gov.keywords = ["governance framework", "board pack"]  # edited
    s.flush()
    assert pipeline.remove_example_seed(s) == ["Contoso Copilot rollout"]
    s.commit()
    assert names(s) == (["Contoso", "Fabrikam"], ["Agent 365", "Fabrikam governance"])


def test_notes_keep_an_example_client(s):
    contoso, fabrikam = seed_examples(s)
    s.add(TopicItem(client_id=fabrikam.id, kind="note", text="Real client after all"))
    s.flush()
    removed = pipeline.remove_example_seed(s)
    assert "Fabrikam" not in removed and "Contoso" in removed


def test_a_new_install_seeds_nothing_from_the_example(s, tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "projects.example.yaml").write_text("clients:\n  - name: Contoso\nprojects:\n  - name: Contoso Copilot rollout\n", encoding="utf-8")
    monkeypatch.setattr(settings, "projects_file", str(cfg / "projects.yaml"))
    pipeline.seed_projects_if_empty()
    with SessionLocal() as s2:
        assert names(s2) == ([], [])
    (cfg / "projects.yaml").write_text("clients:\n  - name: Northwind\n    domains: [northwind.com]\n", encoding="utf-8")
    pipeline.seed_projects_if_empty()
    with SessionLocal() as s2:
        assert names(s2) == (["Northwind"], [])  # a real projects.yaml still seeds
