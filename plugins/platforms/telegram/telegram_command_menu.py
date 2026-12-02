"""Telegram BotCommand menu: registration in every scope, and a refresh that follows skill and plugin
changes made elsewhere (the Webapp's Skills page, a hub install, a skill the agent wrote) without a
gateway restart. Kept apart from adapter.py, which is over its size cap."""

import asyncio
import hashlib
import logging

from agent.i18n import get_language

logger = logging.getLogger("plugins.platforms.telegram.adapter")

_BOT_COMMAND_DESCRIPTION_LIMIT = 256  # Telegram's ``BotCommand`` description cap
# How often the menu is rebuilt off-loop and compared with the one last pushed; the Bot API is only
# called when it differs, so an idle bot costs one skill scan per interval and no network traffic.
COMMAND_MENU_REFRESH_SECONDS = 300


class TelegramCommandMenuMixin:
    """Menu registration for ``TelegramAdapter`` (needs ``_bot``, ``name``, ``_forum_command_registered``)."""

    _command_menu_fingerprint: str = ""  # language + menu payload last pushed via set_my_commands

    async def _register_command_menu(self, *, only_if_changed: bool = False) -> None:
        """Register the command menu (from COMMAND_REGISTRY) in every scope — Telegram picks the
        narrowest matching one per chat type; forum topics are handled lazily by _ensure_forum_commands.
        ``only_if_changed`` skips the Bot API when the menu matches the one last pushed (the refresh loop)."""
        from telegram import BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats, BotCommandScopeDefault
        from telegram.error import TelegramError

        from hermes_cli.commands_platforms import telegram_menu_commands, telegram_menu_max_commands
        if not self._bot:
            return
        max_commands = telegram_menu_max_commands()
        # Skill discovery resolves every skill path on disk; a slow filesystem after a reconnect must
        # not hold the gateway loop past the liveness watchdog (#110707). Only the Bot API call stays here.
        menu_commands, hidden_count = await asyncio.to_thread(telegram_menu_commands, max_commands=max_commands)
        # Descriptions are localized, so the fingerprint carries the language: a display.language change
        # invalidates the lazily registered forum scopes, as does any skill or plugin change.
        fingerprint = self._menu_fingerprint(menu_commands)
        if only_if_changed and fingerprint == self._command_menu_fingerprint:
            return
        bot_commands = self._bot_commands(menu_commands)
        pushed = 0
        for scope_cls in (BotCommandScopeDefault, BotCommandScopeAllPrivateChats, BotCommandScopeAllGroupChats):
            scope_name = getattr(scope_cls, "__name__", str(scope_cls))
            try:
                await self._bot.set_my_commands(bot_commands, scope=scope_cls())
                pushed += 1
                logger.info("[%s] set_my_commands OK for scope %s (%d cmds)", self.name, scope_name, len(bot_commands))
            except TelegramError as scope_err:  # BadRequest, NetworkError, TimedOut, RetryAfter
                logger.warning("[%s] set_my_commands FAILED for scope %s: %s", self.name, scope_name, scope_err)
        # Remember the menu only once some scope took it, so a refresh retries a menu no scope accepted.
        if pushed and fingerprint != self._command_menu_fingerprint:
            self._forum_command_registered.clear()
            self._command_menu_fingerprint = fingerprint
        if hidden_count:
            logger.info(
                "[%s] Telegram menu: %d commands registered, %d hidden (over %d limit). Use /help <page> for the full list.",
                self.name, len(menu_commands), hidden_count, max_commands)

    async def _command_menu_refresh_loop(self) -> None:
        """Re-push the menu when the skill/plugin set behind it changes; the Webapp and this bot share one
        process and one skills directory, so a skill toggled or installed there shows up here."""
        while True:
            try:
                await asyncio.sleep(COMMAND_MENU_REFRESH_SECONDS)
                if self._teardown_started or self.has_fatal_error:
                    return
                await self._register_command_menu(only_if_changed=True)
            except asyncio.CancelledError:
                return
            except Exception:
                logger.debug("[%s] Telegram command menu refresh failed", self.name, exc_info=True)

    @staticmethod
    def _bot_commands(menu_commands) -> list:
        """``BotCommand`` rows; Telegram caps a description at 256 chars (longer locales get cut)."""
        from telegram import BotCommand
        return [BotCommand(name, str(desc or "")[:_BOT_COMMAND_DESCRIPTION_LIMIT]) for name, desc in menu_commands]

    @staticmethod
    def _menu_fingerprint(menu_commands) -> str:
        payload = repr([get_language(), [tuple(row) for row in menu_commands]])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
