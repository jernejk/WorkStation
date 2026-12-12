"""Start in Copilot keeps the listed references in the suggested text."""

import json
import os
from pathlib import Path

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


EXAMPLES = json.loads(Path(__file__).with_name("copilot-urls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("text,present", EXAMPLES["cases"])
def test_only_missing_links_are_appended_once(text, present):
    for url in EXAMPLES["urls"]:
        prompt = text.replace("URL", url)
        links = [{"name": "Agenda", "url": url}] * 2
        expected = prompt if present else f"{prompt}\n\nReferences\n- Agenda: {url}"
        assert cp._with_links(prompt, links) == expected


def test_longer_link_wins_over_a_prefix_and_an_empty_list_changes_nothing():
    url = EXAMPLES["urls"][0]
    links = [{"name": "Plan", "url": url}, {"name": "Other", "url": url + "!"}]
    assert cp._with_links(url + "!", links).endswith(f"References\n- Plan: {url}")
    assert cp._with_links(url, []) == url
