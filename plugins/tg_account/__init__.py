"""tg_account: Hermes acts in Telegram through a dedicated user account (MTProto via Telethon).

Read tools search public chats, describe them, read messages and dialogs. Write tools (send, join,
leave) stop at the human-approval gate in the session that called them and count against a daily
budget. ``/addtgskill`` has the agent author a new skill for this account, asking clarifying questions
first. ``hermes tg-account login`` signs the account in.
"""
from __future__ import annotations

import functools
import hashlib
from pathlib import Path
from typing import Any, Optional

from . import journal, tools
from .cli import make_dispatch, register_cli
from .client import API_HASH_ENV, API_ID_ENV, is_configured

TOOLSET = "tg_account"
_SKILLS_DIR = Path(__file__).parent / "skills"
_AUTHOR_SKILL = "tg_account:skill-author"
_EMOJI = {"tg_send": "📨", "tg_join": "➕", "tg_leave": "➖", "tg_search_chats": "🔎"}


def _approval_message(tool_name: str, args: dict[str, Any]) -> str:
    chat = str(args.get("chat") or "?")
    if tool_name == "tg_send":
        reply = f" (reply to #{args['reply_to']})" if args.get("reply_to") else ""
        return f"send from the Telegram account to {chat}{reply}:\n«{args.get('text') or ''}»"
    verb = {"tg_join": "join", "tg_leave": "leave"}[tool_name]
    return f"{verb} {chat} with the Telegram account"


def _rule_key(tool_name: str, args: dict[str, Any]) -> str:
    """One approval covers exactly this message to this chat: "always" can never pre-approve other sends."""
    body = f"{args.get('chat')}\x00{args.get('text')}\x00{args.get('reply_to')}"
    return f"{tool_name}:{hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]}"


def make_pre_tool_call(limits: Any):
    def pre_tool_call(tool_name: str, args: dict, **_kw: Any) -> Optional[dict[str, Any]]:
        if tool_name not in tools.WRITE_TOOLS:
            return None
        args = args if isinstance(args, dict) else {}
        action = {"tg_send": "send", "tg_join": "join"}.get(tool_name)
        # Refuse before asking the human: an approval the budget would then reject wastes their attention.
        if action and (why := journal.refusal(action, limits())) is not None:
            return {"action": "block", "message": f"{tool_name} refused: {why}"}
        return {"action": "approve", "message": _approval_message(tool_name, args),
                "rule_key": _rule_key(tool_name, args)}
    return pre_tool_call


def make_addtgskill(ctx: Any):
    def addtgskill(raw_args: str, *, session_key: str = "", **_kw: Any) -> str:
        description = (raw_args or "").strip()
        if not description:
            return ("Usage: /addtgskill <what the skill should do>\n"
                    "Example: /addtgskill every morning collect new posts from three AI channels and summarize them")
        prompt = (f"Load the skill `{_AUTHOR_SKILL}` with skill_view and follow it exactly to create a new skill "
                  f"for the dedicated Telegram account. Ask me your clarifying questions first.\n\n"
                  f"What the skill should do (my words):\n{description}")
        if ctx.inject_message(prompt, session_key=session_key or None):
            return "Starting: the agent will ask a few questions, then draft the skill for your approval."
        return ("Could not start the agent from this command here. Allow it with "
                "`hermes config set plugins.entries.tg_account.allow_gateway_injection true` and restart the "
                "gateway, or just send the agent this message:\n\n" + prompt)
    return addtgskill


def register(ctx: Any) -> None:
    limits = functools.partial(journal.Limits.from_settings, ctx.get_config)
    with_limits = {"tg_account_status", "tg_send", "tg_join"}
    handlers = {
        "tg_account_status": tools.account_status, "tg_search_chats": tools.search_chats,
        "tg_chat_info": tools.chat_info, "tg_read": tools.read_messages, "tg_dialogs": tools.dialogs,
        "tg_outreach_log": tools.outreach_log, "tg_send": tools.send_message, "tg_join": tools.join_chat,
        "tg_leave": tools.leave_chat,
    }
    for name, handler in handlers.items():
        fn = functools.partial(handler, limits=limits) if name in with_limits else handler
        ctx.register_tool(
            name=name, toolset=TOOLSET, schema={"name": name, **tools.SCHEMAS[name]},
            handler=fn, check_fn=is_configured, requires_env=[API_ID_ENV, API_HASH_ENV], is_async=True,
            description=tools.SCHEMAS[name]["description"], emoji=_EMOJI.get(name, "✈️"),
        )
    ctx.register_hook("pre_tool_call", make_pre_tool_call(limits))
    ctx.register_command("addtgskill", make_addtgskill(ctx), description="Teach the Telegram account a new skill",
                         args_hint="<what the skill should do>")
    ctx.register_cli_command(name="tg-account", help="Sign the dedicated Telegram account in and out",
                             setup_fn=register_cli, handler_fn=make_dispatch(limits))
    for skill in ("skill-author", "outreach"):
        ctx.register_skill(skill, _SKILLS_DIR / skill / "SKILL.md")
