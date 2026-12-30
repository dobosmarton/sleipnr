"""Offline tests of what the two sides of the gatekeeper tell each other."""

import pytest
from gatekeeper.messages import TAKEN, reason_in, refusal


def test_git_can_read_a_refusal() -> None:
    assert refusal("No.") == b"000cERR No.\n"


@pytest.mark.parametrize("reason", ["No.", "Not ERR here.", "Näher\nerklärt"])
def test_a_reason_arrives_as_it_was(reason: str) -> None:
    assert reason_in(refusal(reason)) == reason


def test_a_long_reason_still_fits() -> None:
    message = refusal("x" * 100_000)
    assert int(message[:4], 16) == len(message) == 65520


def test_only_a_clear_yes_counts_as_taken() -> None:
    assert reason_in(TAKEN) is None
    assert reason_in(b"") == "The gatekeeper didn't answer."
