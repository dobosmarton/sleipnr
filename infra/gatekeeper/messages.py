"""The words that both sides of the gatekeeper use, so that they always agree on them."""

from typing import Final

# The first line of a connection says one of these, or a service of Git.
YES: Final = "yes"
TAKEN: Final = b"{}\n"
# The agent reads this name in a refusal, and then calls the tool.
CONFIRM_TOOL: Final = "confirm_push"

# Git's own form for an error: four digits for the length, then this and the reason.
ERROR: Final = b"ERR "
LENGTH_DIGITS: Final = 4
MOST_BYTES: Final = 65516


def refusal(reason: str) -> bytes:
    """Git shows the reason to the agent as an error from the other side."""
    text = (ERROR + reason.encode(errors="replace"))[: MOST_BYTES - 1] + b"\n"
    return f"{len(text) + LENGTH_DIGITS:04x}".encode() + text


def reason_in(answer: bytes) -> str | None:
    """Why the gatekeeper didn't take a yes. None if it did."""
    if answer == TAKEN:
        return None
    reason = answer[LENGTH_DIGITS:].removeprefix(ERROR).decode(errors="replace")
    return reason.strip() or "The gatekeeper didn't answer."
