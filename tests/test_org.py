"""My organisation (#100): name, internal domains and partners, with nothing about any one organisation built in."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-org-test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402
from saw import org  # noqa: E402
from saw.config import Settings, settings  # noqa: E402
from saw.crimes import internal_domains  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.state import get_state, set_state  # noqa: E402


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setitem(org.ENV, "org_name", "")
    monkeypatch.setitem(org.ENV, "internal_domains", [])
    monkeypatch.setitem(org.ENV, "partners", [])
    for f in ("org_name", "internal_domains", "partners"):
        monkeypatch.setattr(settings, f, getattr(settings, f))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        set_state(session, "me", {"email": "pat@contoso.com.au", "name": "Pat Example"})
        session.commit()
        yield session


@pytest.mark.parametrize("domain, name", [
    ("contoso.com", "Contoso"), ("contoso.com.au", "Contoso"), ("au.contoso.com", "Contoso"),
    ("fabrikam.co.uk", "Fabrikam"), ("northwind.io", "Northwind"), ("localhost", ""), (None, ""),
])
def test_guess_name(domain, name):
    assert org.guess_name(domain) == name


@pytest.mark.parametrize("raw, clean", [
    ("Contoso.com", "contoso.com"), ("@contoso.com", "contoso.com"), ("https://www.contoso.com/about", "contoso.com"),
    ("pat@au.contoso.com", "au.contoso.com"),
])
def test_clean_domain(raw, clean):
    assert org.clean_domain(raw) == clean


@pytest.mark.parametrize("raw", ["contoso", "not a domain.com", "", "-x.com"])
def test_clean_domain_rejects(raw):
    with pytest.raises(ValueError):
        org.clean_domain(raw)


def test_starts_from_my_sign_in_domain_only(s):
    v = org.view(s)
    assert v["name"] == "Contoso" and v["name_source"] == "domain"
    assert v["my_domain"] == "contoso.com.au" and v["internal_domains"] == [] and v["partners"] == []
    assert v["all_internal"] == ["contoso.com.au"] and not v["checked"]
    assert settings.internal_domains == ["contoso.com.au"] and settings.org_name == "Contoso"


def test_directory_company_name_wins_over_the_guess(s):
    set_state(s, "people.profiles", {"pat@contoso.com.au": {"companyName": "Contoso Pharmaceuticals"}})
    v = org.view(s)
    assert v["name"] == "Contoso Pharmaceuticals" and v["name_source"] == "directory"


def test_env_values_are_the_starting_point(s, monkeypatch):
    monkeypatch.setitem(org.ENV, "internal_domains", ["Fabrikam.com"])
    monkeypatch.setitem(org.ENV, "partners", [{"name": "Northwind", "domains": ["northwind.com"]}])
    v = org.view(s)
    assert v["all_internal"] == ["contoso.com.au", "fabrikam.com"] and v["partners"][0]["name"] == "Northwind"


def test_old_env_name_still_read(monkeypatch):
    monkeypatch.setenv("SAW_CRIME_INTERNAL_DOMAINS", '["fabrikam.com"]')
    assert Settings(_env_file=None).internal_domains == ["fabrikam.com"]


def test_save_and_classify(s):
    v = org.save(s, name="  Contoso   Group ", internal_domains=["fabrikam.com", "contoso.com.au", "FABRIKAM.com"],
                 partners=[{"name": "Northwind", "domains": ["northwind.com", "@northwind.co.nz"]}, {"name": "", "domains": []}])
    assert v["name"] == "Contoso Group" and v["name_source"] == "saved" and v["checked"]
    assert v["internal_domains"] == ["fabrikam.com"] and v["all_internal"] == ["contoso.com.au", "fabrikam.com"]
    assert v["partners"] == [{"name": "Northwind", "domains": ["northwind.com", "northwind.co.nz"]}]
    assert org.classify("a@au.fabrikam.com") == ("internal", "Contoso Group")
    assert org.classify("b@northwind.co.nz") == ("partner", "Northwind")
    assert org.classify("c@adatum.com") == ("external", None)
    assert org.classify("") == ("unknown", None)
    assert internal_domains("pat@contoso.com.au") == {"contoso.com.au", "fabrikam.com"}


def test_clearing_the_name_goes_back_to_the_suggestion(s):
    org.save(s, name="Contoso Group")
    assert org.save(s, name="")["name"] == "Contoso"


@pytest.mark.parametrize("partners, says", [
    ([{"name": "Northwind", "domains": []}], "at least one email domain"),
    ([{"name": "", "domains": ["northwind.com"]}], "Give each partner a name"),
    ([{"name": "A", "domains": ["x.com"]}, {"name": "B", "domains": ["x.com"]}], "both A and B"),
    ([{"name": "Me", "domains": ["contoso.com.au"]}], "internal domains"),
])
def test_bad_partners_are_refused(s, partners, says):
    with pytest.raises(ValueError, match=says):
        org.save(s, partners=partners)


def test_looks_right_keeps_the_values_and_stops_asking(s, monkeypatch):
    monkeypatch.setitem(org.ENV, "internal_domains", ["fabrikam.com"])
    v = org.mark_checked(s)
    assert v["checked"] and v["internal_domains"] == ["fabrikam.com"] and v["name_source"] == "domain"
    monkeypatch.setitem(org.ENV, "internal_domains", [])
    assert org.view(s)["internal_domains"] == ["fabrikam.com"]  # kept, not .env's from now on


def test_api(s):
    c = TestClient(app)
    assert c.get("/api/settings/org").json()["checked"] is False
    r = c.put("/api/settings/org", json={"internal_domains": ["fabrikam"]})
    assert r.status_code == 400 and "isn't an email domain" in r.json()["detail"]
    r = c.put("/api/settings/org", json={"name": "Contoso", "internal_domains": ["fabrikam.com"],
                                         "partners": [{"name": "Northwind", "domains": ["northwind.com"]}]})
    assert r.status_code == 200 and r.json()["all_internal"] == ["contoso.com.au", "fabrikam.com"]
    s.expire_all()
    assert get_state(s, org.KEY)["partners"] == [{"name": "Northwind", "domains": ["northwind.com"]}]
    assert c.post("/api/settings/org/checked").json()["checked"] is True


# ---------------------------------------------------------------- where it's used (#100)


@pytest.fixture()
def contoso(s):
    org.save(s, name="Contoso", internal_domains=["fabrikam.com"], partners=[{"name": "Northwind", "domains": ["northwind.com"]}])
    s.commit()
    return s


@pytest.mark.parametrize("title, name, out", [
    ("Senior Manager", "Contoso", " (Senior Manager at Contoso)"), ("", "Contoso", " (at Contoso)"),
    ("Senior Manager", "", " (Senior Manager)"), (None, "", ""),
])
def test_role(monkeypatch, title, name, out):
    monkeypatch.setattr(settings, "org_name", name)
    assert org.role(title) == out


def test_prompts_name_my_organisation_and_partners(contoso):
    from saw import ask, copilot_prompt, knowledge, topics
    from saw.analyse import SYSTEM as ANALYSE

    me = {"name": "Pat Example", "given": "Pat", "title": "Senior Manager"}
    note = org.prompt_note("Pat")
    assert "contoso.com.au, fabrikam.com are Pat's colleagues at Contoso" in note and "Northwind (northwind.com)" in note
    ask_prompt = ask.system_prompt(me)
    assert "Pat Example (Senior Manager at Contoso)" in ask_prompt and note in ask_prompt
    for template in (ANALYSE, ask.SYSTEM, knowledge.SYSTEM, topics.SYSTEM, copilot_prompt.SYSTEM):
        assert "Strant Heavy" not in template and "Tailspin" not in template
    topic = topics.SYSTEM.format(english="British English", given="Pat", role=org.role("Senior Manager"), org=org.outside(),
                                 partners="\nPartners (Northwind) work alongside Pat: they are never clients.", max_new=3)
    assert "work inside Contoso" in topic and "outside Contoso" in topic and "never clients" in topic


def test_name_crimes_know_partners(contoso):
    from saw.crimes import classify_author

    me = "pat@contoso.com.au"
    assert classify_author("a@fabrikam.com", False, me) == ("internal", "fabrikam.com")
    assert classify_author("b@northwind.com", False, me) == ("partner", "northwind.com")
    assert classify_author("c@adatum.com", False, me) == ("customer", "adatum.com")


def test_work_patterns_count_my_organisations_sites_as_admin(contoso):
    from saw import patterns

    assert patterns.site_kind("intranet.fabrikam.com") == "Time and admin"
    assert patterns.site_kind("contoso.com.au") == "Time and admin"
    assert patterns.site_kind("time.tailspin.example") == "Other"
    assert patterns.site_kind("strant.com") == "Other"
