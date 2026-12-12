"""Start in Copilot, with fictional sources and offline model replies."""

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from saw.config import settings
from saw.copilot_prompt import _with_links, draft
from saw.db import Base
from saw.models import File, FileShare, Project, Thread

TASK = {"thread": "mail:rates", "text": "Review the pricing", "from": "Ari McKay", "due": "2026-12-16"}
CONVERSATION = "https://mail.kestrel.example/item/12"
PRICING = "https://files.kestrel.example/price"
RATES = "https://files.kestrel.example/Rate card.pdf?view=1&section=2"
EXAMPLES = json.loads(Path(__file__).with_name("copilot-urls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("text,present", EXAMPLES["cases"])
def test_source_matching_agrees_with_the_editor(text, present):
    for url in EXAMPLES["urls"]:
        prompt = text.replace("URL", url)
        result = _with_links(prompt, [{"name": "Plan", "url": url}])
        assert result == (prompt if present else f"{prompt}\n\nSources:\n- Plan: {url}")


def test_longer_known_link_wins_over_sentence_punctuation():
    links = [{"name": "Plan", "url": PRICING}, {"name": "Other", "url": PRICING + "!"}]
    assert _with_links(PRICING + "!", links) == f"{PRICING}!\n\nSources:\n- Plan: {PRICING}"


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: True))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            Project(id=1, name="Intranet"),
            Thread(key=TASK["thread"], source="mail", title="Proposal", web_url=CONVERSATION, project_id=1),
            File(id="shared", name="Pricing", source="sharepoint", web_url=PRICING),
            FileShare(file_id="shared", item_id="first", thread_key=TASK["thread"]),
            File(id="same", name="Pricing again", source="link", web_url=PRICING, project_id=1),
            File(id="rates", name="Rate card", source="sharepoint", web_url=RATES, project_id=1),
            File(id="empty", name="No link", source="link", web_url="  ", project_id=1),
        ])
        session.flush()
        yield session
    engine.dispose()


def test_model_drops_every_link(s):
    requests = []

    def complete(system, context):
        requests.append(context)
        return {"tool": "cowork", "prompt": "Compare the costs by phase.", "why": "Cowork can compare both files."}

    result = draft(s, TASK, complete)
    assert result["tool"] == "cowork" and result["prompt"].startswith("Compare the costs by phase.")
    assert [link["url"] for link in result["links"]] == [CONVERSATION, PRICING, RATES]
    for link in result["links"]:
        assert result["prompt"].count(link["url"]) == 1
        assert link["name"] in requests[0] and link["url"] not in requests[0]
    assert "Ari McKay" in requests[0] and TASK["due"] in requests[0]


def test_files_on_the_same_message_keep_their_names_and_share_a_link(s):
    for i, name in enumerate(["Costs.xlsx", "Options.docx"]):
        file_id = f"attachment:{i}"
        s.add(File(id=file_id, name=name, source="mail", web_url=CONVERSATION))
        s.add(FileShare(file_id=file_id, item_id="first", thread_key=TASK["thread"]))
    s.flush()
    contexts = []

    def complete(system, context):
        contexts.append(context)
        return {"prompt": "Compare the two attachments."}

    result = draft(s, TASK, complete)
    for name in ("Costs.xlsx", "Options.docx", "Pricing again"):
        assert contexts[0].count(name) == 1
    assert result["prompt"].count(CONVERSATION) == 1
    assert sum(link["url"] == CONVERSATION for link in result["links"]) == 1


@pytest.mark.parametrize("destination", ["[Costs]({}!)", "<{}?>"])
def test_punctuation_inside_a_link_is_part_of_the_destination(s, destination):
    body = f"Read <{CONVERSATION}> and [rates]({RATES}). Compare with " + destination.format(PRICING)
    result = draft(s, TASK, lambda *_: {"prompt": body})
    assert result["prompt"] == f"{body}\n\nSources:\n- Pricing: {PRICING}"


@pytest.mark.parametrize("suffix", ["2", ".xlsx", "/other", "?view=1", "#page", "-old"])
def test_inline_link_is_preserved_but_a_longer_url_does_not_count(s, suffix):
    body = f"Read [the email]({CONVERSATION}) and {RATES}.\nCompare with {PRICING}{suffix}"
    result = draft(s, TASK, lambda *_: {"prompt": body})
    assert result["prompt"] == f"{body}\n\nSources:\n- Pricing: {PRICING}"


def test_length_limit_applies_before_adding_links(s):
    body = "x" * 4000 + "\n" + PRICING
    result = draft(s, TASK, lambda *_: {"prompt": body})
    assert all(link["url"] in result["prompt"] for link in result["links"])


@pytest.mark.parametrize("reply", [None, {"tool": "cowork", "prompt": " "}, TimeoutError()])
def test_unusable_reply_keeps_the_fallback_and_requester(s, reply):
    def complete(*_):
        if isinstance(reply, Exception):
            raise reply
        return reply

    result = draft(s, TASK, complete)
    assert result["tool"] == "chat" and result["why"] is None
    assert "Ari McKay" in result["prompt"] and TASK["due"] in result["prompt"]
    assert all(link["url"] in result["prompt"] for link in result["links"])


def test_model_off_keeps_promises_and_inline_links(s, monkeypatch):
    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda self: False))
    task = {**TASK, "kind": "mine", "text": f"Prepare a plan using {PRICING}"}
    result = draft(s, task, lambda *_: pytest.fail("The model is off"))
    assert result["tool"] == "cowork"
    assert "I promised" in result["prompt"] and TASK["from"] not in result["prompt"]
    assert result["prompt"].count(PRICING) == 1
    assert RATES in result["prompt"] and CONVERSATION in result["prompt"]
    without_links = draft(s, {"text": "Draft a reply"})
    assert without_links["links"] == [] and "Sources:" not in without_links["prompt"]
