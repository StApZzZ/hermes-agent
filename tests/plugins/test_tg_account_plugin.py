"""Behaviour contracts of the bundled ``tg_account`` plugin (``plugins/tg_account/``).

The plugin is loaded through real discovery in a temp ``HERMES_HOME`` and its tools are called through
``model_tools.handle_function_call``, so the ``pre_tool_call`` approval escalation and the human gate in
``tools.approval`` are the production ones. Telethon is replaced by an in-memory stand-in: tests never
reach Telegram.
"""
from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path

import pytest


class _RPCError(Exception):
    pass


def _fake_telethon(sent: list) -> dict[str, types.ModuleType]:
    telethon = types.ModuleType("telethon")
    errors = types.ModuleType("telethon.errors")
    errors.RPCError = _RPCError
    for name in ("PeerFloodError", "FloodWaitError", "SlowModeWaitError", "ChatWriteForbiddenError",
                 "UserBannedInChannelError", "ChannelPrivateError", "UsernameNotOccupiedError",
                 "UsernameInvalidError", "InviteHashExpiredError", "UserAlreadyParticipantError",
                 "InviteRequestSentError"):
        setattr(errors, name, type(name, (_RPCError,), {}))
    tl_types = types.ModuleType("telethon.types")

    class User:
        def __init__(self, id: int, username: str):
            self.id, self.username, self.first_name, self.last_name, self.bot = id, username, "Admin", None, False

    tl_types.User = User
    for name in ("Channel", "ChatInvite", "ChatInviteAlready", "ChatInvitePeek"):
        setattr(tl_types, name, type(name, (), {}))

    class TelegramClient:
        def __init__(self, *_a, **_kw):
            pass

        async def connect(self):
            return None

        async def disconnect(self):
            return None

        async def is_user_authorized(self):
            return True

        async def get_entity(self, value):
            return User(7, str(value))

        async def send_message(self, entity, text, reply_to=None):
            sent.append((entity.username, text))
            return types.SimpleNamespace(id=100 + len(sent))

    telethon.TelegramClient = TelegramClient
    telethon.errors, telethon.types, telethon.functions = errors, tl_types, types.ModuleType("telethon.functions")
    return {"telethon": telethon, "telethon.errors": errors, "telethon.types": tl_types,
            "telethon.functions": telethon.functions}


@pytest.fixture
def account(tmp_path, monkeypatch):
    """A temp home with the plugin enabled, a signed-in session and a fake Telethon; yields sent messages."""
    home = tmp_path / ".hermes"
    (home / "tg_account").mkdir(parents=True)
    (home / "tg_account" / "account.session").write_bytes(b"")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("TG_ACCOUNT_API_ID", "12345")
    monkeypatch.setenv("TG_ACCOUNT_API_HASH", "abcdef")
    sent: list = []
    for name, module in _fake_telethon(sent).items():
        monkeypatch.setitem(sys.modules, name, module)

    def configure(settings: dict | None = None) -> list:
        lines = ["plugins:", "  enabled: [tg_account]"]
        if settings:
            lines += ["  entries:", "    tg_account:", "      settings:"]
            lines += [f"        {key}: {value}" for key, value in settings.items()]
        (home / "config.yaml").write_text("\n".join(lines) + "\n")
        from hermes_cli.plugins import discover_plugins
        discover_plugins(force=True)
        return sent

    return configure


@pytest.fixture
def human(monkeypatch):
    """An interactive CLI user; ``answers`` is consumed per prompt, ``prompts`` records what they saw."""
    from tools import approval, approval_context, approval_prompt
    state = {"answers": [], "prompts": []}

    def prompt(command, description, *_a, **_kw):
        state["prompts"].append(description)
        if not state["answers"]:
            pytest.fail(f"unexpected approval prompt: {description}")
        return state["answers"].pop(0)

    monkeypatch.setattr(approval, "_is_interactive_cli", lambda: True)
    monkeypatch.setattr(approval, "_is_gateway_approval_context", lambda: False)
    monkeypatch.setattr(approval_context, "_is_gateway_approval_context", lambda: False)
    monkeypatch.setattr(approval, "prompt_dangerous_approval", prompt)
    monkeypatch.setattr(approval_prompt, "prompt_dangerous_approval", prompt)
    monkeypatch.setattr(approval, "is_current_session_yolo_enabled", lambda: False)
    monkeypatch.setattr("tools.terminal_tool._get_approval_callback", lambda: None, raising=False)
    return state


def _call(tool: str, args: dict) -> dict:
    from model_tools import handle_function_call
    return json.loads(handle_function_call(tool, args, task_id="t1", session_id="s1"))


def _journal(tmp_path: Path) -> list[dict]:
    path = tmp_path / ".hermes" / "tg_account" / "outreach.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_send_without_a_human_present_never_reaches_telegram(account, tmp_path):
    sent = account()
    result = _call("tg_send", {"chat": "@someadmin", "text": "hello"})
    assert "BLOCKED" in json.dumps(result, ensure_ascii=False)
    assert sent == []
    assert _journal(tmp_path) == []


def test_approved_send_goes_out_and_the_human_saw_the_exact_text(account, human, tmp_path):
    sent = account()
    human["answers"] = ["once"]
    result = _call("tg_send", {"chat": "@someadmin", "text": "Можно разместить пост о сервисе?"})
    assert result["success"] is True
    assert sent == [("someadmin", "Можно разместить пост о сервисе?")]
    assert "Можно разместить пост о сервисе?" in human["prompts"][0]
    [entry] = _journal(tmp_path)
    assert (entry["action"], entry["status"], entry["message_id"]) == ("send", "ok", 101)


def test_denied_send_is_not_sent(account, human):
    sent = account()
    human["answers"] = ["deny"]
    _call("tg_send", {"chat": "@someadmin", "text": "hello"})
    assert sent == []


def test_always_covers_only_that_exact_message(account, human):
    sent = account({"send_interval_seconds": 0})
    human["answers"] = ["always", "once"]
    _call("tg_send", {"chat": "@chat_a", "text": "first text"})
    _call("tg_send", {"chat": "@chat_b", "text": "another text"})
    assert len(human["prompts"]) == 2
    assert [text for _chat, text in sent] == ["first text", "another text"]


def test_second_send_inside_the_pause_is_refused_without_asking(account, human):
    sent = account({"send_interval_seconds": 600})
    human["answers"] = ["once"]
    _call("tg_send", {"chat": "@chat_a", "text": "one"})
    result = _call("tg_send", {"chat": "@chat_b", "text": "two"})
    assert "too fast" in json.dumps(result, ensure_ascii=False)
    assert len(human["prompts"]) == 1
    assert len(sent) == 1


def test_daily_budget_from_config_stops_sends(account, human, tmp_path):
    journal = tmp_path / ".hermes" / "tg_account" / "outreach.jsonl"
    now = time.time()
    journal.write_text("".join(json.dumps({"ts": now - 7200 - i, "action": "send", "status": "ok"}) + "\n"
                               for i in range(2)))
    sent = account({"daily_send_limit": 2, "send_interval_seconds": 0})
    result = _call("tg_send", {"chat": "@chat_a", "text": "three"})
    assert "daily send limit" in json.dumps(result, ensure_ascii=False)
    assert human["prompts"] == [] and sent == []


def test_read_tools_need_no_approval(account, human, tmp_path):
    account()
    result = _call("tg_outreach_log", {"days": 1})
    assert result == {"success": True, "days": 1, "entries": []}
    assert human["prompts"] == []


def test_addtgskill_starts_an_agent_turn_with_the_author_skill(account, monkeypatch):
    account()
    from hermes_cli.plugins import get_plugin_manager
    injected = []
    monkeypatch.setattr("hermes_cli.plugins_injection.inject_plugin_message",
                        lambda ctx, content, role, **kw: injected.append((content, kw)) or True)
    handler = get_plugin_manager()._plugin_commands["addtgskill"]["handler"]
    reply = handler("собирать новые посты из трёх AI-каналов", session_key="sk-1")
    [(content, kw)] = injected
    assert "tg_account:skill-author" in content and "собирать новые посты" in content
    assert kw["session_key"] == "sk-1"
    assert "Starting" in reply
    assert "Usage" in handler("   ")


def test_author_skill_is_loadable_by_its_plugin_name(account):
    account()
    from tools.skills_tool import skill_view
    view = json.loads(skill_view("tg_account:skill-author"))
    assert "skill_manage" in view["content"] and "clarify" in view["content"]


@pytest.mark.parametrize(("ref", "expected"), [
    ("@ai_chat", ("peer", "ai_chat")),
    ("https://t.me/ai_chat", ("peer", "ai_chat")),
    ("t.me/ai_chat/123", ("peer", "ai_chat")),
    ("https://t.me/+AbCdEf123", ("invite", "AbCdEf123")),
    ("https://t.me/joinchat/AbCdEf123", ("invite", "AbCdEf123")),
    ("-1001234567890", ("peer", -1001234567890)),
    ("me", ("peer", "me")),
])
def test_chat_references(ref, expected):
    from plugins.tg_account.tools import parse_ref
    assert parse_ref(ref) == expected
