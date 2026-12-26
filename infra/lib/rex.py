"""The Rex app on this Mac, and which apps are connected to a project's Rex."""

import subprocess
from pathlib import Path
from typing import Final

from pydantic import BaseModel

from lib.common import InfraError, parse

APP: Final = Path("/Applications/Rex.app")
COMMAND: Final = APP / "Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"


class RexError(InfraError):
    pass


class HostRecord(BaseModel):
    endpoints: list[str] = []


class ListedHost(BaseModel):
    host: HostRecord


class Hosts(BaseModel):
    hosts: list[ListedHost]


class ClientInfo(BaseModel):
    kind: str = ""
    platform: str = ""


class Client(BaseModel):
    info: ClientInfo


class Clients(BaseModel):
    clients: list[Client]


def _rex(*arguments: str) -> str:
    done = subprocess.run(
        [str(COMMAND), *arguments], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise RexError(f"Rex did not answer: {done.stderr.strip()}")
    return done.stdout


def knows_host(address: str) -> bool:
    """Hosts that you add in the app show up in this list too."""
    listed = parse(Hosts, _rex("hosts", "--json")).hosts
    return any(address in entry.host.endpoints for entry in listed)


def phone_is_connected(address: str) -> bool:
    clients = parse(Clients, _rex("-S", address, "client", "list", "--json")).clients
    return any(
        client.info.kind == "app" and client.info.platform == "ios"
        for client in clients
    )


def show_pairing_code(address: str) -> None:
    """Rex draws a QR code. It holds only the address, no secret."""
    command = [str(COMMAND), "-S", address, "server", "tailscale", "pair"]
    if subprocess.run(command, check=False).returncode:
        raise RexError("Rex could not show its QR code.")
