"""Tutor mode is reachable from every surface: `/tutor` typed in a messaging chat (Telegram's
underscore form included) and in a local session (CLI/TUI/Desktop/ACP clients) loads the bundled
skill as that turn's text, with what the user asked to learn."""

import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from gateway.config import Platform
from gateway.session import SessionSource

BUNDLED = Path(__file__).resolve().parents[2] / "skills" / "education"


@pytest.fixture
def skills_dir(tmp_path, monkeypatch):
    """A home whose skills folder holds the bundled education skills, as `sync_skills` leaves it."""
    target = tmp_path / "skills"
    shutil.copytree(BUNDLED, target / "education")
    import agent.skill_commands as sc

    monkeypatch.setattr(sc, "_skill_commands_by_key", {})
    with patch("tools.skills_tool.SKILLS_DIR", target):
        yield target


def _messaging_turn(text: str, platform: Platform):
    from gateway.run_inbound import GatewayInboundMixin

    runner = SimpleNamespace(_hm_unknown_slash_reply=lambda command, source: f"Unknown command: /{command}",
                             _hm_bundle_slash_rewrite=lambda *a, **k: False)
    runner._hm_skill_slash_rewrite = GatewayInboundMixin._hm_skill_slash_rewrite.__get__(runner)
    parts = text.split(maxsplit=1)
    event = SimpleNamespace(text=text, get_command_args=lambda: parts[1] if len(parts) > 1 else "")
    reply = runner._hm_skill_slash_rewrite(event, SessionSource(platform=platform, chat_id="c1"), "qk", parts[0][1:])
    return reply, event.text


def test_tutor_in_a_telegram_chat_becomes_the_tutoring_turn(skills_dir):
    reply, text = _messaging_turn("/tutor why TCP needs a three-way handshake", Platform.TELEGRAM)
    assert reply is None  # the turn goes to the agent, it is not bounced as an unknown command
    assert "Probe: measure before teaching" in text
    assert "why TCP needs a three-way handshake" in text
    assert "hermes tutor status --json" in text


def test_telegram_underscore_form_reaches_the_practice_skill(skills_dir):
    # Telegram's command menu cannot hold a hyphen: /tutor_practice is what a tap sends.
    reply, text = _messaging_turn("/tutor_practice derivatives", Platform.TELEGRAM)
    assert reply is None
    assert "Hints: one rung per request" in text and "derivatives" in text


def test_learning_from_finished_work_is_a_command_of_its_own(skills_dir):
    reply, text = _messaging_turn("/tutor_from_work the last three commits", Platform.TELEGRAM)
    assert reply is None
    assert "Offer, do not impose" in text and "the last three commits" in text


def test_a_local_session_gets_the_same_turn_as_a_skill_directive(skills_dir):
    # The path a TUI, Desktop or ACP client's `/tutor` takes (slash.exec on the session's owner).
    from gateway.session_commands import _skill_directive

    directive = _skill_directive("tutor", "why TCP needs a three-way handshake", "route-1")
    assert directive["type"] == "skill" and directive["name"] == "tutor"
    assert "Probe: measure before teaching" in directive["message"]
    assert "why TCP needs a three-way handshake" in directive["message"]


def test_the_tutor_commands_are_offered_to_the_telegram_menu(skills_dir):
    from agent.skill_commands import get_skill_commands

    names = {entry.get("name") for entry in get_skill_commands().values()}
    assert {"tutor", "tutor-practice", "tutor-record", "tutor-from-work"} <= names
