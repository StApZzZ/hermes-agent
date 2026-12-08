"""Outreach journal and the send/join budget it enforces.

Every write action (send, join, leave) is appended to ``<HERMES_HOME>/tg_account/outreach.jsonl``. The
budget is read back from the same file, so it holds across processes and restarts: a rolling 24-hour
cap per action and a minimum pause between two sends. The limits protect the account from Telegram's
anti-spam (``PEER_FLOOD``, @SpamBot restrictions); the model cannot change them, only the operator in
``config.yaml`` (``plugins.entries.tg_account.settings``).
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from .client import ensure_state_dir, state_dir

DAY_SECONDS = 24 * 3600


@dataclass(frozen=True)
class Limits:
    daily_sends: int = 20
    daily_joins: int = 10
    send_interval_seconds: int = 60

    @classmethod
    def from_settings(cls, get: Any) -> Limits:
        """``get(key, default)`` is ``ctx.get_config``; a non-integer or negative value keeps the default."""
        def _int(key: str, default: int) -> int:
            value = get(key, default)
            return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else default
        base = cls()
        return cls(daily_sends=_int("daily_send_limit", base.daily_sends),
                   daily_joins=_int("daily_join_limit", base.daily_joins),
                   send_interval_seconds=_int("send_interval_seconds", base.send_interval_seconds))


def journal_path(home: Optional[Path] = None) -> Path:
    return state_dir(home) / "outreach.jsonl"


def append(entry: dict[str, Any], home: Optional[Path] = None) -> None:
    ensure_state_dir(home)
    record = {"ts": time.time(), **entry}
    with journal_path(home).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def entries(since: float = 0.0, home: Optional[Path] = None) -> list[dict[str, Any]]:
    path = journal_path(home)
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue  # a torn last line from a crash must not hide the rest of the journal
        if isinstance(record, dict) and float(record.get("ts", 0)) >= since:
            out.append(record)
    return out


def _ok(records: Iterable[dict[str, Any]], action: str) -> list[dict[str, Any]]:
    return [r for r in records if r.get("action") == action and r.get("status") == "ok"]


def refusal(action: str, limits: Limits, now: Optional[float] = None) -> Optional[str]:
    """Why *action* (``send``/``join``) is over budget right now, or ``None`` when it may go ahead."""
    now = time.time() if now is None else now
    recent = entries(since=now - DAY_SECONDS)
    if action == "send":
        sends = _ok(recent, "send")
        if len(sends) >= limits.daily_sends:
            return (f"daily send limit reached ({limits.daily_sends} messages in 24 hours); "
                    "the account would risk a spam restriction")
        if sends:
            wait = limits.send_interval_seconds - (now - max(float(r["ts"]) for r in sends))
            if wait > 0:
                return f"sending too fast: wait {int(wait) + 1} s before the next message"
    elif action == "join" and len(_ok(recent, "join")) >= limits.daily_joins:
        return f"daily join limit reached ({limits.daily_joins} chats in 24 hours)"
    return None


def usage(limits: Limits, now: Optional[float] = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    recent = entries(since=now - DAY_SECONDS)
    return {
        "sends_24h": len(_ok(recent, "send")), "send_limit_24h": limits.daily_sends,
        "joins_24h": len(_ok(recent, "join")), "join_limit_24h": limits.daily_joins,
        "send_interval_seconds": limits.send_interval_seconds,
    }
