"""Makes a PDF of CHANGELOG.md for each release, printed by Edge (no extra packages).

  python desktop/changelog_pdf.py <out.pdf>

Handles what the changelog uses: # through ### headings, - bullets, paragraphs and **bold**.
"""
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EDGE = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]

CSS = """
@page { size: A4; margin: 22mm 20mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10.5pt; color: #1e293b; line-height: 1.45; }
h1 { color: #2F55D4; font-size: 22pt; margin: 0 0 4pt; }
h1 + p { color: #64748b; margin: 0 0 18pt; }
h2 { font-size: 13pt; margin: 18pt 0 6pt; padding-bottom: 3pt; border-bottom: 1px solid #cbd5e1; break-after: avoid; }
h3 { font-size: 11pt; margin: 12pt 0 5pt; break-after: avoid; }
ul { margin: 0; padding-left: 18pt; }
li { margin: 0 0 3pt; }
li p { margin: 5pt 0; }
"""


def inline(text: str) -> str:
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", html.escape(text))


def to_html(markdown: str) -> str:
    out, in_list = [], False
    draft = False
    for line in markdown.splitlines():
        line = line.rstrip()
        if line.startswith("## "):
            draft = not re.match(r"^## \d+(?:\.\d+)*(?:\s|$)", line)
            if in_list:
                out.append("</li></ul>")
                in_list = False
        if draft:
            continue
        bullet = re.match(r"^-\s+(.*)$", line)
        if in_list and (not line or line.startswith("  ")):
            if line:
                out.append(f"<p>{inline(line.strip())}</p>")
            continue
        if in_list and not bullet:
            out.append("</li></ul>")
            in_list = False
        if not line:
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)$", line):
            n = len(m.group(1))
            out.append(f"<h{n}>{inline(m.group(2))}</h{n}>")
        elif bullet:
            if not in_list:
                out.append("<ul>")
                in_list = True
            else:
                out.append("</li>")
            out.append(f"<li>{inline(bullet.group(1))}")
        else:
            out.append(f"<p>{inline(line)}</p>")
    if in_list:
        out.append("</li></ul>")
    body = "\n".join(out)
    return f'<!doctype html><html><head><meta charset="utf-8"><title>WorkStation changelog</title><style>{CSS}</style></head><body>{body}</body></html>'


def main(out_pdf: str) -> None:
    edge = next((p for p in EDGE if p.exists()), None)
    if not edge:
        sys.exit("Microsoft Edge isn't installed, so the changelog PDF can't be printed.")
    out = Path(out_pdf).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "changelog.html"
        page.write_text(to_html((REPO / "CHANGELOG.md").read_text(encoding="utf-8")), encoding="utf-8")
        pdf = Path(tmp) / "changelog.pdf"
        subprocess.run(
            [str(edge), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={Path(tmp) / 'edge'}",
             f"--print-to-pdf={pdf}", page.as_uri()],
            check=True, capture_output=True, timeout=120,
        )
        if not pdf.exists():
            sys.exit("Edge didn't produce the changelog PDF.")
        shutil.copyfile(pdf, out)
    print(f"Built {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
