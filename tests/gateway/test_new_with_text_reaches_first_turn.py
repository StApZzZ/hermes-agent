"""``/new <text>`` hands its text to the new session's first turn, not only to the session title.

Live (27.11) on Telegram: "/new создай заметку, напоминалку и план подготовки", then a batch of forwarded
messages. The text became the title, the agent saw only the forwarded messages and did none of it.
"""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import GatewayConfig, Platform
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.run_turn_runner import TurnRunner
from gateway.session import SessionEntry, SessionSource, build_session_key


def _runner(monkeypatch, key):
    import gateway.session_authorities as authorities
    import gateway.slash_commands_session as session_commands

    def entry(sid):
        return SessionEntry(session_key=key, session_id=sid, created_at=datetime.now(),
                            updated_at=datetime.now(), platform=Platform.TELEGRAM, chat_type="dm")
    runner = object.__new__(GatewayRunner)
    runner.config, runner.adapters, runner._background_tasks = GatewayConfig(), {}, set()
    runner.hooks = SimpleNamespace(emit=AsyncMock(), loaded_hooks=False)
    runner._session_model_overrides, runner._pending_model_notes, runner._voice_mode = {}, {}, {}
    runner._running_agents, runner._pending_messages, runner._session_db = {}, {}, None
    runner._agent_cache_lock, runner._format_session_info = None, lambda: ""
    runner.session_store = MagicMock(_entries={key: entry("sid-1")})
    runner.session_store.reset_session.return_value = entry("sid-2")

    async def paused(_runner, _session_id):
        return 0
    monkeypatch.setattr(session_commands, "paused_followers", paused)
    monkeypatch.setattr(authorities, "active_authority", lambda _r: MagicMock(logical_owner=lambda sid: sid, sessions={}))
    return runner


def _first_turn_message(runner, key, text):
    turn = object.__new__(TurnRunner)
    turn._runner, turn._ctx = runner, SimpleNamespace(session_key=key, message=text)
    turn._prepend_pending_note("_pending_new_session_notes")
    return turn._ctx.message


@pytest.mark.asyncio
async def test_the_text_of_new_reaches_the_first_turn_once(monkeypatch):
    source = SessionSource(platform=Platform.TELEGRAM, chat_id="c1", chat_type="dm", user_id="u1")
    key = build_session_key(source)
    runner = _runner(monkeypatch, key)
    request = "создай заметку, напоминалку и план подготовки"

    await runner._handle_reset_command(MessageEvent(text=f"/new {request}", source=source, message_id="m1"))

    first = _first_turn_message(runner, key, "Пересланное приглашение")
    assert request in first and first.endswith("Пересланное приглашение")
    assert _first_turn_message(runner, key, "дальше") == "дальше"  # one-shot


@pytest.mark.asyncio
async def test_a_bare_new_adds_nothing_and_clears_an_unused_note(monkeypatch):
    source = SessionSource(platform=Platform.TELEGRAM, chat_id="c1", chat_type="dm", user_id="u1")
    key = build_session_key(source)
    runner = _runner(monkeypatch, key)

    await runner._handle_reset_command(MessageEvent(text="/new сделай отчёт", source=source, message_id="m1"))
    await runner._handle_reset_command(MessageEvent(text="/new", source=source, message_id="m2"))

    assert _first_turn_message(runner, key, "привет") == "привет"
