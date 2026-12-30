"""The project's side: brings its Git and the wishes of its agent to the gatekeeper.

Git runs it as git-remote-sleipnr for the project's own repositories on GitHub, because of
the rules in addresses.py. It has no rights and knows no key.
"""

import getpass
import json
import os
import socket
import sys
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from threading import Thread
from typing import Final, Never

from gatekeeper.addresses import on_github, own_repository
from gatekeeper.messages import GateError, Wish, result_in

CHUNK_BYTES: Final = 64 * 1024
# Tests put another place here. It gives no rights, because the gatekeeper has the rules.
PLACE: Final = "SLEIPNR_GATE"
UNREACHABLE: Final = "The gatekeeper can't be reached: {}"


@contextmanager
def connect(request: Mapping[str, object]) -> Generator[socket.socket]:
    place = os.environ.get(PLACE, f"/run/sleipnr-github/{getpass.getuser()}/gate")
    with socket.socket(socket.AF_UNIX) as gate:
        gate.connect(place)
        gate.sendall(json.dumps(request).encode() + b"\n")
        yield gate


def ask(wish: Wish, details: Mapping[str, object]) -> dict[str, object]:
    """What the gatekeeper answers. If it says no, an error with the reason."""
    try:
        with connect({**details, "do": wish}) as gate, gate.makefile("rb") as answers:
            answer = answers.read()
    except OSError as problem:
        raise GateError(UNREACHABLE.format(problem)) from problem
    return result_in(answer)


def bring_git(repository: str) -> None:
    """Git first asks what this can do, and then for a connection to one service."""
    # Without a buffer, because what follows these lines is for the gatekeeper.
    with open(sys.stdin.fileno(), "rb", buffering=0, closefd=False) as wishes:
        while words := wishes.readline().decode().split():
            if words[0] == "capabilities":
                _tell_git("connect\n\n")
            elif words[0] == "connect":
                _pass_on_everything({"do": words[1], "repository": repository})
                return


def _pass_on_everything(request: Mapping[str, object]) -> None:
    with connect(request) as gate:
        _tell_git("\n")  # means: connected
        Thread(target=_pass_on_requests, args=(gate,), daemon=True).start()
        _pass_on_answers(gate)


def _tell_git(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def _pass_on_requests(gate: socket.socket) -> None:
    while chunk := os.read(sys.stdin.fileno(), CHUNK_BYTES):
        gate.sendall(chunk)
    gate.shutdown(socket.SHUT_WR)


def _pass_on_answers(gate: socket.socket) -> None:
    while chunk := gate.recv(CHUNK_BYTES):
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()


def _leave_to_git(remote: str, address: str) -> Never:
    """As if there was no rule: Git reads it from GitHub itself, without a key."""
    os.execvp("git", ["git", "remote-https", remote, address])


def main() -> int:
    remote, address = sys.argv[1:]
    repository = own_repository(address)
    if repository is None:
        _leave_to_git(remote, on_github(address))
    try:
        bring_git(repository)
    except OSError as problem:
        print(UNREACHABLE.format(problem), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    # Without waiting for the thread: Git may keep its end open with nothing more to say.
    os._exit(main())
