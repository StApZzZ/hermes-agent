"""``hermes inventory``: what a client mirrors from this home, with no secret in it."""

import argparse
import json

import pytest

from hermes_cli import installation_inventory as inventory
from hermes_cli.subcommands.inventory import build_inventory_parser
from hermes_constants import get_hermes_home

BOT_TOKEN = "123456789:AAH-the-bot-token-value"
SECRETS = (BOT_TOKEN, "sk-live-provider-key", "header-secret-zzz", "arg-secret-yyy", "env-secret-xxx")


@pytest.fixture
def home():
    root = get_hermes_home()
    (root / ".env").write_text(f"TELEGRAM_BOT_TOKEN={BOT_TOKEN}\nOPENAI_API_KEY=sk-live-provider-key\n", encoding="utf-8")
    (root / "config.yaml").write_text(
        "mcp_servers:\n"
        "  docs:\n"
        "    url: https://mcp.example.com/sse?key=header-secret-zzz\n"
        "    headers: {Authorization: 'Bearer header-secret-zzz'}\n"
        "  local:\n"
        "    command: /usr/local/bin/npx\n"
        "    args: ['-y', 'server', '--token', 'arg-secret-yyy']\n"
        "    env: {API_KEY: env-secret-xxx}\n"
        "    enabled: false\n", encoding="utf-8")
    return root


def test_the_document_names_what_is_configured_and_carries_no_secret(home):
    document = inventory.collect_inventory()
    text = json.dumps(document)
    for secret in SECRETS:
        assert secret not in text
    assert document["errors"] == {}
    assert {"TELEGRAM_BOT_TOKEN", "OPENAI_API_KEY"} <= set(document["env_keys"])
    assert document["mcp_servers"] == {
        "docs": {"transport": "http", "target": "mcp.example.com", "enabled": True},
        "local": {"transport": "stdio", "target": "npx", "enabled": False}}
    assert document["platforms"]["bot_token_fingerprints"] == {"telegram": inventory.token_fingerprint(BOT_TOKEN)}
    assert "telegram" in document["platforms"]["connected"]
    assert document["hermes"]["profile"] and document["profiles"]
    assert document["tutor"]["open_sessions"] == []


def test_a_fingerprint_tells_the_same_token_from_another_one():
    assert inventory.token_fingerprint(BOT_TOKEN) == inventory.token_fingerprint(f" {BOT_TOKEN}\n")
    assert inventory.token_fingerprint(BOT_TOKEN) != inventory.token_fingerprint(BOT_TOKEN + "x")
    assert BOT_TOKEN[:8] not in inventory.token_fingerprint(BOT_TOKEN)


def test_one_unreadable_section_is_reported_and_the_rest_still_arrives(home, monkeypatch):
    def broken():
        raise OSError("jobs file is not readable")

    monkeypatch.setitem(inventory._SECTIONS, "cron_jobs", broken)
    document = inventory.collect_inventory()
    assert "cron_jobs" not in document
    assert "jobs file is not readable" in document["errors"]["cron_jobs"]
    assert "mcp_servers" in document and "skills" in document


def test_the_command_prints_json_for_the_asked_sections_and_refuses_unknown_ones(home, capsys):
    parser = argparse.ArgumentParser()
    build_inventory_parser(parser.add_subparsers(dest="command"))
    args = parser.parse_args(["inventory", "--json", "--section", "mcp_servers", "--section", "env_keys"])
    args.func(args)
    document = json.loads(capsys.readouterr().out)
    assert set(document) == {"schema", "generated_at", "errors", "mcp_servers", "env_keys"}

    args = parser.parse_args(["inventory", "--section", "nonsense"])
    with pytest.raises(SystemExit) as stopped:
        args.func(args)
    assert stopped.value.code == 2 and "nonsense" in capsys.readouterr().err
