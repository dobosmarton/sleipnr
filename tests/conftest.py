"""Keeps every test away from the sign-ins on this Mac."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from fakes import FakeApi, FakeGitHub

REFUSE = '#!/bin/bash\necho "a test asked the real gh: $*" >&2\nexit 1\n'


@pytest.fixture(scope="session")
def no_gh(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("no-gh")
    (folder / "gh").write_text(REFUSE)
    (folder / "gh").chmod(0o755)
    return folder


@pytest.fixture(autouse=True)
def no_real_sign_ins(no_gh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", f"{no_gh}:{os.environ['PATH']}")
    # Apple's git asks the Keychain, because its system settings say so.
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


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
