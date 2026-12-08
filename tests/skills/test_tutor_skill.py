"""The tutor skills against the CLI they drive: every command they teach must exist."""

import argparse
import re
import shlex
from pathlib import Path

import pytest

from hermes_cli.subcommands.tutor import build_tutor_parser

SKILLS = Path(__file__).resolve().parents[2] / "skills" / "education"
NAMES = ("tutor", "tutor-practice", "tutor-record", "tutor-from-work")
_COMMAND = re.compile(r"`(hermes tutor [^`]+)`")
_PLACEHOLDER = re.compile(r"<[^>]+>")


def _taught_commands(name: str) -> list[str]:
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    return sorted(set(_COMMAND.findall(text.replace("\\|", "|"))))


def _concrete(command: str) -> list[str]:
    """One runnable form of a documented command: placeholders filled, the first of each a|b|c
    choice taken, optional [groups] included, a trailing ' ...' dropped."""
    command = command.removesuffix(" ...").replace("[", " ").replace("]", " ")
    command = _PLACEHOLDER.sub("teach-20260101-abcd", command)
    words = [word.split("|")[0] for word in shlex.split(command)]
    return ["0" if word in ("N", "0-5") else word for word in words][1:]


def _subcommand_paths(parser: argparse.ArgumentParser, prefix: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    paths = {prefix}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                paths |= _subcommand_paths(child, (*prefix, name))
    return paths


@pytest.fixture(scope="module")
def parser():
    root = argparse.ArgumentParser()
    build_tutor_parser(root.add_subparsers(dest="command"))
    return root


@pytest.mark.parametrize("name", NAMES)
def test_every_command_a_skill_teaches_is_one_the_cli_accepts(name, parser):
    commands = _taught_commands(name)
    assert commands, f"{name} teaches no `hermes tutor` command"
    paths = _subcommand_paths(parser)
    for command in commands:
        words = _concrete(command)
        # Prose names a command by its bare path (`hermes tutor plan set`); a full line must parse.
        if all(word.isalpha() or word in ("import-learnharness",) for word in words):
            assert tuple(words) in paths, f"skills/education/{name}/SKILL.md names an unknown command: {command}"
            continue
        try:
            parser.parse_args(words)
        except SystemExit:
            pytest.fail(f"skills/education/{name}/SKILL.md teaches a command the CLI rejects: {command}")


def test_the_skills_cover_the_whole_loop_between_them():
    taught = {command.split()[2] for name in NAMES for command in _taught_commands(name)}
    assert {"status", "start", "assess", "plan", "record", "graph", "problem", "review", "close", "show"} <= taught
