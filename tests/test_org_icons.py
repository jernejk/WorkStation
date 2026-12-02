"""Organisations' icons from their own websites (#100): safe to fetch, cached, never from a third party."""

import os

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-orgicons-test.db")

from datetime import datetime, timedelta, timezone  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from saw import org_icons  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.models import OrgIcon  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
HOME = (b'<html><head><link rel="icon" href="/favicon-32.png" sizes="32x32">'
        b'<link rel="apple-touch-icon" href="https://cdn.contoso.com/touch.png"></head></html>')


def site(routes: dict[str, httpx.Response], seen: list[str] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if seen is not None:
            seen.append(url)
        return routes.get(url) or httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def public(monkeypatch):
    monkeypatch.setattr(org_icons, "_public", lambda host: not host.startswith("intranet."))


@pytest.mark.parametrize("domain, base", [
    ("contoso.com", "contoso.com"), ("au.contoso.com", "contoso.com"), ("mail.contoso.com.au", "contoso.com.au"),
    ("fabrikam.co.uk", "fabrikam.co.uk"), ("Contoso.COM", "contoso.com"),
])
def test_base_domain(domain, base):
    assert org_icons.base_domain(domain) == base


def test_base_domain_refuses_nonsense():
    with pytest.raises(ValueError):
        org_icons.base_domain("not a domain")


def test_icon_urls_best_first():
    urls = org_icons.icon_urls("https://contoso.com/", HOME.decode())
    assert urls == ["https://cdn.contoso.com/touch.png", "https://contoso.com/favicon-32.png", "https://contoso.com/favicon.ico"]
    assert org_icons.icon_urls("https://contoso.com/", "") == ["https://contoso.com/favicon.ico"]
    assert org_icons.icon_urls("https://contoso.com/", '<link rel="icon" href="http://contoso.com/x.png">') == ["https://contoso.com/favicon.ico"]


@pytest.mark.parametrize("data, mime", [
    (PNG, "image/png"), (b"\xff\xd8\xff" + b"\x00" * 100, "image/jpeg"), (b"\x00\x00\x01\x00" + b"\x00" * 100, "image/x-icon"),
    (b'<svg xmlns="http://www.w3.org/2000/svg">' + b" " * 60 + b"</svg>", "image/svg+xml"),
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script>' + b" " * 40 + b"</svg>", None),
    (b"<html>" + b" " * 100, None), (PNG[:20], None),
])
def test_sniff(data, mime):
    assert org_icons.sniff(data) == mime


def test_fetch_prefers_the_touch_icon():
    seen = []
    t = site({"https://contoso.com/": httpx.Response(200, headers={"content-type": "text/html"}, content=HOME),
              "https://cdn.contoso.com/touch.png": httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)}, seen)
    assert org_icons.fetch("au.contoso.com", transport=t) == ("image/png", PNG, "https://cdn.contoso.com/touch.png")
    assert seen == ["https://contoso.com/", "https://cdn.contoso.com/touch.png"]


def test_fetch_falls_back_to_www_and_favicon():
    t = site({"https://www.contoso.com/": httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html></html>"),
              "https://www.contoso.com/favicon.ico": httpx.Response(200, content=b"\x00\x00\x01\x00" + b"\x00" * 100)})
    mime, _, source = org_icons.fetch("contoso.com", transport=t)
    assert mime == "image/x-icon" and source == "https://www.contoso.com/favicon.ico"


def test_fetch_never_leaves_https_or_goes_inside():
    seen = []
    t = site({"https://contoso.com/": httpx.Response(301, headers={"location": "http://contoso.com/"}),
              "https://www.contoso.com/": httpx.Response(302, headers={"location": "https://intranet.contoso.com/"}),
              "https://www.contoso.com/favicon.ico": httpx.Response(302, headers={"location": "https://intranet.contoso.com/i.png"})}, seen)
    assert org_icons.fetch("contoso.com", transport=t) is None
    assert not any(u.startswith("http://") or "intranet." in u for u in seen)


def test_fetch_ignores_a_page_that_lies_about_its_type():
    t = site({"https://contoso.com/": httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html></html>"),
              "https://contoso.com/favicon.ico": httpx.Response(200, headers={"content-type": "image/png"}, content=b"<html>" + b" " * 100)})
    assert org_icons.fetch("contoso.com", transport=t) is None


def test_too_big_is_refused():
    t = site({"https://contoso.com/": httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html></html>"),
              "https://contoso.com/favicon.ico": httpx.Response(200, content=PNG + b"\x00" * org_icons.MAX_ICON)})
    assert org_icons.fetch("contoso.com", transport=t) is None


@pytest.fixture()
def s():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def test_cached_including_none(s, monkeypatch):
    calls = []
    answers = {"contoso.com": ("image/png", PNG, "https://contoso.com/favicon.ico"), "fabrikam.com": None}
    monkeypatch.setattr(org_icons, "fetch", lambda d: calls.append(d) or answers[d])
    assert org_icons.icon(s, "au.contoso.com").data == PNG
    assert org_icons.icon(s, "contoso.com").data == PNG
    assert org_icons.icon(s, "fabrikam.com").data is None
    assert org_icons.icon(s, "fabrikam.com").data is None
    assert calls == ["contoso.com", "fabrikam.com"]
    row = s.get(OrgIcon, "fabrikam.com")
    row.fetched_at = datetime.now(timezone.utc) - timedelta(days=org_icons.RETRY_DAYS + 1)
    s.commit()
    answers["fabrikam.com"] = ("image/png", PNG, "x")
    assert org_icons.icon(s, "fabrikam.com").data == PNG and calls[-1] == "fabrikam.com"


def test_a_failed_refresh_keeps_the_old_icon(s, monkeypatch):
    s.add(OrgIcon(domain="contoso.com", mime="image/png", data=PNG, source="x",
                  fetched_at=datetime.now(timezone.utc) - timedelta(days=org_icons.REFRESH_DAYS + 1)))
    s.commit()
    monkeypatch.setattr(org_icons, "fetch", lambda d: None)
    assert org_icons.icon(s, "contoso.com").data == PNG


def test_turned_off_contacts_nobody(s, monkeypatch):
    monkeypatch.setattr(settings, "org_icons", False)
    monkeypatch.setattr(org_icons, "fetch", lambda d: pytest.fail("fetched while turned off"))
    assert org_icons.icon(s, "contoso.com") is None


def test_api(s, monkeypatch):
    from api.main import app

    monkeypatch.setattr(org_icons, "fetch", lambda d: ("image/svg+xml", b"<svg/>" + b" " * 70, "x") if d == "contoso.com" else None)
    c = TestClient(app)
    r = c.get("/api/orgs/icon?domain=contoso.com")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
    assert c.get("/api/orgs/icon?domain=fabrikam.com").status_code == 404
    assert c.get("/api/orgs/icon?domain=nope").status_code == 400
