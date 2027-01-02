"""Keeps every test away from the sign-ins on this Mac."""

import os
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from fakes import FakeApi, FakeGitHub
from lib import mac_program
from lib.common import ConfigError
from lib.go_programs import ROOT

# What only reads and writes the folders of a test.
HARMLESS = {
    ("files", "once"),
    ("files", "compare"),
    ("files", "start-over"),
    ("files", "allow-full-keys"),
}
REFUSE = '#!/bin/bash\necho "a test asked the real $0: $*" >&2\nexit 1\n'


@pytest.fixture(scope="session")
def refusing(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Has a gh and a tailscale that do nothing. Most tests bring their own."""
    folder = tmp_path_factory.mktemp("refusing")
    for name in ("gh", "tailscale"):
        (folder / name).write_text(REFUSE)
        (folder / name).chmod(0o755)
    return folder


@pytest.fixture(autouse=True)
def no_real_sign_ins(refusing: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", f"{refusing}:{os.environ['PATH']}")
    # Apple's git asks the Keychain, because its system settings say so.
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # The real GitHub only answers to https and SSH, so no test can reach it.
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file:http:sleipnr")


@pytest.fixture(scope="session")
def programs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("programs")


@pytest.fixture(autouse=True)
def real_program_stays(programs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The background program on this Mac may be running from there."""
    monkeypatch.setattr(mac_program, "PROGRAMS", programs)


@pytest.fixture(autouse=True)
def this_mac_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    """The program uses the real Keychain and starts real programs in the background.

    It reads the config first, so a test without one can still see whether it knows a command.
    """
    run = mac_program.run

    def only_sync(*words: str) -> subprocess.CompletedProcess[str]:
        has_config = any(Path(word).is_file() for word in words)
        if has_config and words[:2] not in HARMLESS:
            raise ConfigError(f"a test asked for {' '.join(words[:2])} on this Mac")
        return run(*words)

    monkeypatch.setattr(mac_program, "run", only_sync)


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    """Stands in for the real one. Nobody is signed in yet."""
    fake = FakeGitHub.create(tmp_path / "gh")
    monkeypatch.setenv("PATH", f"{fake.folder}:{os.environ['PATH']}")
    return fake


@pytest.fixture
def api() -> Generator[FakeApi]:
    with FakeApi.serve() as fake:
        yield fake


@pytest.fixture(scope="session")
def go_program(tmp_path_factory: pytest.TempPathFactory) -> Path:
    program = tmp_path_factory.mktemp("go") / "sleipnr-server"
    build = ["go", "build", "-o", str(program), "./cmd/sleipnr-server"]
    subprocess.run(build, cwd=ROOT, check=True)
    return program
