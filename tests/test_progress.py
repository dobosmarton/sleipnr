"""Offline tests of the line that shows how long something takes."""

import io

import pytest
from lib import progress
from lib.progress import working, your_turn
from rich.console import Console

CLEAR_LINE = "\x1b[2K"


def test_without_a_terminal_it_is_one_ordinary_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with working("AWS is setting up dev1"):
        print("a result")
    assert capsys.readouterr().out == "AWS is setting up dev1 ...\na result\n"


def test_in_a_terminal_it_counts_and_goes_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shown = io.StringIO()
    monkeypatch.setattr(progress, "CONSOLE", Console(file=shown, force_terminal=True))
    with working("AWS is setting up [dev1]"):
        pass
    assert "AWS is setting up [dev1]" in shown.getvalue()
    assert "0:00:0" in shown.getvalue()
    assert shown.getvalue().endswith(CLEAR_LINE)


def test_it_goes_away_after_an_error_too(monkeypatch: pytest.MonkeyPatch) -> None:
    shown = io.StringIO()
    monkeypatch.setattr(progress, "CONSOLE", Console(file=shown, force_terminal=True))
    with pytest.raises(KeyboardInterrupt), working("Waiting"):
        raise KeyboardInterrupt
    assert shown.getvalue().endswith(CLEAR_LINE)


def test_your_turn_has_a_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    shown = io.StringIO()
    console = Console(file=shown, force_terminal=True, color_system=None, width=200)
    monkeypatch.setattr(progress, "CONSOLE", console)
    your_turn("Sign in [on the page].")
    top, middle, bottom = shown.getvalue().splitlines()
    assert "Your turn" in top
    assert "Sign in [on the page]." in middle
    assert {len(top), len(middle), len(bottom)} == {progress.PANEL_WIDTH}


def test_without_a_terminal_your_turn_is_an_ordinary_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    your_turn("Sign in.")
    assert capsys.readouterr().out == "Your turn: Sign in.\n"
