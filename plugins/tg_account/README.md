# tg_account

Hermes acts in Telegram through a dedicated **user** account (MTProto via Telethon), not the bot:
it can search public channels and groups, read them, and send, join or leave.

## Setup

```bash
hermes plugins enable tg_account   # installs telethon through PM
hermes tg-account login            # api_id/api_hash (my.telegram.org), phone, code, 2FA
hermes gateway restart
```

`login` stores `TG_ACCOUNT_API_ID` / `TG_ACCOUNT_API_HASH` in the profile's `.env` and the session in
`<HERMES_HOME>/tg_account/account.session` (0600). It offers to set
`plugins.entries.tg_account.allow_gateway_injection: true` so `/addtgskill` can start a turn from
Telegram.

## Tools (toolset `tg_account`)

| Tool | Approval |
|---|---|
| `tg_account_status`, `tg_search_chats`, `tg_chat_info`, `tg_read`, `tg_dialogs`, `tg_outreach_log` | no |
| `tg_send`, `tg_join`, `tg_leave` | every call |

Write tools are escalated by the plugin's `pre_tool_call` hook to the human-approval gate of the
calling session (CLI prompt, gateway buttons). The `rule_key` is a hash of the tool, chat and text,
so an "always" answer covers that exact message only. Unattended runs (cron) follow
`approvals.cron_mode`; yolo and `approvals.mode: off` bypass the gate like every other approval.

Budget (`plugins.entries.tg_account.settings`): `daily_send_limit` (20), `daily_join_limit` (10),
`send_interval_seconds` (60), counted over a rolling 24 hours from `outreach.jsonl`. Over-budget
calls are blocked before the human is asked.

## Concurrency

Each tool call connects, works and disconnects under `<HERMES_HOME>/tg_account/session.lock`, so the
gateway, a CLI and a cron run never drive one auth key at once (`AUTH_KEY_DUPLICATED` revokes the
session).

## Skills and commands

- `/addtgskill <description>` injects a turn that follows `tg_account:skill-author`: clarifying
  questions, a draft, `skill_manage` create in category `tg-account` after the user approves, a
  read-only dry run.
- `tg_account:outreach`: find communities, vet their rules, post only where allowed or ask the admin,
  a tailored message per chat.
