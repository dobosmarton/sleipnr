"""Tests from this Mac that a file account can't be used for anything else.

Only after they pass may the network rules let this Mac use it without asking you. Each
needs the server's own refusal. A connection that just fails proves nothing.
"""

import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lib.common import file_account
from lib.devices import Device
from lib.remote import (
    confirm_in_browser,
    known_hosts_of,
    send_to_server,
    ssh_command,
)

TRY_FOR_SECONDS: Final = 30
SAID_BY_A_SHELL: Final = "a shell is open"
# What the account says first. The Go code has it in internal/wire.
GREETING: Final = '{"sleipnr": "shared files"}'
# Something on the server itself that always listens: it looks up names there.
ON_THE_SERVER: Final = "127.0.0.53:53"


@dataclass(frozen=True, slots=True)
class Attempt:
    what: str
    options: tuple[str, ...]
    command: tuple[str, ...]
    is_refused: Callable[[str], bool]


ATTEMPTS: Final = (
    Attempt(
        "running a command",
        (),
        ("echo", SAID_BY_A_SHELL),
        lambda answer: GREETING in answer and SAID_BY_A_SHELL not in answer,
    ),
    Attempt(
        "opening a terminal",
        ("-tt",),
        ("echo", SAID_BY_A_SHELL),
        lambda answer: "opens no terminal" in answer and SAID_BY_A_SHELL not in answer,
    ),
    Attempt(
        "copying any file",
        ("-s",),
        ("sftp",),
        lambda answer: "sftp disabled" in answer,
    ),
    Attempt(
        "opening a tunnel",
        ("-W", ON_THE_SERVER),
        (),
        lambda answer: "administratively prohibited" in answer,
    ),
    Attempt(
        "opening a tunnel back to this Mac",
        ("-N", "-R", "0:127.0.0.1:9", "-o", "ExitOnForwardFailure=yes"),
        (),
        lambda answer: "remote port forwarding failed" in answer,
    ),
)


def possible_misuse(
    device: Device,
    project: str,
    sign_in: Callable[[str], None] = confirm_in_browser,
) -> list[str]:
    """What the server did not refuse."""
    with tempfile.TemporaryFile() as nothing:
        # Until the tests passed, Tailscale may want your confirmation here too.
        account = file_account(project)
        send_to_server(device, account, ["files"], nothing, lambda _: None, sign_in)
    with known_hosts_of(device) as known_hosts:
        return [
            attempt.what
            for attempt in ATTEMPTS
            if not attempt.is_refused(_try(device, known_hosts, project, attempt))
        ]


def _try(device: Device, known_hosts: Path, project: str, attempt: Attempt) -> str:
    account = file_account(project)
    ssh, *rest = ssh_command(device, known_hosts, attempt.command, account)
    if not attempt.command:
        rest.pop()  # a tunnel takes no command, not even an empty one
    try:
        done = subprocess.run(
            [ssh, *attempt.options, *rest],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=TRY_FOR_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ""
    return done.stdout.decode(errors="replace")
