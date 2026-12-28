"""Offline tests of when a terminal is private enough for a sign-in link."""

import sys

import pytest
from lib.terminal import KEEPS_OUTPUT, is_only_for_you, recorded_by


@pytest.fixture(autouse=True)
def own_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A normal window, also when a coding agent runs these tests."""
    for variable in KEEPS_OUTPUT:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)


def test_a_normal_window_is_only_for_you() -> None:
    assert recorded_by() is None
    assert is_only_for_you()


@pytest.mark.parametrize(("variable", "program"), KEEPS_OUTPUT.items())
def test_a_program_that_keeps_its_output_is_not(
    monkeypatch: pytest.MonkeyPatch, variable: str, program: str
) -> None:
    monkeypatch.setenv(variable, "1")
    assert recorded_by() == program
    assert not is_only_for_you()


def test_a_file_or_a_pipe_is_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert not is_only_for_you()
