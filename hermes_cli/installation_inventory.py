"""``hermes inventory``: what is installed and configured in this Hermes home, as one JSON document.

A client on another machine (the VS Code client over SSH) reads it to mirror the server's setup and
to check that the integrations on both sides agree. It names things and never carries a secret:
``.env`` appears as key names, config as the non-secret facts each section picks out.

The one value derived from a secret is a messaging bot token's fingerprint (a truncated SHA-256).
Two gateways polling the same bot token steal each other's updates, and "is it the same token on
both machines" cannot be answered from key names alone.
"""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import sys
from datetime import UTC, datetime
from typing import Any, Callable

logger = logging.getLogger(__name__)

SCHEMA = 1
_SUBSCRIPTION_CLIS = ("claude-cli", "codex-cli", "gemini-cli")
# The platforms whose credential is ONE bot token a second poller would contend for.
_BOT_TOKEN_KEYS = {"telegram": "TELEGRAM_BOT_TOKEN", "discord": "DISCORD_BOT_TOKEN", "slack": "SLACK_BOT_TOKEN"}


def token_fingerprint(value: str) -> str:
    return hashlib.sha256(b"hermes-inventory-v1\x00" + value.strip().encode("utf-8")).hexdigest()[:16]


def _hermes() -> dict:
    from hermes_cli.config import load_config
    from hermes_cli.profiles import get_active_profile_name
    from hermes_cli.version_info import get_version_info
    from hermes_constants import display_hermes_home

    return {"version": get_version_info().derived_version, "python": sys.version.split()[0],
            "os": f"{platform.system()} {platform.release()} {platform.machine()}",
            "profile": get_active_profile_name(), "home": display_hermes_home(),
            "config_version": load_config().get("_config_version")}


def _model() -> dict:
    from hermes_cli.config import load_config
    from hermes_cli.dump import _get_model_and_provider

    config = load_config()
    model, provider = _get_model_and_provider(config)
    fallbacks = [{"provider": entry.get("provider"), "model": entry.get("model")}
                 for entry in config.get("fallback_providers") or [] if isinstance(entry, dict)]
    return {"default": model, "provider": provider, "fallbacks": fallbacks}


def _subscription_clis() -> dict:
    from hermes_cli.auth import get_external_process_provider_status

    found = {}
    for provider in _SUBSCRIPTION_CLIS:
        status = get_external_process_provider_status(provider)
        if status.get("provider"):
            found[provider] = {"command": status.get("command"), "installed": bool(status.get("resolved_command")),
                               "auth_verified": bool(status.get("auth_verified"))}
    return found


def _env_keys() -> list[str]:
    from hermes_cli.dump import _dotenv_key_names

    return sorted(_dotenv_key_names())


def _platforms() -> dict:
    from gateway.config import load_gateway_config
    from hermes_cli.config import load_env

    env = load_env()
    connected = [str(p.value) for p in load_gateway_config().get_connected_platforms()]
    fingerprints = {name: token_fingerprint(env[key]) for name, key in _BOT_TOKEN_KEYS.items() if env.get(key)}
    return {"connected": connected, "bot_token_fingerprints": fingerprints}


def _gateway() -> dict:
    from hermes_cli.gateway import get_gateway_runtime_snapshot

    snapshot = get_gateway_runtime_snapshot()
    return {"running": bool(snapshot.running), "manager": str(snapshot.manager)}


def _mcp_servers() -> dict:
    from hermes_cli.mcp_config import _get_mcp_servers

    servers = {}
    for name, cfg in _get_mcp_servers().items():
        if not isinstance(cfg, dict):
            continue
        # The command's first word or the URL's host says which server it is; arguments, headers
        # and env are where credentials live, so they stay out.
        if cfg.get("url"):
            from urllib.parse import urlsplit
            servers[name] = {"transport": "http", "target": urlsplit(str(cfg["url"])).hostname or ""}
        else:
            servers[name] = {"transport": "stdio", "target": str(cfg.get("command", "")).split("/")[-1]}
        servers[name]["enabled"] = cfg.get("enabled", True) is not False
    return servers


def _plugins() -> list[dict]:
    from hermes_cli import plugins_cmd as pc

    enabled, disabled, active = pc._get_enabled_set(), pc._get_disabled_set(), pc._category_active_names()
    return [{"name": name, "version": str(version), "source": source,
             "status": pc._plugin_status(name, enabled, disabled, key=key, source=source, dir_path=path, active=active)}
            for name, version, _description, source, path, key in pc._discover_all_plugins()]


def _skills() -> list[dict]:
    from agent.skill_utils import get_disabled_skill_names
    from tools.skills_tool import find_all_skills, sort_skills

    disabled = get_disabled_skill_names()
    return [{"name": skill["name"], "category": skill["category"], "enabled": skill["name"] not in disabled}
            for skill in sort_skills(find_all_skills(skip_disabled=True))]


def _cron_jobs() -> list[dict]:
    from cron.jobs import list_jobs

    return [{"id": job.get("id"), "name": job.get("name"), "schedule": job.get("schedule_display"),
             "state": job.get("state"), "deliver": job.get("deliver")}
            for job in list_jobs(include_disabled=True)]


def _memory() -> dict:
    from hermes_cli.config import load_config

    return {"provider": (load_config().get("memory") or {}).get("provider") or "built-in"}


def _toolsets() -> list[str]:
    from hermes_cli.config import load_config

    return [str(name) for name in load_config().get("toolsets") or []]


def _profiles() -> list[str]:
    from hermes_cli.profiles import list_profiles

    return [profile.name for profile in list_profiles(lazy_skill_count=True)]


def _spaces() -> list[str]:
    from hermes_cli.spaces import list_spaces

    return [space.name for space in list_spaces()]


def _sync() -> dict:
    from hermes_cli.config import load_config

    section = load_config().get("sync") or {}
    return {"hosts": list(section.get("hosts") or []), "profiles": list(section.get("profiles") or [])}


def _tutor() -> dict:
    from hermes_cli.tutor import status_view

    view = status_view()
    view.pop("next_step")  # advice for the tutoring agent, not a fact about the installation
    return {**view, "due_today": len(view["due_today"])}


_SECTIONS: dict[str, Callable[[], Any]] = {
    "hermes": _hermes, "model": _model, "subscription_clis": _subscription_clis, "env_keys": _env_keys,
    "platforms": _platforms, "gateway": _gateway, "mcp_servers": _mcp_servers, "plugins": _plugins,
    "skills": _skills, "cron_jobs": _cron_jobs, "memory": _memory, "toolsets": _toolsets,
    "profiles": _profiles, "spaces": _spaces, "sync": _sync, "tutor": _tutor,
}


def collect_inventory(sections: list[str] | None = None) -> dict:
    """The inventory document. A section whose subsystem fails is reported under ``errors`` and
    left out, so one broken plugin or unreadable job file does not cost the reader everything else."""
    document: dict[str, Any] = {"schema": SCHEMA,
                                "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                "errors": {}}
    for name in sections or list(_SECTIONS):
        try:
            document[name] = _SECTIONS[name]()
        except Exception as exc:
            # A deliberate boundary: each section calls into a different subsystem with its own
            # failure types. The reader gets the text, the log gets the traceback.
            logger.warning("inventory section %s could not be read", name, exc_info=True)
            document["errors"][name] = f"{type(exc).__name__}: {exc}"
    return document


def _summary_lines(document: dict) -> list[str]:
    def count(key: str) -> str:
        return str(len(document[key])) if key in document else "?"

    hermes, model = document.get("hermes", {}), document.get("model", {})
    lines = [
        f"Hermes {hermes.get('version', '?')} · profile {hermes.get('profile', '?')} · {hermes.get('home', '?')}",
        f"Model: {model.get('default', '?')} via {model.get('provider', '?')}",
        f"Platforms: {', '.join(document.get('platforms', {}).get('connected', [])) or 'none'}"
        f" · gateway {'running' if document.get('gateway', {}).get('running') else 'not running'}",
        f"MCP servers: {count('mcp_servers')} · plugins: {count('plugins')} · skills: {count('skills')}"
        f" · cron jobs: {count('cron_jobs')} · profiles: {count('profiles')}",
    ]
    lines.extend(f"Could not read {name}: {error}" for name, error in document["errors"].items())
    return lines


def cmd_inventory(args) -> None:
    unknown = [name for name in args.section if name not in _SECTIONS]
    if unknown:
        print(f"hermes inventory: unknown section(s): {', '.join(unknown)} "
              f"(sections: {', '.join(_SECTIONS)})", file=sys.stderr)
        sys.exit(2)
    document = collect_inventory(args.section or None)
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    else:
        print("\n".join(_summary_lines(document)))
