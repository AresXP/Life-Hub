"""The Life Hub daily digest workflow: summarize the last 24 hours across every service."""

from datetime import UTC, datetime, timedelta
from typing import Any

import mistralai.workflows as workflows
import pydantic
from mistralai.workflows import Depends
from mistralai.workflows.plugins.mistralai import (
    ChatCompletionRequest,
    SystemMessage,
    UserMessage,
    mistralai_chat_complete,
)
from mistralai.workflows.plugins.mistralai.connectors import ConnectorClient, uses_connectors
from sqlmodel import col

from worker.services import gmail_send

DIGEST_MODEL = "mistral-medium-latest"


class DigestInput(pydantic.BaseModel):
    hours: int = 24
    email_digest: bool = True


class DigestOutput(pydantic.BaseModel):
    digest_id: int
    content: str
    emailed: bool


@workflows.activity(name="hub-digest-load-items", retry_policy_max_attempts=1)
async def load_items(hours: int) -> list[dict[str, Any]]:
    from sqlalchemy import select
    from db import get_session_maker
    from db.models.hub import HubItem

    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with get_session_maker()() as session:
        rows = (
            (
                await session.execute(
                    select(HubItem).where(col(HubItem.occurred_at) >= cutoff).order_by(col(HubItem.occurred_at).desc()).limit(500)
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                "service": row.service,
                "kind": row.kind,
                "author": row.author,
                "title": row.title,
                "body": (row.body or "")[:500],
                "occurred_at": row.occurred_at.isoformat(),
            }
            for row in rows
        ]


@workflows.activity(name="hub-digest-save", retry_policy_max_attempts=1)
async def save_digest(content: str, period_start: str, period_end: str) -> int:
    from db import get_session_maker
    from db.models.hub import Digest

    async with get_session_maker()() as session:
        digest = Digest(
            content=content,
            period_start=datetime.fromisoformat(period_start),
            period_end=datetime.fromisoformat(period_end),
        )
        session.add(digest)
        await session.commit()
        await session.refresh(digest)
        assert digest.id is not None
        return digest.id


@workflows.activity(name="hub-digest-email", retry_policy_max_attempts=1)
async def email_digest(
    content: str,
    recipient: str | None,
    client: ConnectorClient = Depends(gmail_send),
) -> bool:
    import os

    from worker.services import CONNECTOR_TOOLS

    if not recipient:
        recipient = os.environ.get("DIGEST_EMAIL_TO", "").strip()
    if not recipient:
        return False
    await client.call_tool(
        tool_name=CONNECTOR_TOOLS["gmail_send"],
        arguments={
            "to": recipient,
            "subject": f"Life Hub digest · {datetime.now(UTC):%Y-%m-%d}",
            "message": {"text": content},
        },
    )
    return True


@workflows.workflow.define(name="life_hub_digest")
@uses_connectors(gmail_send)
class DigestWorkflow:
    @workflows.workflow.entrypoint
    async def run(self, data: DigestInput) -> DigestOutput:
        period_end = workflows.workflow.now()
        items = await load_items(data.hours)
        if not items:
            content = "No activity was synced in the digest window. Connect services and run a sync first."
            digest_id = await save_digest(content, (period_end - timedelta(hours=data.hours)).isoformat(), period_end.isoformat())
            return DigestOutput(digest_id=digest_id, content=content, emailed=False)
        request = ChatCompletionRequest(
            model=DIGEST_MODEL,
            messages=[
                SystemMessage(
                    content=(
                        "You write a personal daily digest from raw activity items the user's Life Hub "
                        "synced (emails, Discord, Slack, GitHub, Notion, calendar, Drive, Instagram). "
                        "Write an insanely detailed but factual digest in Markdown: a one-paragraph "
                        "overview, then a section per service, then 'Action items'. Use only the data "
                        "given; never invent events, names or messages. Group related items. Note "
                        "anything that clearly needs a reply or attention."
                    )
                ),
                UserMessage(
                    content=(
                        f"Window: last {data.hours} hours, ending {period_end.isoformat()}.\n\n"
                        + "\n".join(
                            f"[{item['service']}/{item['kind']}] {item['occurred_at']} from {item['author']}: {item['title']} — {item['body']}"
                            for item in items
                        )
                    )
                ),
            ],
        )
        result = await mistralai_chat_complete(request)
        content = result.choices[0].message.content or ""
        period_start = period_end - timedelta(hours=data.hours)
        digest_id = await save_digest(content, period_start.isoformat(), period_end.isoformat())
        emailed = False
        if data.email_digest:
            try:
                emailed = await email_digest(content, None)
            except Exception:
                emailed = False
        return DigestOutput(digest_id=digest_id, content=content, emailed=emailed)
