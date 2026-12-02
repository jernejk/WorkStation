"""Update check: the latest GitHub release's latest.json, against this version."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-updates-test.db")

from saw import updates  # noqa: E402
from saw.config import settings  # noqa: E402
from saw.db import Base, SessionLocal, engine  # noqa: E402
from saw.state import get_state  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "desktop"))
import release  # noqa: E402

REPO = "example-owner/WorkStation"
LATEST = f"https://github.com/{REPO}/releases/latest/download/latest.json"
NOW = datetime(2026, 10, 28, 9, tzinfo=timezone.utc)


class GitHub:
    """Just enough of github.com: the latest release's latest.json, or a 404, or a failure."""

    def __init__(self, latest=None, status=200):
        self.latest, self.status, self.calls = latest, status, []

    def client(self) -> httpx.Client:
        def handle(req: httpx.Request) -> httpx.Response:
            self.calls.append(str(req.url))
            assert str(req.url) == LATEST and req.headers["user-agent"].startswith("WorkStation/")
            if self.status != 200:
                return httpx.Response(self.status, text="nope")
            return httpx.Response(200, json=self.latest)

        return httpx.Client(transport=httpx.MockTransport(handle), headers={"User-Agent": "WorkStation/test"})


def check(s, gh: GitHub, now=NOW, force=False) -> dict:
    return updates.refresh(s, now, force, http=gh.client())


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(settings, "updates_repo", REPO)
    monkeypatch.setattr(updates, "APP_VERSION", "0.5.1")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def test_versions_compare_as_numbers():
    assert updates.is_newer("0.5.10", "0.5.9")
    assert updates.is_newer("1.0", "0.9.9")
    assert not updates.is_newer("0.5.1", "0.5.1")
    assert not updates.is_newer("junk", "0.5.1") and not updates.is_newer(None, "0.5.1")


def test_latest_json_says_what_is_new(s):
    gh = GitHub({"version": "0.5.2", "title": "0.5.2 – 28 October 2026", "published": "2026-10-28T09:00:00+11:00",
                 "installer": "WorkStation-Setup-0.5.2.exe", "notes": "- **Updates**: WorkStation tells you.",
                 "unknown": "ignored"})
    assert check(s, gh) == {"update_check": "ok"}
    out = updates.summary(s)
    assert out["available"] and out["current"] == "0.5.1" and out["enabled"]
    assert out["folder_url"] == f"https://github.com/{REPO}/releases"
    assert out["latest"]["version"] == "0.5.2" and out["latest"]["notes"].startswith("- **Updates**")
    assert out["latest"]["installer_url"] == f"https://github.com/{REPO}/releases/download/v0.5.2/WorkStation-Setup-0.5.2.exe"
    assert "unknown" not in out["latest"]


def test_no_release_yet_is_not_an_error(s):
    assert check(s, GitHub(status=404)) == {"update_check": "ok"}
    out = updates.summary(s)
    assert out["latest"] is None and not out["available"] and out["error"] is None


def test_once_a_day_and_errors_kept_with_the_last_answer(s):
    check(s, GitHub({"version": "0.5.2", "installer": "WorkStation-Setup-0.5.2.exe"}))
    again = GitHub({"version": "0.5.3", "installer": "WorkStation-Setup-0.5.3.exe"})
    assert check(s, again, NOW + timedelta(hours=23)) == {} and not again.calls

    assert check(s, GitHub(status=503), NOW + timedelta(hours=25)) == {"update_check": "error"}
    out = updates.summary(s)
    assert "503" in out["error"] and out["available"] and out["latest"]["version"] == "0.5.2"
    # After a failure it tries again sooner.
    assert check(s, again, NOW + timedelta(hours=29)) == {"update_check": "ok"}
    assert get_state(s, "updates")["error"] is None and updates.summary(s)["latest"]["version"] == "0.5.3"


def test_a_latest_json_that_isnt_one_is_an_error(s):
    assert check(s, GitHub({"version": "not a version"})) == {"update_check": "error"}
    assert check(s, GitHub({"version": "0.5.2", "installer": "../../evil.exe"}), force=True) == {"update_check": "error"}
    assert "won't download" in updates.summary(s)["error"]


def test_up_to_date_and_turned_off(s, monkeypatch):
    check(s, GitHub({"version": "0.5.1", "installer": "WorkStation-Setup-0.5.1.exe"}))
    assert not updates.summary(s)["available"]
    monkeypatch.setattr(settings, "updates_repo", "")
    off = GitHub({"version": "9.9.9"})
    assert updates.refresh(s, NOW, True, http=off.client()) == {} and not off.calls
    assert updates.summary(s)["enabled"] is False


@pytest.mark.parametrize("name,version", [("WorkStation-Setup-0.6.0.exe", "0.6.0"), ("StationAtWork-Setup-0.5.7.exe", "0.5.7"),
                                          ("workstation-setup-1.2.exe", "1.2")])
def test_installers_before_and_after_the_rename(name, version):
    assert updates.SETUP.match(name).group(1) == version


@pytest.mark.parametrize("name", ["WorkStation-Setup.exe", "StationAtWork-Setup.exe", "Other-Setup-1.0.exe"])
def test_not_an_installer_version(name):
    assert not updates.SETUP.match(name)


def test_what_the_sharepoint_folder_said_is_ignored(monkeypatch):
    """0.8.0 and earlier checked a SharePoint folder: what they found there isn't shown, and GitHub is checked."""
    monkeypatch.setattr(settings, "updates_repo", REPO)
    old = {"folder_url": "https://example.sharepoint.com/sites/x/WorkStation", "source": "https://example.sharepoint.com/sites/x/WorkStation",
           "checked_at": datetime.now(timezone.utc).isoformat(), "latest": {"version": "0.8.0"}, "error": None}
    assert updates._current(old) == {}
    assert updates._current({**old, "source": REPO}) == {**old, "source": REPO}


@pytest.mark.parametrize("name", ["../x.exe", "a/b.zip", "", "x y.zip", ".hidden", "a" * 200])
def test_only_release_file_names_are_downloaded(name):
    with pytest.raises(updates.UpdateError, match="won't download"):
        updates.asset_url("0.9.0", name, REPO)


def test_latest_json_can_name_everyones_ai_model(s):
    have = {"version": "0.5.1", "installer": "WorkStation-Setup-0.5.1.exe", "ai_model": "gpt-6.1-terra"}
    check(s, GitHub(have))
    assert updates.wanted_model(s) == "gpt-6.1-terra"
    # latest.json unreadable for a day: the model it named still stands (no flip back to the default).
    check(s, GitHub(status=500), NOW + timedelta(days=1))
    assert updates.wanted_model(s) == "gpt-6.1-terra"
    # Taken out of latest.json: not set.
    check(s, GitHub({k: v for k, v in have.items() if k != "ai_model"}), NOW + timedelta(days=2))
    assert updates.wanted_model(s) is None


def test_only_a_model_name_counts(s):
    for junk in ("gpt 6", "../x", "", 42, "a" * 65):
        check(s, GitHub({"version": "0.5.1", "installer": "WorkStation-Setup-0.5.1.exe", "ai_model": junk}), force=True)
        assert updates.wanted_model(s) is None


def test_the_release_page_puts_pictures_under_their_items(tmp_path):
    """release.py notes: the changelog's section with docs/releases/<version>.md's pictures under the items they show,
    small and linked to full size, links pointing at the tag."""
    (tmp_path / "CHANGELOG.md").write_text(
        "## 0.5.2 – 28 October 2026\n\n### Faster\n\n- **Quick**: yes.\n\n  More detail.\n\n- **Slow**: no.\n\n"
        "### Kinder\n\n- **Gentle**: always.\n", encoding="utf-8")
    plain = release.release_page(tmp_path, "0.5.2", "owner/WorkStation")
    assert plain.startswith("### Faster\n\n- **Quick**: yes.") and plain.endswith("- **Gentle**: always.\n")
    (tmp_path / "docs" / "images").mkdir(parents=True)
    for name in ("a.png", "b.png", "c.png"):
        (tmp_path / "docs" / "images" / name).write_bytes(b"png")
    (tmp_path / "docs" / "guide.md").write_text("guide", encoding="utf-8")
    (tmp_path / "docs" / "releases").mkdir()
    extra = tmp_path / "docs" / "releases" / "0.5.2.md"
    extra.write_text("<!-- how this works -->\nSee [the guide](../guide.md) · [elsewhere](https://example.com/x)\n\n"
                     "### Quick\n\n![A \"one\"](../images/a.png)\n\n### gentle\n\n![B](../images/b.png) ![C](../images/c.png)\n",
                     encoding="utf-8")
    page = release.release_page(tmp_path, "0.5.2", "owner/WorkStation")
    raw = "https://raw.githubusercontent.com/owner/WorkStation/v0.5.2/docs/images/"
    assert page.startswith("See [the guide](https://github.com/owner/WorkStation/blob/v0.5.2/docs/guide.md) · "
                           "[elsewhere](https://example.com/x)\n\n### Faster")
    assert "how this works" not in page
    a = f'  <a href="{raw}a.png"><img src="{raw}a.png" alt="A &quot;one&quot;" width="560"></a>'
    assert f"  More detail.\n\n{a}\n\n- **Slow**: no.\n\n### Kinder" in page
    assert page.endswith(f'- **Gentle**: always.\n\n  <a href="{raw}b.png"><img src="{raw}b.png" alt="B" width="400"></a> '
                         f'<a href="{raw}c.png"><img src="{raw}c.png" alt="C" width="400"></a>\n')
    extra.write_text("### Nowhere\n\n![A](../images/a.png)\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Nowhere"):
        release.release_page(tmp_path, "0.5.2", "owner/WorkStation")
    extra.write_text("### Quick\n\n![Gone](../images/missing.png)\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="isn't there"):
        release.release_page(tmp_path, "0.5.2", "owner/WorkStation")


def test_releasing_writes_latest_json(s, tmp_path):
    """release.py latest: the changelog's section, the installer's hash, the packs and the AI model, read back by the check."""
    (tmp_path / "config").mkdir()
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## 0.5.2 – 28 October 2026\n\n### Faster\n\n- **Quick**: yes.\n\n"
                                           "## 0.5.1 – 1 October 2026\n\n- old\n", encoding="utf-8")
    setup = tmp_path / "WorkStation-Setup-0.5.2.exe"
    setup.write_bytes(b"installer")
    packs = {"manifest": "manifest.json", "manifest_sha256": "a" * 64, "packs": {"full": {"name": "files.zip", "size": 1, "sha256": "b" * 64}}}
    out = release.latest(tmp_path, "0.5.2", setup, packs)
    assert out["title"] == "0.5.2 – 28 October 2026" and out["notes"] == "### Faster\n\n- **Quick**: yes."
    assert out["size"] == 9 and out["sha256"] == release.sha256(setup) and out["full"] is False and "ai_model" not in out
    (tmp_path / "config" / "ai_model.txt").write_text("# everyone's model\ngpt-6.1-terra\n", encoding="utf-8")
    assert release.latest(tmp_path, "0.5.2", setup, packs)["ai_model"] == "gpt-6.1-terra"
    assert release.latest(tmp_path, "0.5.2", setup, packs, model="gpt-5-mini")["ai_model"] == "gpt-5-mini"  # given wins
    with pytest.raises(SystemExit, match="model name"):
        release.latest(tmp_path, "0.5.2", setup, packs, model="gpt 6")
    with pytest.raises(SystemExit, match="no section for 0.9.9"):
        release.latest(tmp_path, "0.9.9", setup, packs)
    check(s, GitHub(json.loads(json.dumps(out))))
    got = updates.summary(s)["latest"]
    assert got["version"] == "0.5.2" and got["packs"] == packs["packs"] and updates.wanted_model(s) is None
