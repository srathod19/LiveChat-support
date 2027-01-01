import uuid
from datetime import datetime, timezone
from sqlalchemy import ForeignKey, UniqueConstraint, func, DateTime, String
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}

def pk():
    return mapped_column(primary_key=True, default=uuid.uuid4)

class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]                      # admin | agent
    status: Mapped[str] = mapped_column(default="offline")
    active: Mapped[bool] = mapped_column(default=True)
    all_inboxes: Mapped[bool] = mapped_column(default=False)
    last_assigned_at: Mapped[datetime | None]

class Inbox(Base):
    __tablename__ = "inboxes"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str]
    widget_key: Mapped[str] = mapped_column(unique=True)
    allowed_origins: Mapped[list[str]] = mapped_column(ARRAY(String))
    enabled: Mapped[bool] = mapped_column(default=True)
    auto_assign: Mapped[bool] = mapped_column(default=True)
    website_url: Mapped[str] = mapped_column(default="")
    greeting: Mapped[str] = mapped_column(default="Hi! How can we help?")
    theme_color: Mapped[str] = mapped_column(default="#2563eb")
    form_enabled: Mapped[bool] = mapped_column(default=False)
    form_fields: Mapped[list] = mapped_column(JSONB, default=list)

class Access(Base):
    __tablename__ = "inbox_access"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    inbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inboxes.id", ondelete="CASCADE"), primary_key=True)

class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[uuid.UUID] = pk()
    inbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inboxes.id"), index=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(default="open")
    last_seq: Mapped[int] = mapped_column(default=0)
    answers: Mapped[list] = mapped_column(JSONB, default=list)
    visitor: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_replier_id: Mapped[uuid.UUID | None]
    staff_read_seq: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("conversation_id", "seq"),
                      UniqueConstraint("conversation_id", "client_msg_id"))
    id: Mapped[uuid.UUID] = pk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"))
    seq: Mapped[int]
    client_msg_id: Mapped[str]
    sender: Mapped[str]                    # visitor | staff
    body: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc),
                                                 server_default=func.now())

class Event(Base):
    """Staff-only timeline entry. Never published to a visitor channel."""
    __tablename__ = "conversation_events"
    id: Mapped[uuid.UUID] = pk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), index=True)
    body: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))

class Transcript(Base):
    """One row per conversation; locking it stops a double send."""
    __tablename__ = "transcripts"
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), primary_key=True)
    sent_at: Mapped[datetime | None]
