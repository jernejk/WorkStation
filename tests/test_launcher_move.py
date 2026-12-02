"""The desktop launcher's one-time move of the data folder from Station @ Work's name to WorkStation's (0.6.0)."""
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("winreg")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "desktop"))
_home = os.environ.get("SAW_HOME")
os.environ["SAW_HOME"] = str(Path(__file__).parent / "_unused_home")  # so importing it doesn't move real data
import launcher  # noqa: E402

if _home is None:
    del os.environ["SAW_HOME"]
else:
    os.environ["SAW_HOME"] = _home


def _data(root: Path) -> None:
    (root / "app" / "pgdata").mkdir(parents=True)
    (root / "app" / "pgdata" / "PG_VERSION").write_text("16")
    (root / "app" / "extension").mkdir()
    (root / "app" / "extension" / "manifest.json").write_text("{}")


def test_moves_once_and_leaves_a_link(tmp_path):
    old, new = tmp_path / "StationAtWork", tmp_path / "WorkStation"
    _data(old)
    root, note = launcher.move_data(old, new)
    assert root == new and note.startswith("moved")
    assert (new / "app" / "pgdata" / "PG_VERSION").read_text() == "16"
    assert old.is_junction() and (old / "app" / "extension" / "manifest.json").exists()  # where Edge loads the extension
    assert launcher.move_data(old, new) == (new, None)
    os.rmdir(old)


def test_nothing_to_move(tmp_path):
    assert launcher.move_data(tmp_path / "StationAtWork", tmp_path / "WorkStation") == (tmp_path / "WorkStation", None)


def test_merges_into_a_new_folder_that_already_exists(tmp_path):
    old, new = tmp_path / "StationAtWork", tmp_path / "WorkStation"
    _data(old)
    (old / "app" / "upgraded-from.txt").write_text("0.5.6")
    (new / "app").mkdir(parents=True)
    (new / "app" / "upgraded-from.txt").write_text("0.5.7")
    root, note = launcher.move_data(old, new)
    assert root == new and "StationAtWork.leftover" in note
    assert (new / "app" / "pgdata" / "PG_VERSION").exists() and (new / "app" / "upgraded-from.txt").read_text() == "0.5.7"
    assert (tmp_path / "StationAtWork.leftover" / "app" / "upgraded-from.txt").read_text() == "0.5.6"
    assert old.is_junction()
    os.rmdir(old)


def test_a_held_file_means_it_waits_for_a_later_start(tmp_path):
    old, new = tmp_path / "StationAtWork", tmp_path / "WorkStation"
    _data(old)
    with open(old / "app" / "held.txt", "w"):
        root, note = launcher.move_data(old, new, tries=1)
        assert root == old and note.startswith("couldn't move")
    assert launcher.move_data(old, new, tries=1)[0] == new
    os.rmdir(old)
