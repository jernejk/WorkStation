"""Start in Copilot keeps the listed references in the suggested text."""

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///:memory:")

from saw import copilot_prompt as cp  # noqa: E402
from saw.db import Base  # noqa: E402
from saw.models import File, FileShare, Thread  # noqa: E402


@pytest.mark.parametrize("answer", ["Summarise the notes.", "Review " + "these notes " * 360])
def test_draft_restores_omitted_links_after_limiting_generated_text(answer, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(type(cp.settings), "llm_enabled", property(lambda _: True))
    with Session(engine) as s:
        s.add(Thread(key="notes", source="mail", title="Planning", web_url="https://work.example/chat"))
        s.add(File(id="agenda", source="link", name="Agenda", web_url="https://work.example/agenda?week=1"))
        s.add(FileShare(file_id="agenda", item_id="invite", thread_key="notes"))
        s.commit()
        result = cp.draft(s, {"thread": "notes", "text": "Summarise the agenda"},
                          complete=lambda *_: {"prompt": answer})
    engine.dispose()
    assert result["prompt"].startswith(answer[:4000])
    assert len(result["links"]) == 2
    assert all(result["prompt"].count(link["url"]) == 1 for link in result["links"])


def test_existing_markdown_link_is_kept_and_a_prefix_is_not_a_match():
    url = "https://work.example/agenda"
    links = [{"name": "Agenda", "url": url}] * 2
    original = f"Read [the agenda]({url})."
    assert cp._with_links(original, links) == original
    assert cp._with_links(f"See {url}/revised", links).splitlines()[2:] == ["References", f"- Agenda: {url}"]
    assert cp._with_links(original, []) == original
    for wrapped in (f'"{url}"', f"[{url}],", f"‘{url}’.", f"<{url}>"):
        assert cp._with_links(wrapped, links) == wrapped
    for suffix in (")/revision", "]/revision", "?other", "#other"):
        assert cp._with_links(url + suffix, links).endswith(f"- Agenda: {url}")
    assert cp._with_links(f'"{url}!"', links).endswith(f"- Agenda: {url}")
    markdown = f"[Agenda]({url})next"
    assert cp._with_links(markdown, links) == markdown
    file = "https://files.example/Shared Documents/Plan (v2).docx"
    prompt = f"{markdown} and [file]({file})next"
    assert cp._with_links(prompt, [*links, {"name": "Plan", "url": file}]) == prompt
