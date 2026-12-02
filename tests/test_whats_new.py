"""What's new after an update: which versions' highlights, the installer's note, fresh installs, and the oath."""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from saw import whats_new
from saw.config import settings
from saw.db import Base, SessionLocal, engine
from saw.models import Run
from saw.state import get_state

HIGHLIGHTS = """# What's new

Intro.

## Next version

- **Unfinished draft.** Never a release.

## 0.6.1

- **Brand new.** For the next one.

## 0.6.0

- **Big thing.** It helps.
- **Second thing.** Also helps.

## 0.5.9

- **Small thing.** Nice.

## 0.5.8

## 0.5.0

- **Old thing.** Long ago.
"""


@pytest.fixture()
def s(monkeypatch, tmp_path):
    (tmp_path / "whats_new.md").write_text(HIGHLIGHTS, encoding="utf-8")
    (tmp_path / "station_facts.txt").write_text("# a comment\nThe Moon is made of status reports.\n", encoding="utf-8")
    (tmp_path / "station_tips.txt").write_text("# a comment\nPress / to search.\n", encoding="utf-8")
    monkeypatch.setattr(whats_new, "DATA", tmp_path)
    monkeypatch.setattr(whats_new, "CHANGELOG", tmp_path / "CHANGELOG.md")  # missing: falls back to the highlights
    monkeypatch.setattr(whats_new, "APP_VERSION", "0.6.0")
    monkeypatch.setattr(settings, "upgrade_note_file", str(tmp_path / "upgraded-from.txt"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        yield session


def note(version: str) -> None:
    open(settings.upgrade_note_file, "w", encoding="utf-8").write(version)


def test_highlights_since_the_installers_note_newest_first(s):
    note("0.5.8")
    out = whats_new.pending(s)
    assert out["since"] == "0.5.8" and out["current"] == "0.6.0"
    assert [x["version"] for x in out["sections"]] == ["0.6.0", "0.5.9"]  # not 0.5.8 itself, nor older
    assert out["sections"][0]["items"] == ["**Big thing.** It helps.", "**Second thing.** Also helps."]
    assert out["fact"] == "The Moon is made of status reports." and out["pledges"] == 0


def test_the_oath_is_remembered_and_counted(s):
    note("0.5.9")
    assert whats_new.acknowledge(s, objected=True) == {"pledges": 1, "objections": 1}
    assert whats_new.pending(s) is None
    import os
    assert not os.path.exists(settings.upgrade_note_file)  # the note is used up

    whats_new.APP_VERSION = "0.6.1"  # the next update: from what WorkStation last showed, no note needed (put back by monkeypatch)
    out = whats_new.pending(s)
    assert out["since"] == "0.6.0" and [x["version"] for x in out["sections"]] == ["0.6.1"]
    assert out["pledges"] == 1 and out["objections"] == 1


def test_a_fresh_install_shows_nothing_ever_for_this_version(s):
    whats_new.on_start(s)
    assert get_state(s, whats_new.KEY)["seen"] == "0.6.0" and whats_new.pending(s) is None


def test_used_before_this_existed_without_a_note_shows_this_version_only(s):
    s.add(Run(trigger="schedule", status="ok"))
    s.flush()
    whats_new.on_start(s)
    out = whats_new.pending(s)
    assert out["since"] is None and [x["version"] for x in out["sections"]] == ["0.6.0"]


def test_nothing_after_a_reinstall_or_a_downgrade(s):
    note("0.6.0")
    assert whats_new.pending(s) is None
    note("0.7.0")
    assert whats_new.pending(s) is None


def test_the_shipped_highlights_and_facts_read(monkeypatch):
    monkeypatch.setattr(whats_new, "DATA", whats_new.Path(whats_new.__file__).resolve().parent / "data")
    assert whats_new.facts() and all(len(f) < 160 for f in whats_new.facts())
    assert whats_new.tips() and all(len(t) < 160 for t in whats_new.tips())
    for h in whats_new.highlights():
        assert h["items"] and all(i.startswith("**") for i in h["items"])
    public = whats_new.Path(whats_new.__file__).resolve().parent.parent / "frontend" / "public"
    for h in whats_new.highlights():  # every video named is there to play, and small enough for Update now
        if h["video"]:
            f = public / h["video"].lstrip("/")
            assert f.is_file() and f.stat().st_size < 4_000_000, h["video"]


def test_the_newest_video_of_the_versions_shown_plays_and_about_has_the_latest(s, tmp_path, monkeypatch):
    (tmp_path / "whats_new.md").write_text(HIGHLIGHTS.replace("## 0.5.9\n", "## 0.5.9\n\nVideo: 0.5.9.webm\n"), encoding="utf-8")
    note("0.5.8")
    out = whats_new.pending(s)
    assert out["video"] == {"version": "0.5.9", "url": "/whats-new/0.5.9.webm"}  # 0.6.0 has none
    assert [x["items"] for x in out["sections"] if x["version"] == "0.5.9"] == [["**Small thing.** Nice."]]
    assert whats_new.latest_video() == {"version": "0.5.9", "url": "/whats-new/0.5.9.webm"}
    note("0.5.9")
    assert whats_new.pending(s)["video"] is None  # theirs was 0.5.9: its video isn't new to them


def test_drafts_never_become_the_current_versions_highlights_or_publication(s, tmp_path, monkeypatch):
    monkeypatch.setattr(whats_new, "APP_VERSION", "0.6.2")
    note("0.6.1")
    (tmp_path / "CHANGELOG.md").write_text("## Next version\n- Still in flight.\n## 0.6.1\n", encoding="utf-8")
    assert whats_new.pending(s) is None
    assert "0.6.2" not in [h["version"] for h in whats_new.highlights()]
    assert whats_new.published() == [("0.6.1", None)]


def test_one_fact_per_version_and_every_fact_once_before_any_repeat(s, tmp_path):
    (tmp_path / "station_facts.txt").write_text("A.\nB.\nC.\n", encoding="utf-8")
    note("0.5.0")
    first = whats_new.pending(s)["fact"]
    assert all(whats_new.pending(s)["fact"] == first for _ in range(5))  # reloading doesn't change it
    seen = [first]
    for v in ("0.6.1", "0.6.2"):  # later updates, each with its own highlights
        whats_new.acknowledge(s)
        whats_new.APP_VERSION = v
        (tmp_path / "whats_new.md").write_text(HIGHLIGHTS + f"\n## {v}\n\n- **New.** Yes.\n", encoding="utf-8")
        seen.append(whats_new.pending(s)["fact"])
    assert sorted(seen) == ["A.", "B.", "C."]  # all three, no repeats
    whats_new.acknowledge(s)
    whats_new.APP_VERSION = "0.6.3"
    (tmp_path / "whats_new.md").write_text(HIGHLIGHTS + "\n## 0.6.3\n\n- **New.** Yes.\n", encoding="utf-8")
    assert whats_new.pending(s)["fact"] != seen[-1]  # starting again, but not with the one just shown


def test_waiting_lines(s):
    out = TestClient(app).get("/api/waiting-lines").json()
    assert out == {"facts": ["The Moon is made of status reports."], "tips": ["Press / to search."]}


def test_api(s):
    note("0.5.9")
    c = TestClient(app)
    p = c.get("/api/whats-new").json()["pending"]
    assert [x["version"] for x in p["sections"]] == ["0.6.0"]
    assert c.post("/api/whats-new/oath", json={}).json() == {"pledges": 1, "objections": 0}
    assert c.get("/api/whats-new").json()["pending"] is None


CHANGELOG = """# WorkStation changelog

## Next version

- Not out yet.

## 0.6.5 – 10 November 2026
## 0.6.4 – 2 November 2026
## 0.6.3 – 2 November 2026
## 0.6.2 – 2 November 2026
## 0.6.1 – 2 November 2026
## 0.6.0 – 2 November 2026

### Not a version

## 0.5.7 – 29 October 2026
## 0.5.6 – 28 October 2026
## 0.5.3 – October 2026
"""


@pytest.mark.parametrize(("since", "stops", "days", "heading", "remark"), [
    ("0.6.4", 1, 8, "All aboard 0.6.5", ""),
    ("0.6.2", 3, 8, "Welcome back aboard 0.6.5", "You've missed a stop or two. Here's what went past the window."),
    ("0.6.0", 5, 8, "All aboard 0.6.5. Ticket, please",
     "The conductor squints. This ticket's from 0.6.0, 8 days ago. Where have you been?"),
    ("0.5.7", 6, 12, "All aboard 0.6.5. Ticket, please",
     "The conductor squints. This ticket's from 0.5.7, 12 days ago. Where have you been?"),
])
def test_how_long_they_have_been_away(monkeypatch, tmp_path, since, stops, days, heading, remark):
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    monkeypatch.setattr(whats_new, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(whats_new, "APP_VERSION", "0.6.5")
    out = whats_new.away(since, today=whats_new.date(2026, 11, 10))
    assert (out["stops"], out["days"], out["heading"], out["remark"]) == (stops, days, heading, remark)
    assert out["versions"][0] == "0.6.5" and len(out["versions"]) == stops and since not in out["versions"]


def test_the_version_just_before_a_new_series_is_one_stop(monkeypatch, tmp_path):
    """#182: 0.7.1 to 0.8.0, four days apart, is just "All aboard", not a museum piece."""
    (tmp_path / "CHANGELOG.md").write_text("## 0.8.0 – 17 November 2026\n## 0.7.1 – 13 November 2026\n## 0.7.0 – 12 November 2026\n",
                                           encoding="utf-8")
    monkeypatch.setattr(whats_new, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(whats_new, "APP_VERSION", "0.8.0")
    out = whats_new.away("0.7.1", today=whats_new.date(2026, 11, 17))
    assert (out["stops"], out["days"], out["heading"], out["remark"]) == (1, 4, "All aboard 0.8.0", "")
    assert whats_new.away("0.7.0", today=whats_new.date(2026, 11, 17))["heading"] == "Welcome back aboard 0.8.0"


def test_eight_stops_in_one_series_is_disbelief_too_and_unknown_dates_are_kind(monkeypatch, tmp_path):
    many = "## Next version\n" + "".join(f"## 0.7.{n}\n" for n in range(9))
    (tmp_path / "CHANGELOG.md").write_text(many, encoding="utf-8")
    monkeypatch.setattr(whats_new, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(whats_new, "APP_VERSION", "0.7.9")
    out = whats_new.away("0.7.1")
    assert out["stops"] == 8 and out["days"] is None
    assert out["remark"] == "A 0.7.1 ticket? These haven't been issued since who knows when. Is this a museum piece? Hop on anyway."
    assert out["versions"][0] == "0.7.9"  # the running version is counted, but draft notes are not shown
    assert whats_new.away("0.7.3")["heading"] == "All aboard 0.7.9. Ticket, please"


def test_pending_says_how_far_behind_and_counts_versions_without_highlights(s, tmp_path):
    (tmp_path / "CHANGELOG.md").write_text("## Next version\n## 0.5.9 – 1 October 2026\n## 0.5.8 – 1 September 2025\n", encoding="utf-8")
    note("0.5.8")
    out = whats_new.pending(s)
    assert out["open_sections"] == 3
    assert out["away"]["versions"] == ["0.6.0", "0.5.9"] and out["away"]["remark"] == "You've missed a stop or two. Here's what went past the window."
