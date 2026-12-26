"""Offline tests of the wizard's command."""

import subprocess

import pytest
import wizard
from fakes import INFRA, FakeScreen
from lib.common import ConfigError


@pytest.mark.parametrize(
    ("known", "given", "picked"),
    [
        ([], [], "dev1"),
        (["dev3"], [], "dev3"),
        (["dev1", "dev2"], [], "dev1"),
        (["dev1"], ["dev2"], "dev2"),
    ],
    ids=["first server", "the only one", "asks which", "named"],
)
def test_which_server_is_meant(
    monkeypatch: pytest.MonkeyPatch, known: list[str], given: list[str], picked: str
) -> None:
    monkeypatch.setattr(wizard, "known_servers", lambda: known)
    assert wizard.pick_server(FakeScreen(), given) == picked


@pytest.mark.parametrize("arguments", [[], ["other"], ["setup", "a", "b"]])
def test_anything_else_shows_how_to_use_it(arguments: list[str]) -> None:
    with pytest.raises(ConfigError, match=r"\./sleipnr setup"):
        wizard.run(arguments)


def test_the_launcher_starts_the_wizard() -> None:
    done = subprocess.run(
        [INFRA.parent / "sleipnr"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 1
    assert "./sleipnr status" in done.stderr
