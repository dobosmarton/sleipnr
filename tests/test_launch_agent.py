"""Offline tests of programs in the background. macOS is never asked to start one."""

import plistlib
from collections.abc import Sequence
from pathlib import Path

import pytest
from lib import launch_agent
from lib.launch_agent import LaunchAgent

AGENT = LaunchAgent("sleipnr.test", ["/bin/echo", "hello"], "test.log")


@pytest.fixture(autouse=True)
def asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Sequence[str]]:
    asked: list[Sequence[str]] = []

    def launchctl(*arguments: str) -> bool:
        asked.append(arguments)
        return True

    monkeypatch.setattr(launch_agent, "AGENTS", tmp_path / "agents")
    monkeypatch.setattr(launch_agent, "launchctl", launchctl)
    return asked


def test_it_starts_with_the_mac_and_again_after_it_ends(
    asked: list[Sequence[str]],
) -> None:
    AGENT.install()
    settings = plistlib.loads(AGENT.file.read_bytes())
    assert settings["ProgramArguments"] == ["/bin/echo", "hello"]
    assert settings["RunAtLoad"] and settings["KeepAlive"]
    assert asked[-1][0] == "bootstrap"
    assert AGENT.is_installed()


def test_one_with_older_settings_does_not_count() -> None:
    AGENT.install()
    assert not LaunchAgent("sleipnr.test", ["/bin/other"], "test.log").is_installed()


def test_removing_leaves_nothing() -> None:
    AGENT.install()
    AGENT.remove()
    assert not AGENT.file.exists()
    assert not AGENT.is_installed()
    AGENT.remove()
