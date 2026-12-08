"""``hermes tg-account login|status|logout``: sign the dedicated account in and out of this profile."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from typing import Any, Callable

from . import journal
from .client import (API_HASH_ENV, API_ID_ENV, Credentials, ensure_state_dir, new_client, read_credentials,
                     session_lock, session_path)

PLUGIN_ID = "tg_account"
_INJECTION_KEY = f"plugins.entries.{PLUGIN_ID}.allow_gateway_injection"


def register_cli(parser: argparse.ArgumentParser) -> None:
    subs = parser.add_subparsers(dest="tg_account_command", required=False)
    p_login = subs.add_parser("login", help="Sign the dedicated Telegram account in (API keys, phone, code, 2FA)")
    p_login.add_argument("--phone", default=None, help="Phone number in international format, e.g. +888...")
    p_login.add_argument("--reset-keys", action="store_true", help="Ask for api_id/api_hash again")
    subs.add_parser("status", help="Show the signed-in account and today's send/join budget")
    subs.add_parser("logout", help="End the Telegram session and delete it from this profile")


def make_dispatch(limits: Callable[[], journal.Limits]) -> Callable[[argparse.Namespace], int]:
    def dispatch(args: argparse.Namespace) -> int:
        sub = getattr(args, "tg_account_command", None) or "status"
        commands: dict[str, Callable[[argparse.Namespace], int]] = {
            "login": _cmd_login, "status": lambda a: _cmd_status(a, limits), "logout": _cmd_logout}
        return commands[sub](args)
    return dispatch


def _ask(question: str, *, secret: bool = False) -> str:
    try:
        return (getpass.getpass(f"{question}: ") if secret else input(f"{question}: ")).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(130)


def _credentials(reset: bool) -> Credentials:
    current = None if reset else read_credentials()
    if current is not None:
        print(f"Using the API keys already saved ({API_ID_ENV}, {API_HASH_ENV}).")
        return current
    print("Get api_id and api_hash at https://my.telegram.org → API development tools, "
          "signed in with the dedicated account's number.")
    api_id = _ask("api_id")
    while not api_id.isdigit():
        api_id = _ask("api_id (digits only)")
    api_hash = _ask("api_hash", secret=True)
    from hermes_cli.config import save_env_value
    save_env_value(API_ID_ENV, api_id)
    save_env_value(API_HASH_ENV, api_hash)
    print(f"✓ Saved {API_ID_ENV} and {API_HASH_ENV} to the profile's .env")
    return Credentials(int(api_id), api_hash)


async def _login(creds: Credentials, phone: str | None) -> Any:
    async with session_lock():
        client = new_client(creds)
        await client.start(
            phone=lambda: phone or _ask("Phone number (international format, e.g. +888...)"),
            code_callback=lambda: _ask("Login code (Telegram app, or Fragment for +888 numbers)"),
            password=lambda: _ask("Two-step verification password", secret=True),
        )
        try:
            return await client.get_me()
        finally:
            await client.disconnect()


def _offer_gateway_injection() -> None:
    from hermes_cli.config import load_config_readonly, set_config_value
    entry = ((load_config_readonly() or {}).get("plugins", {}).get("entries", {}) or {}).get(PLUGIN_ID) or {}
    if entry.get("allow_gateway_injection") is True:
        return
    print("\n/addtgskill starts an agent turn from a slash command. In the messaging gateway (Telegram) that "
          f"needs {_INJECTION_KEY}: true.")
    if _ask("Allow it now? [Y/n]").lower() in ("", "y", "yes", "д", "да"):
        set_config_value(_INJECTION_KEY, "true")


def _cmd_login(args: argparse.Namespace) -> int:
    try:
        import telethon
    except ImportError:
        print("The telethon package is missing: run `hermes plugins enable tg_account` (it installs it).",
              file=sys.stderr)
        return 1
    creds = _credentials(args.reset_keys)
    ensure_state_dir()
    try:
        me = asyncio.run(_login(creds, args.phone))
    except Exception as exc:  # health: allow BLE001 -- any login failure is reported, not a traceback
        print(f"✗ Login failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    os.chmod(session_path(), 0o600)
    print(f"✓ Signed in as {me.first_name or ''} (@{me.username or '—'}, id {me.id})")
    _offer_gateway_injection()
    print("Restart the gateway so it picks up the new keys: hermes gateway restart")
    return 0


def _cmd_status(_args: argparse.Namespace, limits: Callable[[], journal.Limits]) -> int:
    creds = read_credentials()
    if creds is None or not session_path().is_file():
        print("Not signed in. Run: hermes tg-account login")
        return 1

    async def _me() -> Any:
        async with session_lock():
            client = new_client(creds)
            await client.connect()
            try:
                return await client.get_me() if await client.is_user_authorized() else None
            finally:
                await client.disconnect()

    me = asyncio.run(_me())
    if me is None:
        print("The session was revoked. Run: hermes tg-account login")
        return 1
    usage = journal.usage(limits())
    print(f"Account: {me.first_name or ''} (@{me.username or '—'}, id {me.id})")
    print(f"Sent in 24 h: {usage['sends_24h']}/{usage['send_limit_24h']}, joined: "
          f"{usage['joins_24h']}/{usage['join_limit_24h']}, pause between sends: {usage['send_interval_seconds']} s")
    return 0


def _cmd_logout(_args: argparse.Namespace) -> int:
    creds = read_credentials()
    path = session_path()
    if creds is not None and path.is_file():
        async def _out() -> None:
            async with session_lock():
                client = new_client(creds)
                await client.connect()
                try:
                    await client.log_out()
                finally:
                    await client.disconnect()
        try:
            asyncio.run(_out())
        except Exception as exc:  # health: allow BLE001 -- the local session is removed either way
            print(f"Telegram did not confirm the logout ({exc}); removing the local session anyway.")
    path.unlink(missing_ok=True)
    print("✓ Signed out. The API keys stay in .env; remove them with `hermes config unset` if you no longer need them.")
    return 0
