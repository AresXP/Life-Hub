"""Life Hub tables: synced items, sync runs, per-service status, digests, chat, action drafts."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class HubItem(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    service: str = Field(index=True)
    kind: str
    external_id: str
    author: str | None = None
    title: str | None = None
    body: str | None = None
    url: str | None = None
    occurred_at: datetime = Field(default_factory=utcnow, index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))

    __tablename__ = "hub_items"


class SyncRun(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    status: str = "running"
    services: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))

    __tablename__ = "hub_sync_runs"


class ServiceStatus(SQLModel, table=True):
    service: str = Field(primary_key=True)
    enabled: bool = True
    ok: bool | None = None
    error: str | None = None
    item_count: int = 0
    last_synced_at: datetime | None = None

    __tablename__ = "hub_service_status"


class Digest(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    period_start: datetime
    period_end: datetime
    content: str

    __tablename__ = "hub_digests"


class ChatMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    role: str = Field(index=True)
    content: str
    created_at: datetime = Field(default_factory=utcnow, index=True)

    __tablename__ = "hub_chat_messages"


class ActionDraft(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    service: str = Field(index=True)
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    status: str = Field(default="pending", index=True)
    result: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    __tablename__ = "hub_action_drafts"
