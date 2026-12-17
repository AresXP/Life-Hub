"""Life Hub API: synced items, service status, digests, chat, and action drafts."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from mistralai.client.models import UserMessage
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_session_maker
from db.models.hub import ActionDraft, ChatMessage, Digest, HubItem, ServiceStatus
from utils.mistral import mistral_client

router = APIRouter()

CHAT_MODEL = "mistral-medium-latest"

ACTION_KINDS = ("gmail.send", "slack.send", "discord.send", "instagram.comment")

class HubItemOut(BaseModel):
    id: int
    service: str
    kind: str
    author: str | None
    title: str | None
    body: str | None
    url: str | None
    occurred_at: datetime

class ServiceStatusOut(BaseModel):
    service: str
    enabled: bool
    ok: bool | None
    error: str | None
    item_count: int
    last_synced_at: datetime | None

class DigestOut(BaseModel):
    id: int
    created_at: datetime
    period_start: datetime
    period_end: datetime
    content: str

class ActionDraftOut(BaseModel):
    id: int
    service: str
    kind: str
    payload: dict[str, Any]
    status: str
    result: str | None
    created_at: datetime

class ChatAction(BaseModel):
    kind: Literal["gmail.send", "slack.send", "discord.send", "instagram.comment"]
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)

class ChatReply(BaseModel):
    answer: str
    actions: list[ChatAction] = Field(default_factory=list)

class ChatRequest(BaseModel):
    message: str

class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    created_at: datetime

class WorkflowStartOut(BaseModel):
    started: bool
    execution_id: str | None

async def session() -> AsyncGenerator[AsyncSession, None]:
    maker = get_session_maker()
    async with maker() as current:
        yield current

SessionDep = Annotated[AsyncSession, Depends(session)]

def _item_out(row: HubItem) -> HubItemOut:
    return HubItemOut(
        id=row.id,
        service=row.service,
        kind=row.kind,
        author=row.author,
        title=row.title,
        body=row.body,
        url=row.url,
        occurred_at=row.occurred_at,
    )

@router.get("/items")
async def list_items(
    session: SessionDep,
    service: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[HubItemOut]:
    statement = select(HubItem).order_by(HubItem.occurred_at.desc()).limit(limit)
    if service:
        statement = select(HubItem).where(HubItem.service == service).order_by(HubItem.occurred_at.desc()).limit(limit)
    rows = (await session.execute(statement)).scalars().all()
    return [_item_out(row) for row in rows]

@router.get("/services")
async def list_services(session: SessionDep) -> list[ServiceStatusOut]:
    rows = (await session.execute(select(ServiceStatus))).scalars().all()
    return [
        ServiceStatusOut(
            service=row.service,
            enabled=row.enabled,
            ok=row.ok,
            error=row.error,
            item_count=row.item_count,
            last_synced_at=row.last_synced_at,
        )
        for row in rows
    ]

@router.get("/digest/latest")
async def latest_digest(session: SessionDep) -> DigestOut | None:
    row = (
        (await session.execute(select(Digest).order_by(Digest.created_at.desc()).limit(1))).scalars().first()
    )
    if row is None:
        return None
    return DigestOut(
        id=row.id, created_at=row.created_at, period_start=row.period_start, period_end=row.period_end, content=row.content
    )

@router.post("/sync")
async def start_sync(session: SessionDep) -> WorkflowStartOut:
    from mistralai_capabilities.workflows.client import get_client

    client = await get_client()
    execution = await client.workflows.execute_workflow_async(
        workflow_identifier="life_hub_sync",
        input={"services": None},
    )
    return WorkflowStartOut(started=True, execution_id=getattr(execution, "id", None) or getattr(execution, "execution_id", None))

@router.post("/digest/generate")
async def generate_digest(session: SessionDep) -> DigestOut:
    from mistralai_capabilities.workflows.client import get_client

    client = await get_client()
    result = await client.workflows.execute_workflow_and_wait_async(
        workflow_identifier="life_hub_digest",
        input={"hours": 24, "email_digest": True},
        timeout_seconds=180,
    )
    outputs = getattr(result, "output", None) or {}
    content = outputs.get("content", "") if isinstance(outputs, dict) else ""
    digest_id = outputs.get("digest_id", 0) if isinstance(outputs, dict) else 0
    row = await session.get(Digest, digest_id) if digest_id else None
    if row is None:
        row = Digest(
            content=content or "Digest generation returned no content.",
            period_start=datetime.now(UTC),
            period_end=datetime.now(UTC),
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return DigestOut(
        id=row.id, created_at=row.created_at, period_start=row.period_start, period_end=row.period_end, content=row.content
    )

@router.get("/chat")
async def chat_history(session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[ChatMessageOut]:
    rows = (
        (await session.execute(select(ChatMessage).order_by(ChatMessage.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    return [
        ChatMessageOut(id=row.id, role=row.role, content=row.content, created_at=row.created_at)
        for row in reversed(list(rows))
    ]

@router.post("/chat")
async def chat(request: ChatRequest, session: SessionDep) -> ChatReply:
    items = (
        (
            await session.execute(
                select(HubItem).order_by(HubItem.occurred_at.desc()).limit(200)
            )
        )
        .scalars()
        .all()
    )
    context = "\n".join(
        f"[{row.service}/{row.kind}] {row.occurred_at.isoformat()} from {row.author}: {row.title} — {(row.body or '')[:200]}"
        for row in items
    )
    history = (
        (
            await session.execute(
                select(ChatMessage).order_by(ChatMessage.created_at.desc()).limit(10)
            )
        )
        .scalars()
        .all()
    )
    messages = [
        UserMessage(
            content=(
                "You are the assistant of a personal Life Hub holding the user's synced activity "
                "below. Answer only from this data; say clearly when something is not in it. When "
                "the user asks you to do something on a service, propose matching actions: they are "
                "drafted, shown for confirmation, and never sent from here.\n\n"
                f"ACTIVITY:\n{context}\n\n"
                f"CONVERSATION:\n"
                + "\n".join(f"{row.role}: {row.content}" for row in reversed(list(history)))
                + f"\n\nUSER: {request.message}"
            )
        )
    ]
    session.add(ChatMessage(role="user", content=request.message))
    await session.commit()
    client = mistral_client()
    reply = await client.chat.parse_async(
        model=CHAT_MODEL,
        messages=messages,
        response_format=ChatReply,
    )
    parsed = reply.choices[0].message.parsed
    if parsed is None:
        parsed = ChatReply(answer="The model returned no parsable answer.", actions=[])
    session.add(ChatMessage(role="assistant", content=parsed.answer))
    for action in parsed.actions:
        if action.kind in ACTION_KINDS:
            service = action.kind.split(".", 1)[0]
            session.add(ActionDraft(service=service, kind=action.kind, payload=action.payload))
    await session.commit()
    return parsed

@router.get("/actions")
async def list_actions(session: SessionDep, status: Annotated[str | None, Query()] = None) -> list[ActionDraftOut]:
    statement = select(ActionDraft).order_by(ActionDraft.created_at.desc()).limit(100)
    if status:
        statement = select(ActionDraft).where(ActionDraft.status == status).order_by(ActionDraft.created_at.desc()).limit(100)
    rows = (await session.execute(statement)).scalars().all()
    return [
        ActionDraftOut(
            id=row.id, service=row.service, kind=row.kind, payload=row.payload, status=row.status,
            result=row.result, created_at=row.created_at,
        )
        for row in rows
    ]

@router.post("/actions/{draft_id}/approve")
async def approve_action(draft_id: int, session: SessionDep) -> ActionDraftOut:

    from mistralai_capabilities.workflows.client import get_client

    draft = await session.get(ActionDraft, draft_id)
    if draft is None or draft.status != "pending":
        raise HTTPException(status_code=404, detail="No pending draft with that id")
    client = await get_client()
    result = await client.workflows.execute_workflow_and_wait_async(
        workflow_identifier="life_hub_action",
        input={"draft_id": draft_id},
        timeout_seconds=120,
    )
    draft = await session.get(ActionDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Draft vanished")
    return ActionDraftOut(
        id=draft.id, service=draft.service, kind=draft.kind, payload=draft.payload,
        status=draft.status, result=draft.result, created_at=draft.created_at,
    )

@router.post("/actions/{draft_id}/reject")
async def reject_action(draft_id: int, session: SessionDep) -> ActionDraftOut:

    draft = await session.get(ActionDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="No draft with that id")
    draft.status = "rejected"
    draft.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(draft)
    return ActionDraftOut(
        id=draft.id, service=draft.service, kind=draft.kind, payload=draft.payload,
        status=draft.status, result=draft.result, created_at=draft.created_at,
    )
