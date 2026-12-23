"""Check a source tree before a public push: no word from a private deny-list in any file.

  python desktop/public_check.py <folder> --deny <deny-list.txt>

The deny-list is kept outside the repo (it names the real organisations and people the public tree mustn't), one
regular expression per line, matched case-insensitively; a line starting "case:" is matched as written, and "#" starts
a comment. Text files are searched line by line, and Word, Excel and PowerPoint files inside their XML. Other binary
files (images, PDFs) can't be read this way: they're listed so someone can look at them. Exits 1 on any match, 2 if
the deny-list is missing or empty.

Standard library only, so it runs with any Python 3.
"""

import argparse
import re
import sys
import zipfile
from pathlib import Path

OFFICE = {".docx", ".xlsx", ".pptx", ".dotx", ".xltx", ".potx"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}


def load(path: Path) -> list[re.Pattern]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        case = text.startswith("case:")
        if case:
            text = text[5:].strip()
        try:
            out.append(re.compile(text, 0 if case else re.IGNORECASE))
        except re.error as e:
            raise SystemExit(f"{path}, line {n}: {e}")
    return out


def _text(data: bytes) -> str | None:
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _lines(where: str, text: str, patterns: list[re.Pattern]) -> list[tuple[str, int, str]]:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for p in patterns:
            if (m := p.search(line)):
                hits.append((where, n, m.group(0)))
    return hits


def check(root: Path, patterns: list[re.Pattern], *, tracked: bool = False) -> tuple[list[tuple[str, int, str]], list[str]]:
    """Every deny-list match under ``root`` as (file, line, text), and the binary files that couldn't be searched."""
    hits, unchecked = [], []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or (not tracked and SKIP_DIRS.intersection(p.relative_to(root).parts)):
            continue
        hits += _lines(rel, rel, patterns)  # the name itself
        data = p.read_bytes()
        if p.suffix.lower() in OFFICE:
            try:
                with zipfile.ZipFile(p) as z:
                    for name in z.namelist():
                        if name.endswith((".xml", ".rels")):
                            xml = z.read(name).decode("utf-8", "replace")
                            hits += _lines(f"{rel}!{name}", re.sub(r"<[^>]+>", " ", xml), patterns)
            except zipfile.BadZipFile:
                unchecked.append(rel)
            continue
        text = _text(data)
        if text is None:
            unchecked.append(rel)
        else:
            hits += _lines(rel, text, patterns)
    return hits, unchecked


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--deny", type=Path, required=True, help="the deny-list, kept outside the repo")
    a = ap.parse_args(argv)
    if not a.deny.is_file():
        print(f"No deny-list at {a.deny}: nothing can go public without one.", file=sys.stderr)
        return 2
    patterns = load(a.deny)
    if not patterns:
        print(f"The deny-list at {a.deny} is empty.", file=sys.stderr)
        return 2
    hits, unchecked = check(a.folder, patterns)
    for where, n, text in hits:
        print(f"{where}:{n}: {text}")
    if unchecked:
        print(f"{len(unchecked)} binary files not searched (images, PDFs and the like).")
    if hits:
        print(f"{len(hits)} matches from the deny-list: this can't go public.", file=sys.stderr)
        return 1
    print(f"No matches for {len(patterns)} deny-list patterns.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
