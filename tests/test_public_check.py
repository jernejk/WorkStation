"""The deny-list check a release snapshot passes before it goes public (desktop/public_check.py)."""
import zipfile

from desktop.public_check import check, load, main


def deny(tmp_path, *lines):
    p = tmp_path / "deny.txt"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def test_matches_any_case_unless_marked(tmp_path):
    pats = load(deny(tmp_path, "# real names", "", r"\bglobex\b", "case:INITECH"))
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "a.md").write_text("Fine\nWorked at GLOBEX once\nInitech and INITECH\n", encoding="utf-8")
    hits, unchecked = check(tree, pats)
    assert hits == [("a.md", 2, "GLOBEX"), ("a.md", 3, "INITECH")]
    assert unchecked == []


def test_searches_file_names_and_office_xml_and_lists_other_binaries(tmp_path):
    pats = load(deny(tmp_path, "globex"))
    tree = tmp_path / "tree"
    (tree / "docs").mkdir(parents=True)
    (tree / "docs" / "globex-notes.txt").write_text("nothing here", encoding="utf-8")
    with zipfile.ZipFile(tree / "docs" / "guide.docx", "w") as z:
        z.writestr("word/document.xml", "<w:t>Glo</w:t><w:t>bex</w:t><w:t>Sent by Globex</w:t>")
    (tree / "shot.png").write_bytes(b"\x89PNG\0\0globex")
    (tree / ".git").mkdir()
    (tree / ".git" / "config").write_text("globex", encoding="utf-8")
    hits, unchecked = check(tree, pats)
    assert ("docs/globex-notes.txt", 1, "globex") in hits
    assert ("docs/guide.docx!word/document.xml", 1, "Globex") in hits
    assert len(hits) == 2
    assert unchecked == ["shot.png"]


def test_exit_codes(tmp_path, capsys):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "a.txt").write_text("Strant Heavy", encoding="utf-8")
    assert main([str(tree), "--deny", str(tmp_path / "missing.txt")]) == 2
    assert main([str(tree), "--deny", str(deny(tmp_path, "# only a comment"))]) == 2
    assert main([str(tree), "--deny", str(deny(tmp_path, "globex"))]) == 0
    assert main([str(tree), "--deny", str(deny(tmp_path, "strant"))]) == 1
    assert "a.txt:1: Strant" in capsys.readouterr().out
