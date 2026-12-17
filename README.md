# Life Hub

A personal aggregator dashboard: syncs Gmail, Slack, GitHub, Notion, Google Calendar, Google Drive, Discord, and Instagram into one Postgres-backed app with an AI daily digest, an AI chat over your data, and an approve-before-send action queue.

## Prerequisites

- [Bun](https://bun.sh) and [uv](https://docs.astral.sh/uv/) on PATH
- Docker (for the database)
- A Mistral API key (`console.mistral.ai`)
- Python 3.12+, Node/Bun toolchain as installed by the CLI

## Run locally

```bash
git clone https://github.com/AresXP/Life-Hub
cd Life-Hub
bun run install-all        # installs bun + uv workspaces
cp .env.example .env       # then set MISTRAL_API_KEY and the secrets below
mistral dev                # starts web (3001), api (3000) and the worker; needs Docker for Postgres
```

Open http://localhost:3001.

## Credentials to set (in `.env` or as workspace secrets when deploying)

| Variable | Where to get it | Used for |
| --- | --- | --- |
| `MISTRAL_API_KEY` | console.mistral.ai | Model calls (digest, chat) |
| `DISCORD_BOT_TOKEN` | discord.com/developers → Bot → add bot to your servers | Discord sync + sending messages |
| `INSTAGRAM_ACCESS_TOKEN` | Instagram **business/creator** account via the Graph API (linked to a Facebook page) | Instagram sync + comment replies |
| `DIGEST_EMAIL_TO` | your address | Optional email delivery of the daily digest |

Gmail, Slack, GitHub, Notion, Calendar and Drive go through **Mistral connectors** — add credentials in Studio (workspace scope) for unattended runs. Their connector tool names are pinned in `apps/worker/src/worker/services.py` (`CONNECTOR_TOOLS`); run one real call and adjust the names there if your connector build differs. Every service fails independently: a missing credential shows as a red tile on the dashboard instead of breaking the sync.

## How it fits together

- `apps/worker/src/worker/workflows/sync.py` — `life_hub_sync`: fetches all services, upserts into Postgres, records per-service status
- `apps/worker/src/worker/workflows/digest.py` — `life_hub_digest`: AI summary of the last 24h, optionally emailed
- `apps/worker/src/worker/workflows/actions.py` — `life_hub_action`: sends an approved draft (email, Slack, Discord, Instagram comment)
- `apps/api` — `/api/hub/*` REST routes; `apps/web` — the dashboard
- `packages/py/db` — SQLModel tables + Alembic migration

Nothing is ever sent without an explicit approve click in the dashboard.

## Scheduling (when deployed to a Mistral workspace with Apps enabled)

Schedule `life_hub_sync` hourly and `life_hub_digest` daily at your preferred time (run each once by hand first). On a plan without Apps, run `mistral dev` on your own machine and trigger syncs from the dashboard's "Sync now" button instead.
