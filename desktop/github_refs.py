"""What a release closes on GitHub, and who it credits.

WorkStation's issues and outside pull requests live on GitHub; its commits live on Gitea, where a GitHub number is
written GH#n (a bare #n there means a Gitea issue). Two scripts use this:

  scan            desktop/publish-github.ps1, over the commits since the last release:
                  - "Closes GH#12" (or Fixes/Resolves) in a commit message: the release closes GitHub #12. An issue is
                    closed by the release commit's own "Closes #12"; a pull request by publish-github.ps1 after the
                    push, since a commit can't close one.
                  - commits brought in from a GitHub pull request (desktop/import-github-pr.ps1) carry an
                    "Imported-from:" trailer; their author and co-authors are credited as co-authors of the release
                    commit, which counts on their GitHub profile.
  message         The release commit's message.
  import-message  A commit message for a pull request import-github-pr.ps1 brings in.

Standard library only.

  python desktop/github_refs.py scan v0.9.3 origin/main
  python desktop/github_refs.py message 0.9.4 --issues 6 24 --prs 30 --coauthors "Sam Lee <sam@example.com>"
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CLOSES = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b[:\s]+(GH#\d+(?:(?:\s*,\s*|\s+)(?:and\s+)?GH#\d+)*)")
GH = re.compile(r"GH#(\d+)")
IMPORTED = re.compile(r"(?im)^Imported-from:\s*\S+")
COAUTHOR = re.compile(r"(?im)^Co-authored-by:\s*(.+?<[^>]+>)\s*$")
BOT = re.compile(r"\[bot\]|^Copilot <|<noreply@github\.com>|<noreply@anthropic\.com>", re.I)  # bots and AI assistants
BARE = re.compile(r"(?<![\w/#])#(\d+)\b")
COMMENT = re.compile(r"<!--.*?-->", re.S)
SEP, END = "\x1f", "\x1e"


def closes(message: str) -> list[int]:
    """GitHub numbers a commit message says it closes, in order, once each."""
    out: list[int] = []
    for m in CLOSES.finditer(message):
        for n in GH.findall(m.group(1)):
            if int(n) not in out:
                out.append(int(n))
    return out


def scan(commits: list[dict]) -> dict:
    """``commits``: {"author": "Name <email>", "message": str}, oldest first. Returns what the release closes and who
    it credits: the people behind imported pull requests (never bots, or Copilot)."""
    numbers: list[int] = []
    people: list[str] = []
    for c in commits:
        msg = c.get("message") or ""
        numbers += [n for n in closes(msg) if n not in numbers]
        if not IMPORTED.search(msg):
            continue
        for who in [c.get("author") or "", *COAUTHOR.findall(msg)]:
            who = " ".join(who.split())
            if who and not BOT.search(who) and who.lower() not in {p.lower() for p in people}:
                people.append(who)
    return {"closes": numbers, "coauthors": people}


def log(repo: Path, start: str, end: str) -> list[dict]:
    """The commits in start..end, oldest first."""
    out = subprocess.run(["git", "-C", str(repo), "log", "--reverse", f"--format=%an <%ae>{SEP}%B{END}", f"{start}..{end}"],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    commits = []
    for rec in out.split(END):
        if SEP in rec:
            author, message = rec.split(SEP, 1)
            commits.append({"author": author.strip(), "message": message.strip()})
    return commits


def message(version: str, issues: list[int], prs: list[int], coauthors: list[str]) -> str:
    """The release commit's message: GitHub closes each issue from it, and shows the co-authors."""
    lines = [f"WorkStation {version}"]
    body = [f"Closes #{n}" for n in issues] + [f"Includes pull request #{n}" for n in prs]
    if body:
        lines += ["", *body]
    if coauthors:
        lines += ["", *[f"Co-authored-by: {who}" for who in coauthors]]
    return "\n".join(lines) + "\n"


def import_message(number: int, title: str, url: str, body: str, coauthors: list[str]) -> str:
    """A commit for GitHub pull request ``number``: its title and description, with GitHub's #n written GH#n (so Gitea
    doesn't link them to its own issues, and a "Fixes #12" in it closes GitHub #12 on release), then the trailers."""
    text = COMMENT.sub("", (body or "").replace("\r\n", "\n"))
    text = BARE.sub(r"GH#\1", text)
    text = COAUTHOR.sub("", text)  # credit comes from the trailers below, not the description
    text = re.sub(r"(?im)^Imported-from:.*$", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()[:4000]
    head = " ".join((title or f"Pull request {number}").split())
    lines = [f"{head} (GH#{number})"]
    if text:
        lines += ["", text]
    lines += ["", f"Closes GH#{number}", f"Imported-from: {url}"]
    lines += [f"Co-authored-by: {who}" for who in coauthors]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="what the commits in <start>..<end> close and credit, as JSON")
    sc.add_argument("start")
    sc.add_argument("end")
    sc.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    ms = sub.add_parser("message", help="the release commit's message")
    ms.add_argument("version")
    ms.add_argument("--issues", type=int, nargs="*", default=[])
    ms.add_argument("--prs", type=int, nargs="*", default=[])
    ms.add_argument("--coauthors", nargs="*", default=[])
    ms.add_argument("--out", type=Path, help="write it here (UTF-8) instead of printing it")
    im = sub.add_parser("import-message", help="a commit message for an imported pull request")
    im.add_argument("source", type=Path, help="JSON: number, title, url, body, coauthors")
    im.add_argument("out", type=Path)
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if a.cmd == "scan":
        json.dump(scan(log(a.repo, a.start, a.end)), sys.stdout)
        print()
    elif a.cmd == "message":
        text = message(a.version, a.issues, a.prs, a.coauthors)
        if a.out:
            a.out.write_bytes(text.encode("utf-8"))
        else:
            sys.stdout.write(text)
    else:
        d = json.loads(a.source.read_bytes().decode("utf-8-sig"))
        text = import_message(int(d["number"]), d.get("title") or "", d.get("url") or "", d.get("body") or "",
                              list(d.get("coauthors") or []))
        a.out.write_bytes(text.encode("utf-8"))


if __name__ == "__main__":
    main()
