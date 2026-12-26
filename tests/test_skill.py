"""Offline tests that the skill for coding agents still fits the wizard."""

import re
import subprocess
from pathlib import Path
from typing import Final

import pytest
import wizard
from fakes import INFRA, FakeScreen
from lib.config_files import ConfigFiles
from steps.context import Context
from steps.network import RIGHTS

ROOT: Final = INFRA.parent
SKILL: Final = ROOT / ".agents/skills/sleipnr-setup"
UNSAVED_WORK: Final = SKILL / "scripts/unsaved-work.sh"


def test_claude_code_gets_the_same_files_as_other_agents() -> None:
    assert (ROOT / ".claude/skills/sleipnr-setup").resolve() == SKILL.resolve()
    assert (ROOT / "CLAUDE.md").read_text() == "@AGENTS.md\n"


def test_every_step_of_the_wizard_is_explained(tmp_path: Path) -> None:
    context = Context(FakeScreen(), ConfigFiles("dev1", tmp_path))
    shown = [step.title for step in wizard.all_steps(context)]
    explained = re.findall(r"^## (.+)$", (SKILL / "steps.md").read_text(), re.MULTILINE)
    assert explained == [*shown, "Final check"]


def test_the_key_needs_the_same_rights_as_in_the_wizard() -> None:
    assert RIGHTS in (SKILL / "steps.md").read_text()


@pytest.mark.parametrize("name", ["SKILL.md", "steps.md"])
def test_every_link_to_a_file_works(name: str) -> None:
    links = re.findall(r"\]\((?!https:)([^)#]+)\)", (SKILL / name).read_text())
    assert [link for link in links if not (SKILL / link).exists()] == []


class TestUnsavedWork:
    @staticmethod
    def look(home: Path) -> str:
        done = subprocess.run(
            ["bash", UNSAVED_WORK],
            capture_output=True,
            text=True,
            check=True,
            env={"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
        )
        return done.stdout

    def test_what_was_never_pushed_is_listed(self, tmp_path: Path) -> None:
        repository = tmp_path / "work/app"
        repository.mkdir(parents=True)
        git = [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=a",
            "-c",
            "user.email=a@b",
        ]
        subprocess.run([*git, "init", "--quiet"], check=True)
        (repository / "new.txt").touch()
        subprocess.run(
            [*git, "commit", "--quiet", "--allow-empty", "-m", "One"], check=True
        )
        assert "app: 1 changed files, 1 commits not pushed" in self.look(tmp_path)

    def test_many_loose_files_dont_stop_it(self, tmp_path: Path) -> None:
        (tmp_path / ".hidden").touch()
        for number in range(3000):
            (tmp_path / f"a-file-with-a-long-name-{number}").touch()
        found = self.look(tmp_path)
        assert found.count("a-file-with-a-long-name") == 20
        assert ".hidden" not in found
        assert "Claude conversations: 0" in found
