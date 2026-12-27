"""The Rex app on this Mac, and which apps are connected to a project's Rex."""

import subprocess
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, Field

from lib.common import InfraError, parse

APP: Final = Path("/Applications/Rex.app")
COMMAND: Final = APP / "Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"
REFUSAL: Final = "not accepting actions"
# Rex can open this window for a script, but takes no address from it. It closes the
# window when another app comes to the front, so this opens it again each time you
# return to Rex.
KEEP_ADD_HOST_OPEN: Final = """
tell application "Rex" to activate
set wasInFront to false
repeat
    set isInFront to false
    if application "Rex" is running then
        tell application "Rex" to set isInFront to frontmost
    end if
    if isInFront and not wasInFront then
        tell application "Rex" to perform "client.host.add"
    end if
    set wasInFront to isInFront
    delay 0.5
end repeat
"""


class RexError(InfraError):
    pass


type Platform = Literal["ios", "macos"]


class HostRecord(BaseModel):
    label: str
    endpoints: list[str] = []


class ListedHost(BaseModel):
    host: HostRecord


class Hosts(BaseModel):
    hosts: list[ListedHost]


class ClientInfo(BaseModel):
    kind: str = ""
    platform: str = ""


class Client(BaseModel):
    id: str = Field(alias="client_id")
    state: str = Field(alias="connection_state", default="")
    info: ClientInfo = ClientInfo()


class Clients(BaseModel):
    clients: list[Client]


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(COMMAND), *arguments], capture_output=True, text=True, check=False
    )


def _rex(*arguments: str) -> str:
    done = _run(*arguments)
    if done.returncode:
        raise RexError(f"Rex did not answer: {done.stderr.strip()}")
    return done.stdout


# --- The hosts that the command line knows ---


def _hosts(address: str) -> list[HostRecord]:
    """What you add in the app shows up here, but nothing goes from here to the app."""
    listed = parse(Hosts, _rex("hosts", "--json")).hosts
    return [entry.host for entry in listed if address in entry.host.endpoints]


def knows_host(address: str) -> bool:
    return bool(_hosts(address))


def forget_host(address: str) -> None:
    for host in _hosts(address):
        _rex("hosts", "remove", host.label)


@contextmanager
def add_host_window() -> Generator[None]:
    """Keep the app's Add Remote Host window at hand until the end of the block.

    The first time, macOS asks whether your terminal may control Rex. If it may not, no
    window opens and you add the host by hand.
    """
    script = subprocess.Popen(
        ["osascript", "-e", KEEP_ADD_HOST_OPEN],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield
    finally:
        script.terminate()
        script.wait()


# --- The connected apps ---


def answers(address: str) -> bool:
    """Whether the project's Rex can be reached. After a start, it needs a moment."""
    return _run(*_server(address), "client", "list", "--json").returncode == 0


def _connected_apps(platform: Platform, server: Sequence[str]) -> list[Client]:
    clients = parse(Clients, _rex(*server, "client", "list", "--json")).clients
    return [
        client
        for client in clients
        if client.info.kind == "app"
        and client.info.platform == platform
        and client.state == "connected"
    ]


def is_connected(platform: Platform, address: str | None = None) -> bool:
    """To the project's Rex at this address, or to the one on this Mac."""
    return bool(_connected_apps(platform, _server(address)))


def _server(address: str | None) -> tuple[str, ...]:
    return ("-S", address) if address else ()


def refuses_actions(platform: Platform, address: str | None = None) -> bool:
    """Whether Remote Control is off, which Rex tells nobody. So this tries an action.

    If an app does accept it, it scrolls by no lines at all. An app that isn't connected
    can't be tried, and that is no proof.
    """
    server = _server(address)
    tries = [
        _run(*server, "-C", client.id, "do", "client.scroll.lines", "count=0")
        for client in _connected_apps(platform, server)
    ]
    return bool(tries) and all(REFUSAL in tried.stderr for tried in tries)


def show_pairing_code(address: str) -> None:
    """Rex draws a QR code. It holds only the address, no secret."""
    command = [str(COMMAND), "-S", address, "server", "tailscale", "pair"]
    if subprocess.run(command, check=False).returncode:
        raise RexError("Rex could not show its QR code.")
