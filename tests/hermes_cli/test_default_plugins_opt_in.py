"""Catalog default plugins install only on opt-in (``plugins.install_defaults``, off in this fork).

Upstream installs and enables every ``default: true`` entry of the vendor's live catalog in every home
on boot and update. Here a remote list does not choose the code an install runs unless the owner
turns it on; lazy installs (``security.allow_lazy_installs``) stay on for everything else.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import pm.plugins_state
from hermes_cli import default_plugins
from hermes_cli.plugin_catalog import entry_from_mapping


def _home(tmp_path: Path, monkeypatch, config: str) -> Path:
    home = tmp_path / ".hermes"
    home.mkdir()
    (home / "config.yaml").write_text(config, encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("HERMES_DISABLE_LAZY_INSTALLS", raising=False)
    return home


def _entry():
    return entry_from_mapping({
        "name": "demo-default", "repo": "https://github.com/NousResearch/hermes-official-plugins", "sha": "a" * 40,
        "description": "d", "maintainer": "NousResearch", "tier": "official", "default": True,
    }, "demo-default")


def test_a_home_that_did_not_opt_in_installs_no_default(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, "{}\n")
    monkeypatch.setattr("hermes_cli.left_core_migration.migrate._install_into",
                        lambda *a, **k: pytest.fail("nothing may be installed without the opt-in"))

    assert default_plugins.fetch_policy(home) == "allowed", "lazy installs stay on for everything else"
    assert default_plugins.defaults_policy(home) == "denied"
    result = default_plugins.install_defaults(home, entries=[_entry()])
    assert result["installed"] == [] and result["owed"] == []


def test_boot_never_spawns_the_installer_without_the_opt_in(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, "{}\n")
    monkeypatch.setattr(pm.plugins_state, "dependency_homes", lambda: [home])
    monkeypatch.setattr(default_plugins, "spawn_install", lambda *a, **k: pytest.fail("no installer child"))

    assert default_plugins.step_install_default_plugins().get("skipped")


def test_the_opt_in_allows_the_pass(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, "plugins:\n  install_defaults: true\n")
    assert default_plugins.defaults_policy(home) == "allowed"
