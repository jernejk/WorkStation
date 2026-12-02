"""Update now, the publishing side: what's in a build, and packing it for a GitHub release.

  manifest  Every file in the built app folder (desktop/dist/WorkStation) with its size and SHA-256, saved in the
            app as manifest.json (build.ps1), so an installed WorkStation knows exactly what it has.
  pack      What a release carries for Update now (the release workflow uploads it): manifest.json; files.zip, every
            distinct file once, each named by its SHA-256; and, given the previous release's manifest,
            files-from-<previous>.zip with only the files that release didn't have, which is all a WorkStation one
            version behind needs. Prints the "packs" part of latest.json. A release holds at most 1,000 files and the
            app has more, so files go in zips rather than one asset each.
  latest    latest.json for a release: the version, title and notes from CHANGELOG.md, the installer's size and
            SHA-256, the packs, whether it needs the installer (full), and the AI model everyone should use
            (--ai-model, else config/ai_model.txt).
  publish   The SharePoint folder releases came from before GitHub (0.8.0 and earlier): copies each file the folder
            doesn't have into files/, named by its SHA-256 (in parts over 4 MB, which is all the SharePoint connector
            reads at once), with files/manifest-<version>.json. Only for the bridge release that moves those copies
            to GitHub; delete it once nobody is on 0.8.0.
  notes     The GitHub release's notes: the version's CHANGELOG.md section with the screenshots and video from
            docs/releases/<version>.md under the items they show, links pointing at the release's tag.

Standard library only, so it runs with any Python 3.

  python desktop/release.py manifest desktop/dist/WorkStation 0.9.0
  python desktop/release.py pack desktop/dist/WorkStation out --previous previous/manifest.json
  python desktop/release.py publish desktop/dist/WorkStation "D:/Synced/WorkStation"
"""

import argparse
import hashlib
import html
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

MANIFEST = "manifest.json"
# Install.cmd and install.ps1 are for the zip a collaborator might be given, not installed; the manifest describes the rest.
SKIP = {"install.ps1", "Install.cmd", MANIFEST}
FULL = "files.zip"
STORE = "files"  # the SharePoint folder's store (publish)
PART = 4_000_000


def delta_name(previous: str) -> str:
    return f"files-from-{previous}.zip"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest(app: Path, version: str) -> dict:
    files = []
    for p in sorted(app.rglob("*")):
        rel = p.relative_to(app).as_posix()
        if not p.is_file() or rel in SKIP or "__pycache__" in p.parts:
            continue
        files.append({"path": rel, "size": p.stat().st_size, "sha256": sha256(p)})
    return {"version": version, "files": files}


def _checked(app: Path, e: dict) -> bytes:
    data = (app / e["path"]).read_bytes()
    if len(data) != e["size"] or hashlib.sha256(data).hexdigest() != e["sha256"]:
        raise SystemExit(f"{e['path']} has changed since the manifest was made; build again.")
    return data


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _zip(path: Path, app: Path, entries: list[dict]) -> dict:
    """A zip of these files, each stored once under its SHA-256. Fixed timestamps, so the same files make the same zip."""
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        for e in sorted({e["sha256"]: e for e in entries}.values(), key=lambda e: e["sha256"]):
            info = zipfile.ZipInfo(e["sha256"], date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, _checked(app, e))
    os.replace(tmp, path)
    return {"name": path.name, "size": path.stat().st_size, "sha256": sha256(path)}


def pack(app: Path, out: Path, previous: dict | None = None) -> dict:
    """Write a release's Update now files into ``out``. Returns latest.json's "manifest", "manifest_sha256" and "packs"."""
    m = json.loads((app / MANIFEST).read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    _write(out / MANIFEST, json.dumps(m, separators=(",", ":")).encode("utf-8"))
    packs = {"full": _zip(out / FULL, app, m["files"])}
    if previous and previous.get("version") and previous["version"] != m["version"]:
        had = {f["sha256"] for f in previous.get("files") or []}
        packs["delta"] = {"from": previous["version"],
                          **_zip(out / delta_name(previous["version"]), app, [f for f in m["files"] if f["sha256"] not in had])}
    return {"manifest": MANIFEST, "manifest_sha256": sha256(out / MANIFEST), "packs": packs}


MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def changelog_section(text: str, version: str) -> tuple[str, str]:
    """This version's heading and notes from CHANGELOG.md."""
    m = re.search(rf"(?ms)^## ({re.escape(version)}\b[^\r\n]*)\r?\n(.*?)(?=^## |\Z)", text)
    if not m:
        raise SystemExit(f"CHANGELOG.md has no section for {version}.")
    return m.group(1).strip(), m.group(2).replace("\r\n", "\n").strip()


def ai_model(repo: Path, given: str | None = None) -> str | None:
    """The AI model every WorkStation should use: ``given``, else the first line of config/ai_model.txt, else none."""
    name = (given or "").strip()
    if not name:
        f = repo / "config" / "ai_model.txt"
        if f.is_file():
            name = next((ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()
                         if ln.strip() and not ln.strip().startswith("#")), "")
    if name and not MODEL_NAME.match(name):
        raise SystemExit(f"The AI model should be a model name, like gpt-6.1-sol, not {name!r}.")
    return name or None


def latest(repo: Path, version: str, installer: Path, packs: dict, full: bool = False, model: str | None = None,
           published: str | None = None) -> dict:
    """latest.json for a release: what WorkStation reads once a day (saw/updates.py)."""
    title, notes = changelog_section((repo / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    out = {"version": version, "title": title,
           "published": published or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
           "installer": installer.name, "size": installer.stat().st_size, "sha256": sha256(installer), "notes": notes,
           **packs, "full": bool(full)}
    if (name := ai_model(repo, model)):
        out["ai_model"] = name
    return out


LINK = re.compile(r"(!?\[[^\]]*\])\(([^)\s]+)\)")
PLAYS = {".mp4", ".webm", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}  # shown from raw, not GitHub's file page
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
ITEM = re.compile(r"(?m)^- \*\*(.+?)\*\*")
PICTURE_WIDTH = 560  # px; side by side, each gets PAIR_WIDTH so the pair is no wider than the page
PAIR_WIDTH = 400


def _pictures(text: str) -> str:
    """A paragraph of nothing but images becomes small linked <img>s (click for full size), side by side if several."""
    out = []
    for para in re.split(r"\n\s*\n", text.strip()):
        found = IMAGE.findall(para)
        if found and not IMAGE.sub("", para).strip():
            width = PICTURE_WIDTH if len(found) == 1 else PAIR_WIDTH
            para = " ".join(f'<a href="{html.escape(u)}"><img src="{html.escape(u)}" alt="{html.escape(alt)}" '
                            f'width="{width}"></a>' for alt, u in found)
        out.append(para)
    return "\n\n".join(out)


def release_page(repo: Path, version: str, slug: str) -> str:
    """The GitHub release's notes: CHANGELOG.md's section with the pictures from docs/releases/<version>.md, if there
    is one (screenshots and video, which the app's notes leave out). In that file, anything before the first heading
    goes at the top of the page, and each "### <title>" names a changelog item by its bold title: what follows goes
    straight under that item, images shown small. Its links are relative, so they work in the repo; here they point
    at the release's tag, so they show on the releases page."""
    _, notes = changelog_section((repo / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    extra = repo / "docs" / "releases" / f"{version}.md"
    if not extra.is_file():
        return notes + "\n"
    root = repo.resolve()

    def absolute(m: re.Match) -> str:
        target = m.group(2)
        if re.match(r"^(?:[a-z][a-z0-9+.-]*:|#|/)", target, re.I):
            return m.group(0)
        path = (extra.parent / target).resolve()
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            raise SystemExit(f"{extra.name} links outside the repo: {target}")
        if not path.exists():
            raise SystemExit(f"{extra.name} links to {target}, which isn't there.")
        if path.suffix.lower() in PLAYS:
            return f"{m.group(1)}(https://raw.githubusercontent.com/{slug}/v{version}/{rel})"
        return f"{m.group(1)}(https://github.com/{slug}/blob/v{version}/{rel})"

    text = re.sub(r"(?s)<!--.*?-->", "", extra.read_text(encoding="utf-8").replace("\r\n", "\n"))
    parts = re.split(r"(?m)^### +(.+?)[ \t]*$", LINK.sub(absolute, text))
    top = _pictures(parts[0])
    under = {title.strip().lower(): _pictures(body) for title, body in zip(parts[1::2], parts[2::2])}
    named = {title.strip().lower(): title.strip() for title in parts[1::2]}

    items = list(ITEM.finditer(notes))
    known = {m.group(1).strip().lower() for m in items}
    if (unknown := [named[t] for t in under if t not in known]):
        raise SystemExit(f"{extra.name} has pictures for {', '.join(unknown)}, not an item in {version}'s notes.")
    ends = [m.start() for m in items[1:]] + [len(notes)]
    page, at = [], 0
    for m, end in zip(items, ends):
        heading = re.search(r"(?m)^### ", notes[m.end():end])  # an item ends at the next item or theme
        end = m.end() + heading.start() if heading else end
        page.append(notes[at:end].rstrip())
        if (pics := under.get(m.group(1).strip().lower())):
            page.append("\n\n" + "\n".join(("  " + ln) if ln else "" for ln in pics.split("\n")))
        page.append("\n\n")
        at = end
    page.append(notes[at:])
    body = "".join(page).strip()
    return (top + "\n\n" + body if top else body) + "\n"


# ---------------------------------------------------------------- the SharePoint folder (bridge release only)

def stored_names(entry: dict) -> list[str]:
    """The names a file is stored under in files/: its SHA-256, or <sha256>.1… for a file over PART bytes."""
    n = -(-entry["size"] // PART)
    return [entry["sha256"]] if n <= 1 else [f"{entry['sha256']}.{i}" for i in range(1, n + 1)]


def publish(app: Path, folder: Path) -> dict:
    """Adds this build to the SharePoint folder: the files it hasn't got, then the manifest. Returns what was added."""
    m = json.loads((app / MANIFEST).read_text(encoding="utf-8"))
    store = folder / STORE
    store.mkdir(parents=True, exist_ok=True)
    added, added_bytes = 0, 0
    for e in m["files"]:
        names = stored_names(e)
        sizes = [min(PART, e["size"] - i * PART) for i in range(len(names))] if len(names) > 1 else [e["size"]]
        if all((store / n).is_file() and (store / n).stat().st_size == size for n, size in zip(names, sizes)):
            continue
        data = _checked(app, e)
        for i, n in enumerate(names):
            _write(store / n, data[i * PART:(i + 1) * PART] if len(names) > 1 else data)
        added += 1
        added_bytes += e["size"]
    name = f"manifest-{m['version']}.json"
    _write(store / name, json.dumps(m, separators=(",", ":")).encode("utf-8"))
    return {"manifest": f"{STORE}/{name}", "sha256": sha256(store / name), "files": len(m["files"]), "added": added,
            "added_bytes": added_bytes}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("manifest", help="write <app>/manifest.json")
    mk.add_argument("app", type=Path)
    mk.add_argument("version")
    pk = sub.add_parser("pack", help="write a release's Update now files; prints latest.json's packs, as JSON")
    pk.add_argument("app", type=Path)
    pk.add_argument("out", type=Path)
    pk.add_argument("--previous", type=Path, help="the previous release's manifest.json, for the small zip")
    pub = sub.add_parser("publish", help="the bridge release: add the build to the SharePoint folder; prints JSON")
    pub.add_argument("app", type=Path)
    pub.add_argument("folder", type=Path)
    lt = sub.add_parser("latest", help="write latest.json for a release")
    lt.add_argument("version")
    lt.add_argument("installer", type=Path)
    lt.add_argument("packs", type=Path, help="what `pack` printed, saved as a file")
    lt.add_argument("out", type=Path)
    lt.add_argument("--full", action="store_true", help="this version needs the installer, not Update now")
    lt.add_argument("--ai-model", help="the AI model every WorkStation should use (default: config/ai_model.txt)")
    nt = sub.add_parser("notes", help="write the GitHub release's notes (CHANGELOG.md with docs/releases/<version>.md's pictures)")
    nt.add_argument("version")
    nt.add_argument("out", type=Path)
    nt.add_argument("--slug", default=os.environ.get("GITHUB_REPOSITORY") or "loryanstrant/WorkStation", help="owner/name")
    a = ap.parse_args(argv)
    if a.cmd == "notes":
        repo = Path(__file__).resolve().parent.parent
        _write(a.out, release_page(repo, a.version, a.slug).encode("utf-8"))
        print(f"release notes for {a.version}")
        return
    if a.cmd == "manifest":
        m = manifest(a.app, a.version)
        (a.app / MANIFEST).write_text(json.dumps(m, separators=(",", ":")), encoding="utf-8")
        print(f"{len(m['files'])} files")
    elif a.cmd == "pack":
        prev = json.loads(a.previous.read_text(encoding="utf-8")) if a.previous and a.previous.is_file() else None
        json.dump(pack(a.app, a.out, prev), sys.stdout)
        print()
    elif a.cmd == "latest":
        repo = Path(__file__).resolve().parent.parent
        out = latest(repo, a.version, a.installer, json.loads(a.packs.read_text(encoding="utf-8")), a.full, a.ai_model)
        _write(a.out, json.dumps(out, indent=2, ensure_ascii=False).encode("utf-8"))
        print(f"latest.json for {a.version}" + (f", naming {out['ai_model']}" if out.get("ai_model") else ""))
    else:
        json.dump(publish(a.app, a.folder), sys.stdout)
        print()


if __name__ == "__main__":
    main()
