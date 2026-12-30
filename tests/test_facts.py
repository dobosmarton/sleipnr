"""Offline tests of what the server says about itself, with the script that says it."""

import subprocess
from pathlib import Path

import pytest
from fakes import CLIENT, INFRA, Repository
from lib.delivery import SET_AUTHOR
from lib.facts import Facts

LOOK = INFRA / "scripts/look.sh"
# A Mac has no such commands. On the server, they come with Ubuntu.
FROM_UBUNTU = """
timeout() { shift; "$@"; }
sha256sum() { shasum -a 256; }
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """Of a project, with one repository in it that commits as somebody else."""
    Repository.create(tmp_path / "work/app")
    return tmp_path


def facts_about(home: Path) -> Facts:
    script = LOOK.read_text()
    start = script.index("author_of() {")
    function = script[start : script.index("\n}\n", start) + 3]
    config = home / "work/app/.git/config"
    command = f"{FROM_UBUNTU}{function}author_of '{config}'"
    said = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", command],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return Facts(frozenset({f"author p1/app {said}".strip()}))


def test_the_server_and_the_mac_agree_on_who_commits(home: Path) -> None:
    assert facts_about(home).has_other_author("p1", "app", CLIENT)
    subprocess.run(
        ["bash", "-c", SET_AUTHOR, "author", "app", CLIENT.name, CLIENT.email],
        check=True,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )
    assert not facts_about(home).has_other_author("p1", "app", CLIENT)


def test_settings_that_are_broken_count_as_somebody_else(home: Path) -> None:
    (home / "work/app/.git/config").write_text("not a setting [")
    assert facts_about(home).has_other_author("p1", "app", CLIENT)


def test_a_folder_without_git_has_nobody_who_commits() -> None:
    facts = Facts(frozenset({"code p1/app", "author p1/app-2 0000"}))
    assert not facts.has_other_author("p1", "app", CLIENT)
