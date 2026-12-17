"""The Life Hub actions workflow: execute an approved action draft against its service."""

import json
from typing import Any

import mistralai.workflows as workflows
import pydantic
from mistralai.workflows import Depends
from mistralai.workflows.plugins.mistralai.connectors import ConnectorClient, uses_connectors

from worker.services import CONNECTOR_TOOLS, DISCORD_API, GRAPH_API, gmail_send, slack_send

ACTION_KINDS = {
    "gmail.send": "gmail",
    "slack.send": "slack",
    "discord.send": "discord",
    "instagram.comment": "instagram",
}


class ActionInput(pydantic.BaseModel):
    draft_id: int


class ActionOutput(pydantic.BaseModel):
    status: str
    result: str | None


@workflows.activity(name="hub-action-load", retry_policy_max_attempts=1)
async def load_draft(draft_id: int) -> dict[str, Any]:
    from db import get_session_maker
    from db.models.hub import ActionDraft

    async with get_session_maker()() as session:
        draft = await session.get(ActionDraft, draft_id)
        if draft is None:
            raise ValueError(f"Draft {draft_id} not found")
        return {"service": draft.service, "kind": draft.kind, "payload": draft.payload}


@workflows.activity(name="hub-action-mark", retry_policy_max_attempts=1)
async def mark_draft(draft_id: int, status: str, result: str | None) -> None:
    from datetime import UTC, datetime

    from db import get_session_maker
    from db.models.hub import ActionDraft

    async with get_session_maker()() as session:
        draft = await session.get(ActionDraft, draft_id)
        if draft is not None:
            draft.status = status
            draft.result = result
            draft.updated_at = datetime.now(UTC)
            await session.commit()


@workflows.activity(name="hub-action-send-gmail", retry_policy_max_attempts=1)
async def send_gmail(payload: dict[str, Any], client: ConnectorClient = Depends(gmail_send)) -> str:
    await client.call_tool(
        tool_name=CONNECTOR_TOOLS["gmail_send"],
        arguments={"to": payload.get("to"), "subject": payload.get("subject"), "message": {"text": payload.get("text", "")}},
    )
    return "sent"


@workflows.activity(name="hub-action-send-slack", retry_policy_max_attempts=1)
async def send_slack(payload: dict[str, Any], client: ConnectorClient = Depends(slack_send)) -> str:
    await client.call_tool(
        tool_name=CONNECTOR_TOOLS["slack_post"],
        arguments={"channel_id": payload.get("channel"), "text": payload.get("text")},
    )
    return "sent"


@workflows.activity(name="hub-action-send-discord", retry_policy_max_attempts=1)
async def send_discord(payload: dict[str, Any]) -> str:
    import os

    import httpx

    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_BOT_TOKEN is not configured")
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{DISCORD_API}/channels/{payload['channel_id']}/messages",
            headers={"Authorization": f"Bot {token}", "Content-Type": "application/json"},
            json={"content": payload.get("text", "")},
        )
        response.raise_for_status()
    return "sent"


@workflows.activity(name="hub-action-instagram-comment", retry_policy_max_attempts=1)
async def instagram_comment(payload: dict[str, Any]) -> str:
    import os

    import httpx

    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("INSTAGRAM_ACCESS_TOKEN is not configured")
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{GRAPH_API}/{payload['media_id']}/comments",
            params={"access_token": token, "message": payload.get("text", "")},
        )
        response.raise_for_status()
    return "sent"


@workflows.workflow.define(name="life_hub_action")
@uses_connectors(gmail_send, slack_send)
class ActionWorkflow:
    @workflows.workflow.entrypoint
    async def run(self, data: ActionInput) -> ActionOutput:
        draft = await load_draft(data.draft_id)
        payload = draft["payload"] or {}
        if draft["kind"] == "gmail.send":
            result = await send_gmail(payload)
        elif draft["kind"] == "slack.send":
            result = await send_slack(payload)
        elif draft["kind"] == "discord.send":
            result = await send_discord(payload)
        elif draft["kind"] == "instagram.comment":
            result = await instagram_comment(payload)
        else:
            result = f"unknown kind: {draft['kind']}"
        status = "sent" if result == "sent" else "failed"
        await mark_draft(data.draft_id, status, result)
        return ActionOutput(status=status, result=json.dumps({"result": result}))
