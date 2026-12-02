"""A skill toggled or installed from the Webapp reaches the Telegram menu without a gateway restart."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from telegram.error import BadRequest

from gateway.config import Platform, PlatformConfig


def _adapter():
    from plugins.platforms.telegram.adapter import TelegramAdapter

    adapter = object.__new__(TelegramAdapter)
    adapter.platform = Platform.TELEGRAM
    adapter.config = PlatformConfig(enabled=True, token="***", extra={})
    adapter._bot = MagicMock()
    adapter._bot.set_my_commands = AsyncMock()
    adapter._forum_command_registered = {-100}
    return adapter


async def _push(adapter, menu, *, only_if_changed):
    with patch("hermes_cli.commands_platforms.telegram_menu_commands", lambda *, max_commands: (menu, 0)), \
            patch("hermes_cli.commands_platforms.telegram_menu_max_commands", lambda: 60), \
            patch("telegram.BotCommand", lambda c, d: SimpleNamespace(command=c, description=d)):
        await adapter._register_command_menu(only_if_changed=only_if_changed)


@pytest.mark.asyncio
async def test_refresh_pushes_only_a_changed_menu():
    adapter = _adapter()
    base = [("help", "Help")]
    await _push(adapter, base, only_if_changed=False)
    assert adapter._bot.set_my_commands.await_count == 3  # default, private, group scopes
    assert adapter._forum_command_registered == set()  # forum chats re-register lazily

    adapter._forum_command_registered.add(-100)
    await _push(adapter, base, only_if_changed=True)
    assert adapter._bot.set_my_commands.await_count == 3  # unchanged: no Bot API traffic
    assert adapter._forum_command_registered == {-100}

    await _push(adapter, base + [("notes", "notes skill")], only_if_changed=True)
    assert adapter._bot.set_my_commands.await_count == 6
    pushed = [c.command for c in adapter._bot.set_my_commands.await_args_list[-1].args[0]]
    assert pushed == ["help", "notes"]
    assert adapter._forum_command_registered == set()


@pytest.mark.asyncio
async def test_a_menu_no_scope_accepted_is_retried():
    adapter = _adapter()
    adapter._bot.set_my_commands = AsyncMock(side_effect=BadRequest("Bad Request"))
    await _push(adapter, [("help", "Help")], only_if_changed=False)
    adapter._bot.set_my_commands = AsyncMock()
    await _push(adapter, [("help", "Help")], only_if_changed=True)
    assert adapter._bot.set_my_commands.await_count == 3
