"""Keeps every test away from the sign-ins on this Mac."""

import os
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from fakes import FakeApi, FakeGitHub
from lib import file_sync
from lib.go_programs import ROOT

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
    monkeypatch.setattr(file_sync, "PROGRAMS", programs)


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
