"""The Telegram command menu must show skills, not only built-ins (the Webapp palette shows them all)."""

import json
from unittest.mock import patch

from hermes_cli.commands_platforms import telegram_menu_commands


def _skill_cmds(local_dir, *names):
    return {
        f"/{name}": {"name": name, "description": f"{name} skill",
                     "skill_md_path": f"{local_dir}/{name}/SKILL.md", "skill_dir": f"{local_dir}/{name}"}
        for name in names
    }


def _menu(tmp_path, monkeypatch, core, skills, *, max_commands, mode="prepend", usage=None):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    local_dir = tmp_path / "skills"
    local_dir.mkdir(exist_ok=True)
    if usage is not None:
        (local_dir / ".usage.json").write_text(json.dumps(usage), encoding="utf-8")
    menu_cfg = {"max_commands": max_commands, "priority_mode": mode, "priority": []}
    with (
        patch("hermes_cli.commands_platforms.telegram_bot_commands", return_value=core),
        patch("agent.skill_commands.get_skill_commands", return_value=_skill_cmds(local_dir, *skills)),
        patch("hermes_cli.plugins.get_plugin_commands", return_value={}),
        patch("tools.skills_tool.SKILLS_DIR", local_dir),
        patch("hermes_cli.commands_platforms._telegram_command_menu_config", return_value=menu_cfg),
    ):
        menu, hidden = telegram_menu_commands(max_commands=max_commands)
    return [name for name, _desc in menu], hidden


def test_skills_take_slots_before_unprioritized_builtins(tmp_path, monkeypatch):
    core = [("help", "Help"), ("new", "New"), ("rollback", "Rollback"), ("title", "Title")]
    names, hidden = _menu(tmp_path, monkeypatch, core, ["notes", "github"], max_commands=4)
    assert names == ["help", "new", "github", "notes"]
    assert hidden == 2


def test_pinned_then_most_used_skills_win_scarce_slots(tmp_path, monkeypatch):
    core = [("help", "Help")]
    usage = {"rare": {"use_count": 1}, "daily": {"use_count": 9, "view_count": 3},
             "pinned-one": {"pinned": True}}
    names, hidden = _menu(tmp_path, monkeypatch, core, ["aaa", "daily", "pinned-one", "rare"],
                          max_commands=4, usage=usage)
    assert names == ["help", "pinned_one", "daily", "rare"]
    assert hidden == 1


def test_replace_mode_keeps_builtins_first(tmp_path, monkeypatch):
    core = [("help", "Help"), ("rollback", "Rollback")]
    names, _hidden = _menu(tmp_path, monkeypatch, core, ["notes"], max_commands=2, mode="replace")
    assert names == ["help", "rollback"]
