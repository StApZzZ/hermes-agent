"""Telethon connection for the dedicated account: one connection per tool call, under a file lock.

The gateway, a classic CLI and a cron run may all serve the same profile. Two processes driving one
MTProto auth key at once get ``AUTH_KEY_DUPLICATED`` and Telegram revokes the session, so every call
takes ``<home>/tg_account/session.lock`` first, connects, does its work and disconnects. The SQLite
session file keeps the entity cache between calls, so a username is resolved once, not per call.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Optional

API_ID_ENV = "TG_ACCOUNT_API_ID"
API_HASH_ENV = "TG_ACCOUNT_API_HASH"
SESSION_NAME = "account"  # Telethon appends ".session"
LOCK_TIMEOUT_SECONDS = 60.0


class NotConfigured(RuntimeError):
    """The account has no API credentials or no logged-in session in this profile."""


def state_dir(home: Optional[Path] = None) -> Path:
    """``<HERMES_HOME>/tg_account``, resolved at call time so each served profile gets its own."""
    if home is None:
        from hermes_constants import get_hermes_home
        home = get_hermes_home()
    return Path(home) / "tg_account"


def session_path(home: Optional[Path] = None) -> Path:
    return state_dir(home) / f"{SESSION_NAME}.session"


def ensure_state_dir(home: Optional[Path] = None) -> Path:
    path = state_dir(home)
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


@dataclass(frozen=True)
class Credentials:
    api_id: int
    api_hash: str


def read_credentials() -> Optional[Credentials]:
    """API id/hash from the profile's secrets; ``None`` when either is missing or malformed."""
    from agent.secret_scope import get_secret
    raw_id = (get_secret(API_ID_ENV) or "").strip()
    api_hash = (get_secret(API_HASH_ENV) or "").strip()
    if not raw_id.isdigit() or not api_hash:
        return None
    return Credentials(int(raw_id), api_hash)


def is_configured() -> bool:
    """Credentials present, a session file exists and Telethon is importable (the tools' ``check_fn``)."""
    try:
        import telethon
    except ImportError:
        return False
    return read_credentials() is not None and session_path().is_file()


def new_client(creds: Credentials, home: Optional[Path] = None) -> Any:
    from telethon import TelegramClient
    ensure_state_dir(home)
    client = TelegramClient(
        str(state_dir(home) / SESSION_NAME), creds.api_id, creds.api_hash,
        device_model="Hermes Agent", system_version="Linux", app_version="tg_account 0.1",
        flood_sleep_threshold=0,  # surface every FloodWait to the caller instead of sleeping inside a tool call
    )
    return client


@contextlib.asynccontextmanager
async def session_lock(home: Optional[Path] = None, timeout: float = LOCK_TIMEOUT_SECONDS) -> AsyncIterator[None]:
    """Cross-process exclusive lock on the session; polls so the event loop is never blocked."""
    import fcntl  # the plugin is linux/macos only (plugin.yaml platforms)
    lock_path = ensure_state_dir(home) / "session.lock"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("the Telegram account is busy in another Hermes process; retry shortly")
                await asyncio.sleep(0.2)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@contextlib.asynccontextmanager
async def connected() -> AsyncIterator[Any]:
    """An authorized, connected client for the calling profile; disconnects on exit."""
    from hermes_constants import get_hermes_home
    home = get_hermes_home()  # resolved before any await so a thread hop cannot change it
    creds = read_credentials()
    if creds is None or not session_path(home).is_file():
        raise NotConfigured("the Telegram account is not logged in; run `hermes tg-account login`")
    async with session_lock(home):
        client = new_client(creds, home)
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise NotConfigured("the Telegram session was revoked; run `hermes tg-account login` again")
            yield client
        finally:
            await client.disconnect()
