from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy import Computed, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]


class Login(Base):
    __tablename__ = "logins"
    digest: Mapped[str] = mapped_column(primary_key=True)
    owner: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_owner_updated", "owner", "updated"),
                      Index("uq_upload_key", "owner", "upload_key", unique=True))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str]
    updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    count: Mapped[int] = mapped_column(default=0)
    index_state: Mapped[str] = mapped_column(server_default="local")
    chunk_count: Mapped[int] = mapped_column(server_default="0")
    page_count: Mapped[int] = mapped_column(server_default="0")
    image_count: Mapped[int] = mapped_column(server_default="0")
    active_version: Mapped[UUID | None]
    checksum: Mapped[str | None]
    upload_key: Mapped[UUID | None]
    deleted: Mapped[bool] = mapped_column(server_default="false")
    summary: Mapped[str] = mapped_column(Text, default="")


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    chat: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    parser: Mapped[str]
    embedding: Mapped[str | None]
    page_count: Mapped[int] = mapped_column(server_default="0")
    image_count: Mapped[int] = mapped_column(server_default="0")
    chunks: Mapped[int] = mapped_column(server_default="0")
    indexed: Mapped[bool] = mapped_column(server_default="false")
    published: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    """At most one operation per immutable PDF. Finished work is recorded on its version."""
    __tablename__ = "ingestion_jobs"
    __table_args__ = (Index("ix_jobs_due", "status", "due"),)
    chat: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[UUID] = mapped_column(default=uuid4, unique=True)
    version: Mapped[UUID]
    operation: Mapped[str]
    page: Mapped[int | None]
    stage: Mapped[str] = mapped_column(default="queued")
    status: Mapped[str] = mapped_column(default="queued")
    attempts: Mapped[int] = mapped_column(default=0)
    completed: Mapped[int] = mapped_column(default=0)
    total: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lease: Mapped[UUID | None]
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Bounded quarantine, removed after a verified copy to private storage.
    upload: Mapped[bytes | None] = mapped_column(deferred=True)


class Turn(Base):
    __tablename__ = "turns"
    chat: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    question: Mapped[str]
    answer: Mapped[str]
    page: Mapped[int | None]
    trace: Mapped[dict | None] = mapped_column(JSONB)
    review: Mapped[dict | None] = mapped_column(JSONB)


class Page(Base):
    __tablename__ = "pages"
    chat: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[str]


class Passage(Base):
    __tablename__ = "passages"
    __table_args__ = (
        Index("ix_passage_chat_page", "chat", "page"),
        Index("ix_passage_search", "search", postgresql_using="gin"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    chat: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    page: Mapped[int]
    version: Mapped[UUID | None] = mapped_column(index=True)
    provenance: Mapped[dict | None] = mapped_column(JSONB)
    kind: Mapped[str]
    body: Mapped[str]
    search: Mapped[str] = mapped_column(TSVECTOR, Computed("to_tsvector('english'::regconfig, body)", persisted=True))


class Memory(Base):
    __tablename__ = "memories"
    __table_args__ = (Index("ix_memories_owner_created", "owner", "created"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    text: Mapped[str]
    indexed: Mapped[bool] = mapped_column(default=False)
    forgotten: Mapped[bool] = mapped_column(default=False)
