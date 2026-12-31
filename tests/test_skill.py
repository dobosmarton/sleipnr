"""Offline tests that the skill for coding agents still fits the wizard."""

import re
from pathlib import Path
from typing import Final

import pytest
import wizard
from fakes import INFRA, FakeScreen
from lib.config_files import ConfigFiles
from steps.context import Context

ROOT: Final = INFRA.parent
SKILL: Final = ROOT / ".agents/skills/sleipnr-setup"


def test_claude_code_gets_the_same_files_as_other_agents() -> None:
    assert (ROOT / ".claude/skills/sleipnr-setup").resolve() == SKILL.resolve()
    assert (ROOT / "CLAUDE.md").read_text() == "@AGENTS.md\n"


def test_every_step_of_the_wizard_is_explained(tmp_path: Path) -> None:
    context = Context(FakeScreen(), ConfigFiles("dev1", tmp_path))
    shown = [step.title for step in wizard.all_steps(context)]
    explained = re.findall(r"^## (.+)$", (SKILL / "steps.md").read_text(), re.MULTILINE)
    assert explained == [*shown, "Final check"]


@pytest.mark.parametrize("name", ["SKILL.md", "steps.md"])
def test_every_link_to_a_file_works(name: str) -> None:
    links = re.findall(r"\]\((?!https:)([^)#]+)\)", (SKILL / name).read_text())
    assert [link for link in links if not (SKILL / link).exists()] == []
