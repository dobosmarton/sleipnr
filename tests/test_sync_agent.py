"""Offline tests of the background program that syncs shared files."""

import signal
import subprocess
from pathlib import Path

import pytest
from fakes import DEV1
from lib import common, launch_agent
from lib.common import wait_until
from lib.launch_agent import LaunchAgent
from lib.sync_agent import start_syncing, sync_agent


@pytest.fixture
def agents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[LaunchAgent]:
    """For two projects. Tailscale on this Mac isn't the real one, and it is off."""
    tailscale = tmp_path / "bin/tailscale"
    tailscale.parent.mkdir()
    tailscale.write_text(f"#!/bin/sh\ntouch '{tmp_path}/asked'\nexit 1\n")
    tailscale.chmod(0o755)
    monkeypatch.setattr("shutil.which", lambda _name: str(tailscale))
    config = tmp_path / "dev1.json"
    return [sync_agent(DEV1, project, config) for project in ("p1", "p2")]


def test_each_project_has_its_own_and_finds_tailscale(
    agents: list[LaunchAgent], tmp_path: Path
) -> None:
    one, two = agents
    assert one.label != two.label
    assert one.command[-3:] == ["watch", str((tmp_path / "dev1.json").resolve()), "p1"]
    assert one.environment["PATH"].startswith(f"{tmp_path}/bin:")


def test_the_program_is_there_when_macos_starts_it_and_ends_when_told(
    agents: list[LaunchAgent], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[subprocess.Popen[bytes]] = []
    one, _ = agents

    def launchctl(what: str, *_all: str) -> bool:
        if what == "bootstrap":
            started.append(
                subprocess.Popen(
                    one.command, env=dict(one.environment), stderr=subprocess.PIPE
                )
            )
        return True

    monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0.05)
    monkeypatch.setattr(launch_agent, "AGENTS", tmp_path / "agents")
    monkeypatch.setattr(launch_agent, "launchctl", launchctl)
    start_syncing(one)
    (process,) = started
    # macOS checks a new program before its first start, and that takes a while.
    wait_until("the program", (tmp_path / "asked").exists, minutes=0.5)
    process.send_signal(signal.SIGTERM)
    _, problems = process.communicate(timeout=10)
    assert (process.returncode, problems) == (0, b"")
