"""Open in Teams on a chat goes to the message in the chat (#162)."""

import os
from datetime import datetime, timezone

import pytest

os.environ.setdefault("SAW_DATABASE_URL", "sqlite:///./saw-teams-links-test.db")

from fastapi.testclient import TestClient  # noqa: E402

from saw.db import MIGRATIONS, Base, SessionLocal, engine  # noqa: E402
from saw.models import Item, Thread  # noqa: E402
from saw.text import fix_teams_link, teams_message_url  # noqa: E402

CHAT = "19:e02fa2f983ed4a008564140008ae7c3d@thread.v2"
OLD = f"https://teams.microsoft.com/l/message/{CHAT}/1794461680609"
NEW = OLD + "?context=%7B%22contextType%22%3A%22chat%22%7D"


def test_message_url_has_chat_context():
    assert teams_message_url(CHAT, "1794461680609") == NEW
    meeting = "19:meeting_NzQ5ZjE2@thread.v2"
    assert teams_message_url(meeting, "1") == f"https://teams.microsoft.com/l/message/{meeting}/1?context=%7B%22contextType%22%3A%22chat%22%7D"


def test_old_links_are_fixed_and_others_left_alone():
    assert fix_teams_link(OLD) == NEW
    assert fix_teams_link(NEW) == NEW
    assert fix_teams_link(OLD + "?tenantId=x") == OLD + "?tenantId=x&context=%7B%22contextType%22%3A%22chat%22%7D"
    for url in (None, "", "https://outlook.office365.com/owa/?ItemID=1", "https://teams.microsoft.com/l/chat/0/0?users=a@b.com"):
        assert fix_teams_link(url) == url


def test_migration_fixes_both_tables_once():
    fixes = [m for m in MIGRATIONS if "contextType" in m]
    assert [m.split()[1] for m in fixes] == ["item", "thread"]
    assert all("strpos(web_url, 'context=') = 0" in m for m in fixes)


@pytest.mark.skipif(not str(engine.url).startswith("sqlite"), reason="unit tests need a SQLite database")
def test_conversation_view_fixes_links_stored_before():
    from api.main import app

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with SessionLocal() as s:
        s.add(Thread(key="chat:x", source="chat", title="Chat", last_ts=now, item_count=1, participants=[], web_url=OLD))
        s.add(Item(id="chat:x:1", source="chat", thread_key="chat:x", ts=now, body="Hi", participants=[], web_url=OLD))
        s.commit()
    try:
        got = TestClient(app).get("/api/threads/chat:x/items").json()
        assert got["thread"]["web_url"] == NEW
        assert got["items"][0]["web_url"] == NEW
    finally:
        Base.metadata.drop_all(engine)
