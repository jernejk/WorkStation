from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, JSON, LargeBinary, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


KINDS = ("engagement", "opportunity", "theme", "event", "internal")


class Client(Base):
    """Who the work is for. Matched by participants' email domains, or keywords such as the client's name."""

    __tablename__ = "client"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    domains: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Project(Base):
    """A topic (the table predates the name): what the work is about.

    kind: engagement (delivery work), opportunity (not won yet), theme (a subject that cuts across
    clients, e.g. a product; tagged rather than assigned), event, internal.
    """

    __tablename__ = "project"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    domains: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    kind: Mapped[str] = mapped_column(String(16), default="engagement")
    pin_menu: Mapped[bool] = mapped_column(Boolean, default=False)  # shown in the sidebar
    pin_home: Mapped[bool] = mapped_column(Boolean, default=False)  # shown on Today
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    # Proposed by WorkStation, waiting for a yes/no. Inactive until accepted.
    suggested: Mapped[bool] = mapped_column(Boolean, default=False)
    suggestion: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Item(Base):
    """One message: an email, a Teams chat message or a meeting recap."""

    __tablename__ = "item"
    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), index=True)
    thread_key: Mapped[str] = mapped_column(String(512), index=True)
    title: Mapped[str | None] = mapped_column(Text)
    sender_name: Mapped[str | None] = mapped_column(String(320))
    sender_email: Mapped[str | None] = mapped_column(String(320), index=True)
    from_me: Mapped[bool] = mapped_column(Boolean, default=False)
    participants: Mapped[list] = mapped_column(JSON, default=list)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    body: Mapped[str | None] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    automated: Mapped[bool] = mapped_column(Boolean, default=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    theme_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Thread(Base):
    """A conversation: an email conversation, a Teams chat, a Viva Engage thread, or a meeting's recap."""

    __tablename__ = "thread"
    key: Mapped[str] = mapped_column(String(512), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), index=True)
    title: Mapped[str | None] = mapped_column(Text)
    first_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    last_from_me: Mapped[bool] = mapped_column(Boolean, default=False)
    last_sender: Mapped[str | None] = mapped_column(String(320))
    participants: Mapped[list] = mapped_column(JSON, default=list)
    web_url: Mapped[str | None] = mapped_column(Text)
    automated: Mapped[bool] = mapped_column(Boolean, default=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    project_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    client_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Themes (topics of kind "theme") this conversation touches; tags, alongside its one main topic.
    theme_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(24), default="unknown", index=True)
    status_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # When you set the status yourself. New messages from others after this re-open it.
    status_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)
    asks: Mapped[list] = mapped_column(JSON, default=list)
    my_commitments: Mapped[list] = mapped_column(JSON, default=list)
    their_commitments: Mapped[list] = mapped_column(JSON, default=list)
    decisions: Mapped[list] = mapped_column(JSON, default=list)
    # When the conversation puts something off without a date ("after the holidays"): the analysis's words and quote,
    # checked against the message they came from (saw/analyse.py _follow_up); saw/schedule.py works out the day.
    follow_up: Mapped[dict | None] = mapped_column(JSON)
    importance: Mapped[int] = mapped_column(Integer, default=0)
    analysis_source: Mapped[str | None] = mapped_column(String(16))
    analysis_version: Mapped[int | None] = mapped_column(Integer)
    # Per source: Viva Engage {"place": community or storyline, "why": ["me", "topic", "people"]}.
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    analysed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analysed_count: Mapped[int] = mapped_column(Integer, default=0)


class Event(Base):
    __tablename__ = "event"
    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    ical_uid: Mapped[str | None] = mapped_column(String(512), index=True)
    series_master_id: Mapped[str | None] = mapped_column(String(512))
    subject: Mapped[str | None] = mapped_column(Text)
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    join_url: Mapped[str | None] = mapped_column(Text)
    organizer_name: Mapped[str | None] = mapped_column(String(320))
    organizer_email: Mapped[str | None] = mapped_column(String(320))
    attendees: Mapped[list] = mapped_column(JSON, default=list)
    location: Mapped[str | None] = mapped_column(Text)
    show_as: Mapped[str | None] = mapped_column(String(32))
    response: Mapped[str | None] = mapped_column(String(32))
    web_link: Mapped[str | None] = mapped_column(Text)
    body_preview: Mapped[str | None] = mapped_column(Text)
    personal: Mapped[bool] = mapped_column(Boolean, default=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    recap_status: Mapped[str | None] = mapped_column(String(16))
    recap_attempts: Mapped[int] = mapped_column(Integer, default=0)
    recap_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The id an app sent when it created the event (Graph's transactionId): Schedule links a block Outlook made, though
    # it didn't confirm it, by the request id it sent (saw/schedule.py, reconcile).
    transaction_id: Mapped[str | None] = mapped_column(String(128), index=True)


class ChatMember(Base):
    __tablename__ = "chat_member"
    chat_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(512), primary_key=True)  # some Teams ids are long
    name: Mapped[str | None] = mapped_column(String(320))
    email: Mapped[str | None] = mapped_column(String(320))


class SyncState(Base):
    __tablename__ = "sync_state"
    key: Mapped[str] = mapped_column(String(512), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Run(Base):
    __tablename__ = "run"
    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(16), default="schedule")
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)


class File(Base):
    """A OneDrive or SharePoint document (or an email attachment) related to a topic or client.

    origin: search (found by searching a topic's terms; expires after files_window_days),
    folder (in one of my client folders, e.g. aaCLIENTS/<Client - Topic>), shared (sent to me or by
    me in a conversation; see FileShare). Folder and shared files don't expire.
    """

    __tablename__ = "file"
    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))  # onedrive | sharepoint | mail (attachment) | link (unresolved)
    name: Mapped[str] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    is_folder: Mapped[bool] = mapped_column(Boolean, default=False)
    modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    modified_by: Mapped[str | None] = mapped_column(String(320))
    modified_by_email: Mapped[str | None] = mapped_column(String(320))
    created_by: Mapped[str | None] = mapped_column(String(320))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    origin: Mapped[str] = mapped_column(String(16), default="search", index=True)
    folder_path: Mapped[str | None] = mapped_column(Text)
    size: Mapped[int | None] = mapped_column(Integer)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Where it lives ("ClientWork/Advisory/.../Meridian/Q7 Transformation"), looked up once.
    location: Mapped[str | None] = mapped_column(Text)
    located_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    found_for: Mapped[int | None] = mapped_column(Integer)  # the topic whose search found it
    # How the client and topic were decided (see saw/filetags.py); manual ones are locked.
    tag_reason: Mapped[str | None] = mapped_column(String(16))
    topic_locked: Mapped[bool] = mapped_column(Boolean, default=False)


class FileShare(Base):
    """A file that turned up in a conversation: an attachment, a link, or a Teams file."""

    __tablename__ = "file_share"
    file_id: Mapped[str] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    thread_key: Mapped[str] = mapped_column(String(512), index=True)
    shared_by: Mapped[str | None] = mapped_column(String(320))
    from_me: Mapped[bool] = mapped_column(Boolean, default=False)
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    how: Mapped[str] = mapped_column(String(16), default="link")  # attachment | link | teams


class PersonPhoto(Base):
    """A directory profile photo, cached (data is None when the person has none, so they aren't asked again)."""

    __tablename__ = "person_photo"
    email: Mapped[str] = mapped_column(String(320), primary_key=True)
    mime: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[bytes | None] = mapped_column(LargeBinary)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrgIcon(Base):
    """An organisation's icon from its own website (saw/org_icons.py), cached; data is None when it has none."""

    __tablename__ = "org_icon"
    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    mime: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[bytes | None] = mapped_column(LargeBinary)
    source: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TopicItem(Base):
    """A note or link I've added to a topic or a client myself (kind note | link)."""

    __tablename__ = "topic_item"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8), default="note")
    title: Mapped[str | None] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TopicExclusion(Base):
    """One rejected item/topic relationship, independent of the source record's lifetime."""

    __tablename__ = "topic_exclusion"
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    key: Mapped[str] = mapped_column(String(512), primary_key=True)


class Task(Base):
    """A Planner task assigned to me, or a Microsoft To Do task (including flagged emails)."""

    __tablename__ = "task"
    id: Mapped[str] = mapped_column(String(512), primary_key=True)  # planner:<id> | todo:<id>
    source: Mapped[str] = mapped_column(String(16), index=True)  # planner | todo
    title: Mapped[str] = mapped_column(Text)
    container: Mapped[str | None] = mapped_column(String(300))  # plan or list name
    container_id: Mapped[str | None] = mapped_column(String(512))
    flagged_email: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open | in_progress | completed
    percent_complete: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[str] = mapped_column(String(16), default="normal")  # urgent | important | normal | low
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    web_url: Mapped[str | None] = mapped_column(Text)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BrowsePage(Base):
    """A page I visited in a work browser profile, one row per page (documents, sites, apps, searches).

    kind: doc (an Office document in SharePoint/OneDrive or Loop), site (a SharePoint page or library),
    app (a work app such as Outlook or the Azure portal), search (a web search; name is the query), web.
    """

    __tablename__ = "browse_page"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha1 of the normalised key
    key: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    domain: Mapped[str] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    profile: Mapped[str | None] = mapped_column(String(64))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    visits: Mapped[int] = mapped_column(Integer, default=0)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    matched: Mapped[bool] = mapped_column(Boolean, default=False)


class BrowseDay(Base):
    """Time and visits per site per day, for patterns (where my attention goes)."""

    __tablename__ = "browse_day"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    domain: Mapped[str] = mapped_column(String(255), primary_key=True)
    visits: Mapped[int] = mapped_column(Integer, default=0)
    seconds: Mapped[int] = mapped_column(Integer, default=0)


class Note(Base):
    """A OneNote page (work notebooks), kept as text for search, meeting prep and learning about me."""

    __tablename__ = "note"
    id: Mapped[str] = mapped_column(String(512), primary_key=True)
    notebook: Mapped[str] = mapped_column(String(300))
    section: Mapped[str | None] = mapped_column(String(300))
    title: Mapped[str] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    content_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # modified_at when text was fetched
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CopilotSession(Base):
    """One of my Microsoft 365 Copilot Chat conversations or Cowork tasks, as the Edge extension saw them.

    Only what the Copilot pages list: the title, when it started and last changed, and for Cowork its state and
    progress summary; never the prompts or answers. Matched to a client and topic like files are.
    """

    __tablename__ = "copilot_session"
    id: Mapped[str] = mapped_column(String(512), primary_key=True)  # "chat:<conversationId>" | "cowork:<taskId>"
    kind: Mapped[str] = mapped_column(String(16), index=True)  # chat | cowork
    title: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    agent: Mapped[str | None] = mapped_column(String(128))  # Researcher, Analyst, an agent, or a Cowork project
    state: Mapped[str | None] = mapped_column(String(32))
    url: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id", ondelete="SET NULL"), index=True)
    theme_ids: Mapped[list] = mapped_column(JSON, default=list)
    topic_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)