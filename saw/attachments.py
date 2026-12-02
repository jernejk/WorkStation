"""Files attached to an Ask question: their text (or the image itself) goes to the model with the question.

Word, PowerPoint and Excel files are read as text from their XML (no Office needed), PDFs with pypdf, and
text files as they are. Images are passed to the model as images. Kept with the Ask conversation, locally.
"""

import base64
import io
import re
import zipfile
from html import unescape

MAX_BYTES = 15 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_CHARS = 60_000  # per file
TOTAL_CHARS = 120_000  # across a question's files
TEXT_EXT = {"txt", "md", "csv", "tsv", "json", "xml", "html", "htm", "yaml", "yml", "log", "py", "js", "ts", "sql", "ps1", "vtt"}
IMAGE_MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _xml_text(xml: str, para: str) -> str:
    xml = re.sub(rf"</{para}>", "\n", xml)
    xml = re.sub(r"<(?:w|a):tab/>", "\t", xml)
    return unescape(re.sub(r"<[^>]+>", "", xml))


def _docx(z: zipfile.ZipFile) -> str:
    return _xml_text(z.read("word/document.xml").decode("utf-8", "replace"), "w:p")


def _pptx(z: zipfile.ZipFile) -> str:
    slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                    key=lambda n: int(re.search(r"(\d+)", n).group(1)))
    out = []
    for i, n in enumerate(slides, 1):
        text = _xml_text(z.read(n).decode("utf-8", "replace"), "a:p").strip()
        notes = f"ppt/notesSlides/notesSlide{i}.xml"
        if notes in z.namelist():
            extra = _xml_text(z.read(notes).decode("utf-8", "replace"), "a:p").strip()
            text += f"\n(Notes: {extra})" if extra else ""
        out.append(f"--- Slide {i} ---\n{text}")
    return "\n".join(out)


def _xlsx(z: zipfile.ZipFile) -> str:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        xml = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
        shared = [unescape(re.sub(r"<[^>]+>", "", si)) for si in re.findall(r"<si>(.*?)</si>", xml, re.S)]
    names = re.findall(r'<sheet [^>]*name="([^"]+)"', z.read("xl/workbook.xml").decode("utf-8", "replace"))
    sheets = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                    key=lambda n: int(re.search(r"(\d+)", n).group(1)))
    out = []
    for i, n in enumerate(sheets):
        out.append(f"--- Sheet: {names[i] if i < len(names) else i + 1} ---")
        xml = z.read(n).decode("utf-8", "replace")
        for row in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
            cells = []
            for attrs, body in re.findall(r"<c([^>]*)>(.*?)</c>", row, re.S):
                v = re.search(r"<v>(.*?)</v>", body, re.S) or re.search(r"<t[^>]*>(.*?)</t>", body, re.S)
                val = unescape(v.group(1)) if v else ""
                if 't="s"' in attrs and val.isdigit() and int(val) < len(shared):
                    val = shared[int(val)]
                cells.append(val)
            if any(cells):
                out.append("\t".join(cells))
    return "\n".join(out)


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n".join(f"--- Page {i} ---\n{p.extract_text() or ''}" for i, p in enumerate(reader.pages, 1))


def extract(name: str, data: bytes) -> dict:
    """{kind: text|image, text, image (data URL), note}. Raises ValueError for what can't be used."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"{name} is over {MAX_BYTES // (1024 * 1024)} MB")
    ext = _ext(name)
    if ext in IMAGE_MIME:
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError(f"{name}: images can be up to {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
        return {"kind": "image", "text": None, "image": f"data:{IMAGE_MIME[ext]};base64,{base64.b64encode(data).decode()}"}
    try:
        if ext in ("docx", "docm", "dotx"):
            text = _docx(zipfile.ZipFile(io.BytesIO(data)))
        elif ext in ("pptx", "pptm", "potx"):
            text = _pptx(zipfile.ZipFile(io.BytesIO(data)))
        elif ext in ("xlsx", "xlsm", "xltx"):
            text = _xlsx(zipfile.ZipFile(io.BytesIO(data)))
        elif ext == "pdf":
            text = _pdf(data)
        elif ext in TEXT_EXT:
            text = data.decode("utf-8-sig", "replace")
        else:
            raise ValueError(f"{name}: I can read Word, PowerPoint, Excel, PDF, text files and images")
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError(f"{name} couldn't be read (is it password-protected or an old .doc/.ppt/.xls?)") from e
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text)).strip()
    if not text:
        raise ValueError(f"{name} has no text I can read (a scanned PDF?)")
    note = None
    if len(text) > MAX_CHARS:
        text, note = text[:MAX_CHARS], f"only the first {MAX_CHARS:,} characters are used"
    return {"kind": "text", "text": text, "image": None, "note": note}


def question_content(question: str, files: list) -> str | list[dict]:
    """The user turn for the model: the question plus each file's text, and images as images."""
    if not files:
        return question
    parts, budget = [question, "", "Attached files (provided by me with this question):"], TOTAL_CHARS
    images = []
    for f in files:
        if f.kind == "image":
            parts.append(f"### {f.name} (image, below)")
            images.append(f.image)
            continue
        text = (f.text or "")[: max(budget, 0)]
        budget -= len(text)
        parts.append(f"### {f.name}\n{text}" + ("\n[…cut short]" if len(text) < len(f.text or "") else ""))
    body = "\n".join(parts)
    if not images:
        return body
    return [{"type": "input_text", "text": body}] + [{"type": "input_image", "image_url": url} for url in images]
