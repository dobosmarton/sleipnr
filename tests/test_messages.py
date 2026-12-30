"""Offline tests of what the two sides of the gatekeeper tell each other."""

import pytest
from gatekeeper.messages import GateError, refusal, result_in, success


def test_git_can_read_a_refusal() -> None:
    assert refusal("No.") == b"000cERR No.\n"


@pytest.mark.parametrize("reason", ["No.", "Not ERR here.", "Näher\nerklärt"])
def test_a_reason_arrives_as_it_was(reason: str) -> None:
    with pytest.raises(GateError) as found:
        result_in(refusal(reason))
    assert str(found.value) == reason


def test_a_long_reason_still_fits() -> None:
    message = refusal("x" * 100_000)
    assert int(message[:4], 16) == len(message) == 65520


def test_a_result_arrives_as_it_was() -> None:
    """Also if someone wrote a comment that looks like a refusal."""
    result: dict[str, object] = {"text": "0012ERR ä\n", "number": 7}
    assert result_in(success(result)) == result
    assert result_in(success({})) == {}


def test_silence_is_no_success() -> None:
    with pytest.raises(GateError, match="didn't answer"):
        result_in(b"")
