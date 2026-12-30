"""What both sides of the gatekeeper say to each other, so that they always agree on it.

A connection starts with one line that says what the project wants: a service of Git, or
one of the wishes here. After a service, Git itself talks.
"""

import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Final

from lib.json_shapes import as_object


class Wish(StrEnum):
    """Agents know these as the names of their tools."""

    CONFIRM_PUSH = "confirm_push"
    LIST_PULL_REQUESTS = "list_pull_requests"
    READ_PULL_REQUEST = "read_pull_request"
    OPEN_PULL_REQUEST = "open_pull_request"
    CHANGE_PULL_REQUEST = "change_pull_request"
    COMMENT_ON_PULL_REQUEST = "comment_on_pull_request"


class GateError(Exception):
    """The gatekeeper says no. The agent sees the reason, so it never contains a key."""


class KeyRefusedError(GateError):
    """Limited keys expire, so this happens to everyone at some point."""

    def __init__(self) -> None:
        super().__init__(
            "GitHub doesn't accept the key for this repository any more. The person you "
            "work for has to replace it."
        )


# Git's own form for an error: four digits for the length, then this and the reason.
ERROR: Final = b"ERR "
LENGTH_DIGITS: Final = 4
MOST_BYTES: Final = 65516


def refusal(reason: str) -> bytes:
    """Git can read this too, and shows it to the agent."""
    text = (ERROR + reason.encode(errors="replace"))[: MOST_BYTES - 1] + b"\n"
    return f"{len(text) + LENGTH_DIGITS:04x}".encode() + text


def success(result: Mapping[str, object]) -> bytes:
    return json.dumps(result).encode() + b"\n"


def result_in(answer: bytes) -> dict[str, object]:
    """Raises an error with the reason if the gatekeeper said no."""
    if answer[LENGTH_DIGITS:].startswith(ERROR):
        reason = answer[LENGTH_DIGITS:].removeprefix(ERROR)
        raise GateError(reason.decode(errors="replace").strip())
    if not answer:
        raise GateError("The gatekeeper didn't answer.")
    return as_object(json.loads(answer))
