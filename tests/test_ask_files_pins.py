"""Files attached to Ask questions, and pinned topics."""

import base64
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from saw import ask
from saw.attachments import extract
from saw.db import Base, SessionLocal, engine
from saw.models import Project


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()


DOCX = _zip({"word/document.xml": "<w:document><w:body><w:p><w:r><w:t>Scope &amp; budget</w:t></w:r></w:p>"
                                  "<w:p><w:r><w:t>Phase 2 starts in May</w:t></w:r></w:p></w:body></w:document>"})
PPTX = _zip({"ppt/slides/slide2.xml": "<p:sld><a:p><a:r><a:t>Second</a:t></a:r></a:p></p:sld>",
             "ppt/slides/slide1.xml": "<p:sld><a:p><a:r><a:t>First</a:t></a:r></a:p></p:sld>",
             "ppt/notesSlides/notesSlide1.xml": "<p:notes><a:p><a:r><a:t>Say hello</a:t></a:r></a:p></p:notes>"})
XLSX = _zip({"xl/workbook.xml": '<workbook><sheets><sheet name="Budget" sheetId="1"/></sheets></workbook>',
             "xl/sharedStrings.xml": "<sst><si><t>Item</t></si><si><t>Cost</t></si><si><t>Licences</t></si></sst>",
             "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="1"><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
                                         '<row r="2"><c t="s"><v>2</v></c><c><v>1200</v></c></row></sheetData></worksheet>'})


def test_extract_office_text_and_images():
    assert extract("a.docx", DOCX)["text"] == "Scope & budget\nPhase 2 starts in May"
    assert extract("b.pptx", PPTX)["text"] == "--- Slide 1 ---\nFirst\n(Notes: Say hello)\n--- Slide 2 ---\nSecond"
    assert extract("c.xlsx", XLSX)["text"] == "--- Sheet: Budget ---\nItem\tCost\nLicences\t1200"
    assert extract("d.md", "# Hi\n".encode())["text"] == "# Hi"
    img = extract("e.png", b"\x89PNG....")
    assert img["kind"] == "image" and img["image"].startswith("data:image/png;base64,")
    for name, data in (("f.exe", b"MZ"), ("g.docx", b"not a zip"), ("h.txt", b"   ")):
        with pytest.raises(ValueError):
            extract(name, data)


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        s.add_all([Project(id=10, name="Meridian Q7", kind="engagement", keywords=[]),
                   Project(id=11, name="Kestrel", kind="engagement", keywords=[])])
        s.commit()
    from api.main import app

    with TestClient(app) as c:
        yield c


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_ask_with_files(client, monkeypatch):
    seen = []
    monkeypatch.setattr(ask, "call_model", lambda items: seen.append(items) or {
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Phase 2 starts in May."}]}]})
    assert client.post("/api/ask/attachments", json={"name": "x.exe", "data": _b64(b"MZ")}).status_code == 400
    doc = client.post("/api/ask/attachments", json={"name": "C:\\temp\\Plan.docx", "data": _b64(DOCX)}).json()
    pic = client.post("/api/ask/attachments", json={"name": "chart.png", "data": "data:image/png;base64," + _b64(b"\x89PNG")}).json()
    assert (doc["name"], doc["kind"], pic["kind"]) == ("Plan.docx", "text", "image")
    sid = client.post("/api/ask/sessions", json={}).json()["id"]
    with client.stream("POST", f"/api/ask/sessions/{sid}/messages",
                       json={"content": "When does phase 2 start?", "attachment_ids": [doc["id"], pic["id"]]}) as r:
        body = "".join(r.iter_text())
    assert "Reading 2 attached files" in body
    user = seen[0][-1]["content"]
    assert user[0]["type"] == "input_text" and "### Plan.docx\nScope & budget" in user[0]["text"]
    assert user[1] == {"type": "input_image", "image_url": "data:image/png;base64," + _b64(b"\x89PNG")}
    msgs = client.get(f"/api/ask/sessions/{sid}").json()["messages"]
    assert [a["name"] for a in msgs[0]["attachments"]] == ["Plan.docx", "chart.png"]
    # A follow-up still has the document's text (images are named only).
    with client.stream("POST", f"/api/ask/sessions/{sid}/messages", json={"content": "And phase 3?"}) as r:
        "".join(r.iter_text())
    earlier = seen[1][1]["content"]
    assert "Phase 2 starts in May" in earlier and "(Also attached then: chart.png)" in earlier
    assert seen[1][-1]["content"] == "And phase 3?"


def test_pins(client):
    assert client.put("/api/config/projects/99/pin", json={"menu": True}).status_code == 404
    assert client.put("/api/config/projects/10/pin", json={"menu": True}).json()["pin_menu"] is True
    client.put("/api/config/projects/11/pin", json={"home": True})
    p = client.get("/api/pinned").json()
    assert p["menu"] == [{"id": 10, "name": "Meridian Q7", "kind": "engagement"}]
    assert [t["name"] for t in p["home"]] == ["Kestrel"] and p["home"][0]["pin_home"] is True
    client.put("/api/config/projects/10/pin", json={"menu": False})
    assert client.get("/api/pinned").json()["menu"] == []
    assert next(t for t in client.get("/api/config/projects").json() if t["id"] == 11)["pin_home"] is True
