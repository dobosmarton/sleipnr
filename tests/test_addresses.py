"""Offline tests of the addresses that lead to the gatekeeper."""

import os
import subprocess
from pathlib import Path

import pytest
from gatekeeper.addresses import on_github, own_repository, rules_for


def as_git_sees_it(address: str, settings: Path) -> str:
    """Without "sleipnr::", as Git gives it to door.py."""
    done = subprocess.run(
        ["git", "ls-remote", "--get-url", address],
        env={**os.environ, "GIT_CONFIG_GLOBAL": str(settings)},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip().removeprefix("sleipnr::")


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    file = tmp_path / "settings"
    file.write_text(rules_for(["me/app", "me/app.js"]))
    return file


@pytest.mark.parametrize(
    "address",
    [
        "https://github.com/me/app.git",
        "https://github.com/me/app",
        "https://github.com/me/app/",
        "git@github.com:me/app.git",
        "ssh://git@github.com/me/app.git",
    ],
)
def test_every_address_of_an_own_repository(settings: Path, address: str) -> None:
    assert own_repository(as_git_sees_it(address, settings)) == "me/app"


def test_two_own_ones_with_the_same_start(settings: Path) -> None:
    seen = as_git_sees_it("https://github.com/me/app.js.git", settings)
    assert own_repository(seen) == "me/app.js"


@pytest.mark.parametrize("name", ["me/app-two.git", "me/application", "me/app/x"])
@pytest.mark.parametrize("start", ["https://github.com/", "git@github.com:"])
def test_others_that_only_start_the_same(settings: Path, start: str, name: str) -> None:
    seen = as_git_sees_it(start + name, settings)
    assert own_repository(seen) is None
    assert on_github(seen) == f"https://github.com/{name}"


def test_all_others_stay_as_they_are(settings: Path) -> None:
    address = "https://github.com/you/app.git"
    assert as_git_sees_it(address, settings) == address


def test_no_repository_means_no_rule() -> None:
    assert rules_for([]) == ""
