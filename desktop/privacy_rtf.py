"""PRIVACY.md as RTF, for the installer's Privacy page (desktop/installer.iss shows it in a rich text box).

  python desktop/privacy_rtf.py PRIVACY.md out.rtf

Handles what PRIVACY.md uses: # and ## headings, paragraphs (wrapped lines are joined), - bullets (with indented
continuation lines), **bold**, `code` and [links](...). A link shows its text, then the address for a web link; a link
to a file in the repo points at it on GitHub. Standard library only.
"""
import re
import sys
from pathlib import Path

REPO_URL = "https://github.com/loryanstrant/WorkStation/blob/main/"
FONT = r"{\fonttbl{\f0\fswiss Segoe UI;}{\f1\fmodern Consolas;}}"
COLOURS = r"{\colortbl;\red31\green41\blue55;\red47\green85\blue212;\red100\green116\blue139;}"


def _escape(text: str) -> str:
    out = []
    for ch in text:
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ord(ch) > 127:
            out.append(f"\\u{ord(ch) if ord(ch) < 32768 else ord(ch) - 65536}?")
        else:
            out.append(ch)
    return "".join(out)


def _link(m: re.Match) -> str:
    text, url = m.group(1), m.group(2)
    if not url.startswith(("http://", "https://", "#")):
        url = REPO_URL + url
    return text if url.startswith("#") or url == text else f"{text} ({url})"


def inline(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, text)
    parts = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    out = []
    for p in parts:
        if p.startswith("**") and p.endswith("**") and len(p) > 4:
            out.append(r"{\b " + _escape(p[2:-2]) + "}")
        elif p.startswith("`") and p.endswith("`") and len(p) > 2:
            out.append(r"{\f1\fs18 " + _escape(p[1:-1]) + "}")
        else:
            out.append(_escape(p))
    return "".join(out)


def blocks(markdown: str) -> list[tuple[str, str]]:
    """(kind, text) for each heading, paragraph and bullet, with wrapped lines joined."""
    out: list[tuple[str, str]] = []
    for line in markdown.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            out.append(("gap", ""))
        elif stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            out.append((f"h{level}", stripped.lstrip("#").strip()))
        elif stripped.startswith("- "):
            out.append(("li", stripped[2:].strip()))
        elif out and out[-1][0] in ("p", "li") and (line.startswith(" ") or out[-1][0] == "p"):
            out[-1] = (out[-1][0], out[-1][1] + " " + stripped)
        else:
            out.append(("p", stripped))
    return [b for i, b in enumerate(out) if b[0] != "gap" or (i and out[i - 1][0] != "gap")]


def to_rtf(markdown: str) -> str:
    body = []
    for kind, text in blocks(markdown):
        if kind == "h1":
            body.append(r"\pard\sb0\sa120\cf2\b\fs32 " + inline(text) + r"\b0\cf1\fs19\par")
        elif kind.startswith("h"):
            body.append(r"\pard\sb200\sa80\cf2\b\fs23 " + inline(text) + r"\b0\cf1\fs19\par")
        elif kind == "li":
            body.append(r"\pard\fi-220\li340\tx340\sa50 \bullet\tab " + inline(text) + r"\par")
        elif kind == "p":
            body.append(r"\pard\sa110 " + inline(text) + r"\par")
    return r"{\rtf1\ansi\ansicpg1252\deff0" + FONT + COLOURS + r"\viewkind4\uc1\f0\cf1\fs19 " + "\n".join(body) + "}"


def main(argv: list[str]) -> None:
    src, out = Path(argv[0]), Path(argv[1])
    out.write_text(to_rtf(src.read_text(encoding="utf-8")), encoding="ascii")


if __name__ == "__main__":
    main(sys.argv[1:])
