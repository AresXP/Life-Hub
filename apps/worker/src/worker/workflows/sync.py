"""The Life Hub sync workflow: fetch new items from every service into the app database."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import mistralai.workflows as workflows
import pydantic
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors
from sqlmodel import col

from worker.services import ALL_CONNECTORS, FETCHERS


class SyncInput(pydantic.BaseModel):
    services: list[str] | None = None


class SyncOutput(pydantic.BaseModel):
    run_id: int
    services: dict[str, Any]


@workflows.activity(name="hub-sync-start-run", retry_policy_max_attempts=1)
async def start_run() -> int:
    from db import get_session_maker
    from db.models.hub import SyncRun

    async with get_session_maker()() as session:
        run = SyncRun()
        session.add(run)
        await session.commit()
        await session.refresh(run)
        assert run.id is not None
        return run.id


@workflows.activity(name="hub-sync-upsert-items", retry_policy_max_attempts=1)
async def upsert_items(items: list[dict[str, Any]]) -> int:
    from sqlalchemy import select
    from db import get_session_maker
    from db.models.hub import HubItem

    written = 0
    async with get_session_maker()() as session:
        for data in items:
            existing = (
                await session.execute(
                    select(HubItem).where(col(HubItem.service) == data["service"], col(HubItem.external_id) == data["external_id"])
                )
            ).scalar_one_or_none()
            if existing is not None:
                continue
            session.add(
                HubItem(
                    service=data["service"],
                    kind=data["kind"],
                    external_id=data["external_id"],
                    author=data.get("author"),
                    title=data.get("title"),
                    body=data.get("body"),
                    url=data.get("url"),
                    occurred_at=datetime.fromisoformat(data["occurred_at"]),
                    payload=data.get("payload") or {},
                )
            )
            written += 1
        await session.commit()
    return written


@workflows.activity(name="hub-sync-record-status", retry_policy_max_attempts=1)
async def record_status(service: str, ok: bool, error: str | None, count: int) -> None:
    from db import get_session_maker
    from db.models.hub import ServiceStatus

    async with get_session_maker()() as session:
        status = await session.get(ServiceStatus, service)
        if status is None:
            status = ServiceStatus(service=service)
            session.add(status)
        status.ok = ok
        status.error = error
        status.item_count += count
        status.last_synced_at = datetime.now(UTC)
        await session.commit()


@workflows.activity(name="hub-sync-finish-run", retry_policy_max_attempts=1)
async def finish_run(run_id: int, services: dict[str, Any]) -> None:
    from db import get_session_maker
    from db.models.hub import SyncRun

    async with get_session_maker()() as session:
        run = await session.get(SyncRun, run_id)
        if run is not None:
            run.finished_at = datetime.now(UTC)
            run.status = "done"
            run.services = services
            await session.commit()


@workflows.activity(name="hub-sync-fetch", start_to_close_timeout=timedelta(seconds=120), retry_policy_max_attempts=2)
async def fetch(service: str) -> list[dict[str, Any]]:
    fetcher = FETCHERS[service]
    return await fetcher()


@workflows.workflow.define(name="life_hub_sync")
@uses_connectors(*ALL_CONNECTORS)
class SyncWorkflow:
    @workflows.workflow.entrypoint
    async def run(self, data: SyncInput) -> SyncOutput:
        services = data.services or list(FETCHERS)
        run_id = await start_run()
        results: dict[str, Any] = {}
        for service in services:
            try:
                items = await fetch(service)
                count = await upsert_items(items)
                await record_status(service, True, None, count)
                results[service] = {"ok": True, "new_items": count}
            except Exception as error:
                message = f"{type(error).__name__}: {error}"
                await record_status(service, False, message, 0)
                results[service] = {"ok": False, "error": message}
        await finish_run(run_id, results)
        return SyncOutput(run_id=run_id, services=json.loads(json.dumps(results)))
