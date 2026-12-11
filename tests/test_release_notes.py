"""Card authoring, legacy notes and the PDF share ordinary Markdown."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from desktop.changelog_pdf import to_html

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def parse():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed for the frontend release-note parser")
    module = (ROOT / "frontend/src/lib/releaseNotes.ts").as_uri()

    def run(text, versions=None, sections=False):
        script = (
            f"import {{ releaseNotes, releaseNotesSince, releaseSections }} from {json.dumps(module)};"
            "let input = ''; for await (const chunk of process.stdin) input += chunk;"
            "const {text, versions, sections} = JSON.parse(input);"
            "console.log(JSON.stringify(sections ? releaseSections(text) : versions ? releaseNotesSince(text, new Set(versions)) : releaseNotes(text)));"
        )
        result = subprocess.run(
            [node, "--input-type=module", "-e", script],
            input=json.dumps({"text": text, "versions": versions, "sections": sections}),
            text=True, encoding="utf-8", capture_output=True, check=True,
        )
        return json.loads(result.stdout)

    return run


def test_themes_cards_and_indented_detail(parse):
    out = parse(
        "### Your lists\r\n\r\n"
        "- **Clear one item**: Keep the conversation.\r\n\r\n"
        "  Use **Done**.\r\n  You can undo it.\r\n\r\n"
        "  - First detail\r\n  - Second detail\r\n\r\n"
        "- **Other item.** Short description.\r\n\r\n"
        "### Your workday\r\n\r\n- **Charts**: See the trend."
    )
    assert [b["kind"] for b in out] == ["heading", "cards", "heading", "cards"]
    assert out[0] == {"kind": "heading", "title": "Your lists", "level": 3}
    assert out[1]["items"] == [
        {"title": "Clear one item", "summary": "Keep the conversation.",
         "detail": "Use **Done**.\nYou can undo it.\n\n- First detail\n- Second detail"},
        {"title": "Other item", "summary": "Short description.", "detail": ""},
    ]


def test_legacy_notes_keep_the_entire_description(parse):
    text = "An older description. " * 80 + "[More](https://example.com)."
    out = parse(f"- **An old change** (under Manage): {text}\n- **A highlight.** Another description.")
    assert out[0]["items"][0] == {
        "title": "An old change", "summary": f"(under Manage): {text}", "detail": "",
    }
    assert len(out[0]["items"]) == 2


def test_unknown_markdown_is_preserved_in_order(parse):
    out = parse("Introduction.\n\n- Plain bullet\n- Another\n\n### Fixes\n\n- **Fix**: Fixed.\n\nA separate paragraph.")
    assert out[0] == {"kind": "markdown", "text": "Introduction.\n\n- Plain bullet\n- Another"}
    assert out[-1] == {"kind": "markdown", "text": "A separate paragraph."}
    assert parse("") == []


def test_version_boundaries_and_code_do_not_become_cards(parse):
    out = parse("## 0.7.0\n\n### Lists\n\n- **A change**: Summary.\n\n  ```text\n  ### Not a theme\n  - **Not a card**: example\n  ```\n\n## 0.6.5\n\n- **Older**: Description.")
    assert [b["kind"] for b in out] == ["heading", "heading", "cards", "heading", "cards"]
    assert out[2]["items"][0]["detail"] == "```text\n### Not a theme\n- **Not a card**: example\n```"
    assert out[3]["title"] == "0.6.5"


def test_welcome_excludes_unreleased_notes_when_current_has_a_section(parse):
    text = "## Next version\n- Future.\n## 0.7.0\n### Lists\n- Shipped.\n## 0.6.5\n- Earlier.\n## 0.6.4\n- Already seen."
    out = parse(text, ["0.7.0", "0.6.5"])
    assert "Shipped." in out and "Earlier." in out
    assert "Future." not in out and "Already seen." not in out
    assert "### Lists" in out


def test_drafts_never_substitute_for_missing_release_notes(parse):
    text = "## Next version\n- New.\n## 0.6.5\n- Previous."
    assert parse(text, ["0.7.1"]) == ""
    assert parse(text, sections=True) == [{"version": "0.6.5", "title": "0.6.5", "body": "- Previous."}]


def test_current_release_has_its_own_notes_and_highlights(parse):
    from saw import APP_VERSION, whats_new

    assert APP_VERSION == "0.9.4"
    sections = parse((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), sections=True)
    assert sections[0]["version"] == APP_VERSION
    assert "11 December 2026" in sections[0]["title"]
    assert any(h["version"] == APP_VERSION and h["items"] for h in whats_new.highlights())


def test_pdf_omits_drafts_and_resumes_at_the_next_numbered_release():
    html = to_html("## 0.7.1\n- Current.\n## Next version\n### Work in progress\n- Secret draft.\n## 0.7.0\n- Previous.")
    assert "Next version" not in html and "Secret draft" not in html and "Work in progress" not in html
    assert "Current." in html and "Previous." in html
    assert html.count("<li>") == html.count("</li>") == 2


def test_070_is_three_themes_with_short_descriptions_and_all_twelve_changes(parse):
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    body = re.search(r"(?ms)^## 0\.7\.0[^\n]*\n(.*?)(?=^## )", changelog).group(1)
    blocks = parse(body)
    assert [b["title"] for b in blocks if b["kind"] == "heading"] == [
        "Your lists", "Your workday", "Everyday improvements",
    ]
    cards = [c for b in blocks if b["kind"] == "cards" for c in b["items"]]
    assert len(cards) == 12
    assert all(len(c["summary"].split()) <= 20 and c["detail"] for c in cards)
    assert all(len(c["title"].split()) <= 7 for c in cards)


def test_pdf_themes_and_expanded_detail_are_inside_the_list_item():
    html = to_html("## 0.7.0\n\n### Your lists\n\n- **Clear items**: Short summary.\n\n  All the details.\n\n- **Next**: Another.\n\n## 0.6.5")
    assert "<h3>Your lists</h3>" in html
    assert "<li><strong>Clear items</strong>: Short summary.\n<p>All the details.</p>\n</li>" in html
    assert "</li></ul>\n<h2>0.6.5</h2>" in html
    assert html.count("<li>") == html.count("</li>") == 2


def test_pdf_escapes_content_and_keeps_plain_notes():
    html = to_html("- <script>alert('no')</script>\n\nPlain notes.")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<p>Plain notes.</p>" in html
