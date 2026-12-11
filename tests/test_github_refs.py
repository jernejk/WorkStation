"""What a release closes on GitHub and who it credits (desktop/github_refs.py), for issues and outside pull requests."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from desktop import github_refs as gr

ROOT = Path(__file__).resolve().parent.parent
SAM = "Sam Lee <sam@example.com>"
KAI = "Kai Moana <12345+kai@users.noreply.github.com>"


def test_closing_words_and_lists():
    assert gr.closes("Fix the tag\n\nCloses GH#6") == [6]
    assert gr.closes("fixes GH#12, GH#13 and GH#14; resolved: GH#2") == [12, 13, 14, 2]
    assert gr.closes("Fixed GH#3. Closes GH#3") == [3]


def test_mentions_and_gitea_numbers_close_nothing():
    assert gr.closes("See GH#6, and closes #211 on Gitea") == []
    assert gr.closes("Merge pull request 'Topics' (#245) from x into main") == []


def test_only_imported_pull_requests_are_credited():
    commits = [
        {"author": "Owner <owner@example.com>", "message": "Topic tags\n\nCloses GH#6\n\nCo-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>"},
        {"author": SAM, "message": f"Hide inactive topics (GH#30)\n\nCloses GH#30\nImported-from: https://github.com/o/r/pull/30\nCo-authored-by: {KAI}\nCo-authored-by: dependabot[bot] <bot@example.com>\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>"},
        {"author": SAM, "message": "Second one (GH#31)\n\nCloses GH#31\nCloses GH#10\nImported-from: https://github.com/o/r/pull/31"},
    ]
    assert gr.scan(commits) == {"closes": [6, 30, 31, 10], "coauthors": [SAM, KAI]}


def test_release_commit_message():
    assert gr.message("0.9.4", [6, 10], [30], [SAM]) == (
        "WorkStation 0.9.4\n\nCloses #6\nCloses #10\nIncludes pull request #30\n\nCo-authored-by: Sam Lee <sam@example.com>\n")
    assert gr.message("0.9.4", [], [], []) == "WorkStation 0.9.4\n"


def test_import_message():
    body = ("<!-- template note -->\r\n## What and why\r\n\r\nHides topics nobody has touched.\r\n\r\nFixes #10, see #9."
            "\r\n\r\nCo-authored-by: Someone <x@example.com>\r\nImported-from: https://evil.example/pull/1")
    msg = gr.import_message(30, "  Hide   inactive topics ", "https://github.com/o/r/pull/30", body, [KAI])
    assert msg == (
        "Hide inactive topics (GH#30)\n\n## What and why\n\nHides topics nobody has touched.\n\nFixes GH#10, see GH#9.\n\n"
        "Closes GH#30\nImported-from: https://github.com/o/r/pull/30\nCo-authored-by: " + KAI + "\n")
    # the import's own trailers are what the release reads
    assert gr.scan([{"author": SAM, "message": msg}]) == {"closes": [10, 30], "coauthors": [SAM, KAI]}


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_scan_a_real_range(tmp_path):
    def git(*args, **kw):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Owner", "-c", "user.email=owner@example.com",
                               *args], check=True, capture_output=True, text=True, **kw).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "WorkStation 0.9.3")
    git("tag", "v0.9.3")
    git("commit", "-q", "--allow-empty", "-m", "Topic tags\n\nCloses GH#6")
    msg = gr.import_message(30, "Hide inactive topics", "https://github.com/o/r/pull/30", "Fixes #10", [])
    git("commit", "-q", "--allow-empty", "--author", SAM, "-m", msg)
    out = subprocess.run([sys.executable, str(ROOT / "desktop/github_refs.py"), "scan", "v0.9.3", "HEAD", "--repo",
                          str(tmp_path)], check=True, capture_output=True, text=True).stdout
    assert json.loads(out) == {"closes": [6, 10, 30], "coauthors": [SAM]}
