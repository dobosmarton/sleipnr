"""Offline tests of how a sign-in page opens, and who gets to see its link."""

import pytest
from fakes import LINK
from lib import sign_in


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the frame says. No page opens."""
    told: list[str] = []
    monkeypatch.setattr(sign_in, "open_link", lambda _link: None)
    monkeypatch.setattr(sign_in, "your_turn", told.append)
    return told


def test_your_own_terminal_shows_the_link_on_a_line_of_its_own(
    told: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sign_in, "is_only_for_you", lambda: True)
    sign_in.open_sign_in_page(LINK, "Click Connect.")
    assert told[0].startswith("Click Connect.")
    assert told[0].splitlines()[-1].strip() == LINK


def test_output_that_is_kept_names_another_way_back(
    told: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sign_in, "is_only_for_you", lambda: False)
    sign_in.open_sign_in_page(LINK, "Click Connect.")
    assert LINK not in told[0]
    assert "run the same command again" in told[0]
