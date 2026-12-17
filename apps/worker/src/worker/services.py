"""Per-service fetchers for the Life Hub sync.

Connector-backed fetchers (Gmail, Slack, GitHub, Notion, Calendar, Drive) call the workspace
connector gateway with ``run_as="deployment"``; their tool names are pinned in
``CONNECTOR_TOOLS`` and must be verified with one real call once a workspace credential exists.
Discord and Instagram are plain HTTP APIs driven by workspace secrets.
"""

import os
from datetime import UTC, datetime
from typing import Any

from mistralai.workflows import Depends
from mistralai.workflows.plugins.mistralai.connectors import ConnectorClient, connector, uses_connectors

gmail_conn = connector("gmail", run_as="deployment", auto_auth=False)
slack_conn = connector("slack", run_as="deployment", auto_auth=False)
github_conn = connector("github_app", run_as="deployment", auto_auth=False)
notion_conn = connector("notion", run_as="deployment", auto_auth=False)
calendar_conn = connector("google_calendar", run_as="deployment", auto_auth=False)
drive_conn = connector("google_drive_mcp", run_as="deployment", auto_auth=False)
gmail_send = connector("gmail", run_as="deployment", auto_auth=False)
slack_send = connector("slack", run_as="deployment", auto_auth=False)

ALL_CONNECTORS = (gmail_conn, slack_conn, github_conn, notion_conn, calendar_conn, drive_conn)

CONNECTOR_TOOLS: dict[str, str] = {
    "gmail_search": "search_emails",
    "gmail_send": "send_email",
    "slack_search": "search_messages",
    "slack_post": "post_message",
    "github_issues": "list_issues",
    "notion_search": "search_pages",
    "calendar_list": "list_events",
    "drive_list": "search_files",
}

DISCORD_API = "https://discord.com/api/v10"
GRAPH_API = "https://graph.facebook.com/v21.0"


def _iso(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _item(
    service: str,
    kind: str,
    external_id: str,
    author: str | None = None,
    title: str | None = None,
    body: str | None = None,
    url: str | None = None,
    occurred_at: datetime | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "service": service,
        "kind": kind,
        "external_id": str(external_id),
        "author": author,
        "title": title,
        "body": body,
        "url": url,
        "occurred_at": (occurred_at or datetime.now(UTC)).isoformat(),
        "payload": payload or {},
    }


async def _connector_json(client: ConnectorClient, tool: str, arguments: dict[str, Any]) -> Any:
    result = await client.call_tool(tool_name=tool, arguments=arguments)
    content = result.get("content") or []
    if isinstance(content, list) and content:
        text = content[0].get("text", "")
        try:
            import json

            return json.loads(text)
        except (TypeError, ValueError):
            return text
    return result


async def fetch_gmail(client: ConnectorClient = Depends(gmail_conn)) -> list[dict[str, Any]]:
    data = await _connector_json(client, CONNECTOR_TOOLS["gmail_search"], {"max_results": 25})
    messages = data.get("items", data) if isinstance(data, dict) else data
    items = []
    for message in messages or []:
        items.append(
            _item(
                "gmail",
                "email",
                message.get("id") or message.get("message_id"),
                author=(", ".join(message.get("from", [])) if isinstance(message.get("from"), list) else message.get("from")),
                title=message.get("subject"),
                body=message.get("snippet") or message.get("body"),
                occurred_at=_iso(message.get("date") or message.get("received_at")),
                payload=message,
            )
        )
    return items


async def fetch_slack(client: ConnectorClient = Depends(slack_conn)) -> list[dict[str, Any]]:
    data = await _connector_json(client, CONNECTOR_TOOLS["slack_search"], {"query": "", "limit": 25})
    messages = data.get("items", data) if isinstance(data, dict) else data
    items = []
    for message in messages or []:
        items.append(
            _item(
                "slack",
                "message",
                message.get("id") or message.get("ts"),
                author=message.get("user") or message.get("username"),
                title=message.get("channel"),
                body=message.get("text"),
                url=message.get("permalink"),
                occurred_at=_iso(message.get("ts") or message.get("timestamp")),
                payload=message,
            )
        )
    return items


async def fetch_github(client: ConnectorClient = Depends(github_conn)) -> list[dict[str, Any]]:
    data = await _connector_json(client, CONNECTOR_TOOLS["github_issues"], {"state": "all", "limit": 25})
    issues = data.get("items", data) if isinstance(data, dict) else data
    items = []
    for issue in issues or []:
        items.append(
            _item(
                "github",
                "issue",
                issue.get("id") or issue.get("number"),
                author=(issue.get("user") or {}).get("login") if isinstance(issue.get("user"), dict) else issue.get("user"),
                title=issue.get("title"),
                body=(issue.get("body") or "")[:2000],
                url=issue.get("html_url") or issue.get("url"),
                occurred_at=_iso(issue.get("updated_at") or issue.get("created_at")),
                payload={"state": issue.get("state"), "repository": issue.get("repository")},
            )
        )
    return items


async def fetch_notion(client: ConnectorClient = Depends(notion_conn)) -> list[dict[str, Any]]:
    data = await _connector_json(client, CONNECTOR_TOOLS["notion_search"], {"query": "", "page_size": 25})
    pages = data.get("items", data) if isinstance(data, dict) else data
    items = []
    for page in pages or []:
        items.append(
            _item(
                "notion",
                "page",
                page.get("id"),
                author=page.get("last_edited_by") if isinstance(page.get("last_edited_by"), str) else None,
                title=(page.get("properties") or {}).get("title", page.get("title") or page.get("url")),
                url=page.get("url"),
                occurred_at=_iso(page.get("last_edited_time")),
                payload={"parent": page.get("parent")},
            )
        )
    return items


async def fetch_calendar(client: ConnectorClient = Depends(calendar_conn)) -> list[dict[str, Any]]:
    data = await _connector_json(client, CONNECTOR_TOOLS["calendar_list"], {"max_results": 25})
    events = data.get("items", data) if isinstance(data, dict) else data
    items = []
    for event in events or []:
        items.append(
            _item(
                "calendar",
                "event",
                event.get("id"),
                author=event.get("creator", {}).get("email") if isinstance(event.get("creator"), dict) else None,
                title=event.get("summary"),
                body=event.get("description"),
                url=event.get("htmlLink") or event.get("html_link"),
                occurred_at=_iso((event.get("start") or {}).get("dateTime") or (event.get("start") or {}).get("date")),
                payload={"location": event.get("location"), "end": event.get("end")},
            )
        )
    return items


async def fetch_drive(client: ConnectorClient = Depends(drive_conn)) -> list[dict[str, Any]]:
    data = await _connector_json(client, CONNECTOR_TOOLS["drive_list"], {"query": "", "limit": 25})
    files = data.get("items", data) if isinstance(data, dict) else data
    items = []
    for file in files or []:
        items.append(
            _item(
                "drive",
                "file",
                file.get("id"),
                author=file.get("owner") or file.get("owningUser", {}).get("emailAddress"),
                title=file.get("name"),
                url=file.get("webViewLink") or file.get("web_view_link") or file.get("url"),
                occurred_at=_iso(file.get("modifiedTime") or file.get("modified_time")),
                payload={"mime_type": file.get("mimeType") or file.get("mime_type")},
            )
        )
    return items


async def fetch_discord() -> list[dict[str, Any]]:
    import os

    import httpx

    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_BOT_TOKEN is not configured")
    headers = {"Authorization": f"Bot {token}"}
    items: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=30) as client:
        guilds = (await client.get(f"{DISCORD_API}/users/@me/guilds", headers=headers)).raise_for_status().json()
        for guild in guilds[:5]:
            channels = (
                (await client.get(f"{DISCORD_API}/guilds/{guild['id']}/channels", headers=headers)).raise_for_status().json()
            )
            text_channels = [channel for channel in channels if channel.get("type") == 0][:5]
            for channel in text_channels:
                response = await client.get(
                    f"{DISCORD_API}/channels/{channel['id']}/messages",
                    headers=headers,
                    params={"limit": 15},
                )
                response.raise_for_status()
                for message in response.json():
                    items.append(
                        _item(
                            "discord",
                            "message",
                            message["id"],
                            author=message["author"].get("username"),
                            title=f"#{channel['name']} · {guild['name']}",
                            body=message.get("content"),
                            occurred_at=_iso(message.get("timestamp")),
                            payload={"channel_id": channel["id"], "guild_id": guild["id"]},
                        )
                    )
    return items


async def fetch_instagram() -> list[dict[str, Any]]:
    import os

    import httpx

    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("INSTAGRAM_ACCESS_TOKEN is not configured")
    items: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=30) as client:
        accounts = (
            (await client.get(f"{GRAPH_API}/me/accounts", params={"access_token": token, "fields": "instagram_business_account{name,username}"}))
            .raise_for_status()
            .json()
            .get("data", [])
        )
        for account in accounts:
            ig = account.get("instagram_business_account") or {}
            ig_id = ig.get("id")
            if not ig_id:
                continue
            media = (
                (await client.get(f"{GRAPH_API}/{ig_id}/media", params={"access_token": token, "fields": "id,caption,timestamp,permalink", "limit": 10}))
                .raise_for_status()
                .json()
                .get("data", [])
            )
            for post in media:
                items.append(
                    _item(
                        "instagram",
                        "post",
                        post["id"],
                        author=ig.get("username"),
                        title=(post.get("caption") or "")[:120],
                        url=post.get("permalink"),
                        occurred_at=_iso(post.get("timestamp")),
                        payload={"ig_id": ig_id},
                    )
                )
                comments = (
                    (await client.get(f"{GRAPH_API}/{post['id']}/comments", params={"access_token": token, "fields": "id,text,timestamp,username", "limit": 20}))
                    .raise_for_status()
                    .json()
                    .get("data", [])
                )
                for comment in comments:
                    items.append(
                        _item(
                            "instagram",
                            "comment",
                            comment["id"],
                            author=comment.get("username"),
                            body=comment.get("text"),
                            occurred_at=_iso(comment.get("timestamp")),
                            payload={"post_id": post["id"], "ig_id": ig_id},
                        )
                    )
    return items


FETCHERS = {
    "gmail": fetch_gmail,
    "slack": fetch_slack,
    "github": fetch_github,
    "notion": fetch_notion,
    "calendar": fetch_calendar,
    "drive": fetch_drive,
    "discord": fetch_discord,
    "instagram": fetch_instagram,
}
