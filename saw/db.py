import time
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings
from .text import TEAMS_CHAT_CONTEXT, TEAMS_MESSAGE_PREFIX

engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

# create_all() adds new tables but never new columns; add those here (idempotent, Postgres only).
MIGRATIONS = [
    "ALTER TABLE thread ADD COLUMN IF NOT EXISTS status_locked_at TIMESTAMPTZ",
        "ALTER TABLE thread ADD COLUMN IF NOT EXISTS analysis_version INTEGER",
    # Clients and topics (project = topic).
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS kind VARCHAR(16) NOT NULL DEFAULT 'engagement'",
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES client(id) ON DELETE SET NULL",
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS description TEXT",
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS suggested BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS suggestion JSON",
    "ALTER TABLE item ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES client(id) ON DELETE SET NULL",
    "ALTER TABLE item ADD COLUMN IF NOT EXISTS theme_ids JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE thread ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES client(id) ON DELETE SET NULL",
    "ALTER TABLE thread ADD COLUMN IF NOT EXISTS client_locked BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE thread ADD COLUMN IF NOT EXISTS theme_ids JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE event ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES client(id) ON DELETE SET NULL",
    "CREATE INDEX IF NOT EXISTS ix_item_client_id ON item (client_id)",
    "CREATE INDEX IF NOT EXISTS ix_thread_client_id ON thread (client_id)",
    "CREATE INDEX IF NOT EXISTS ix_event_client_id ON event (client_id)",
    "CREATE INDEX IF NOT EXISTS ix_project_client_id ON project (client_id)",
    "ALTER TABLE chat_member ALTER COLUMN user_id TYPE VARCHAR(512)",
    # Tasks and files.
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES client(id) ON DELETE SET NULL",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS origin VARCHAR(16) NOT NULL DEFAULT 'search'",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS folder_path TEXT",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS size INTEGER",
    "CREATE INDEX IF NOT EXISTS ix_file_client_id ON file (client_id)",
    "CREATE INDEX IF NOT EXISTS ix_file_origin ON file (origin)",
    # Meeting prep, files, browsing.
    "CREATE INDEX IF NOT EXISTS ix_browse_page_kind_last ON browse_page (kind, last_seen)",
    "ALTER TABLE thread ADD COLUMN IF NOT EXISTS meta JSON NOT NULL DEFAULT '{}'",
    "ALTER TABLE ask_session ADD COLUMN IF NOT EXISTS project_id INTEGER",
    "ALTER TABLE ask_message ADD COLUMN IF NOT EXISTS attachments JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS pin_menu BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE project ADD COLUMN IF NOT EXISTS pin_home BOOLEAN NOT NULL DEFAULT false",
    "CREATE INDEX IF NOT EXISTS ix_ask_session_project_id ON ask_session (project_id)",
    # File topics checked against the file (saw/filetags.py).
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS location TEXT",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS located_at TIMESTAMPTZ",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS found_for INTEGER",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS tag_reason VARCHAR(16)",
    "ALTER TABLE file ADD COLUMN IF NOT EXISTS topic_locked BOOLEAN NOT NULL DEFAULT false",
    # A client's own notes, links and Ask, as a topic has (#113).
    "ALTER TABLE topic_item ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES client(id) ON DELETE CASCADE",
    "ALTER TABLE topic_item ALTER COLUMN project_id DROP NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_topic_item_client_id ON topic_item (client_id)",
    "ALTER TABLE ask_session ADD COLUMN IF NOT EXISTS client_id INTEGER",
    "CREATE INDEX IF NOT EXISTS ix_ask_session_client_id ON ask_session (client_id)",
    # Renaming Ask conversations (#144).
    "ALTER TABLE ask_session ADD COLUMN IF NOT EXISTS title_by VARCHAR(8) NOT NULL DEFAULT 'auto'",
    # Schedule (#11): the follow-up cue, and time estimates on follow-up items.
    "ALTER TABLE thread ADD COLUMN IF NOT EXISTS follow_up JSON",
    "ALTER TABLE followup ADD COLUMN IF NOT EXISTS minutes INTEGER",
    "ALTER TABLE followup ADD COLUMN IF NOT EXISTS focus BOOLEAN",
    "ALTER TABLE event ADD COLUMN IF NOT EXISTS series_master_id VARCHAR(512)",
    "ALTER TABLE event ADD COLUMN IF NOT EXISTS transaction_id VARCHAR(128)",
    "CREATE INDEX IF NOT EXISTS ix_event_transaction_id ON event (transaction_id)",
    # Teams chat message links need the chat context to open the chat (#162).
    *(
        f"UPDATE {table} SET web_url = web_url || CASE WHEN strpos(web_url, '?') > 0 THEN '&' ELSE '?' END"
        f" || '{TEAMS_CHAT_CONTEXT}'"
        f" WHERE left(web_url, {len(TEAMS_MESSAGE_PREFIX)}) = '{TEAMS_MESSAGE_PREFIX}' AND strpos(web_url, 'context=') = 0"
        for table in ("item", "thread")
    ),
]


class Base(DeclarativeBase):
    pass


def init_db(retries: int = 30) -> None:
    from . import models  # noqa: F401  (register tables)
    from . import actions  # noqa: F401
    from . import ask  # noqa: F401
    from . import crimes  # noqa: F401
    from . import followup  # noqa: F401
    from . import knowledge  # noqa: F401
    from . import schedule  # noqa: F401

    for attempt in range(retries):
        try:
            Base.metadata.create_all(engine)
            break
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(2)
    if engine.dialect.name == "postgresql":
        from .search import INDEXES

        with engine.begin() as conn:
            for sql in MIGRATIONS + INDEXES:
                conn.execute(text(sql))


@contextmanager
def session_scope():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
