"""Brings a project's code from this Mac to its account on the server."""

import tempfile
from typing import Final

from rich.filesize import decimal

from lib.common import InfraError
from lib.devices import online_server, read_tailnet
from lib.parcel import pack
from lib.progress import working
from lib.remote import send_to_server
from lib.server_config import GitHubAccount, Server, Source
from lib.servers import read_script
from lib.sources import folder_name

# Started by the account's own services, like everything that runs for a project.
IN_THE_ACCOUNT: Final = (
    *("systemd-run", "--user", "--quiet", "--collect", "--wait", "--pipe"),
    *("--expand-environment=no", "--property=UMask=0077"),
)
SET_AUTHOR: Final = (
    'cd ~/work/"$1" && git config user.name "$2" && git config user.email "$3"'
)


class DeliveryError(InfraError):
    pass


def deliver(server: Server, project: str, source: Source) -> None:
    device = online_server(read_tailnet(), server.name)
    name = folder_name(source)
    with tempfile.TemporaryFile() as parcel:
        with working(f"Packing {name}"):
            label = pack(source, server.account_of(project), parcel)
        unpack = ("bash", "-c", read_script("unpack.sh"), "unpack.sh")
        command = [*IN_THE_ACCOUNT, *unpack, *label.arguments()]
        with working(f"Sending {name} to {project}, {decimal(parcel.tell())}"):
            has_arrived = send_to_server(device, project, command, parcel)
    if not has_arrived:
        raise DeliveryError(f"{name} did not reach {project}. You can run it again.")


def set_author(
    server: Server, project: str, source: Source, account: GitHubAccount
) -> None:
    """For code that is there already. What is committed keeps its author."""
    device = online_server(read_tailnet(), server.name)
    name = folder_name(source)
    script = ("bash", "-c", SET_AUTHOR, "author", name, account.name, account.email)
    with tempfile.TemporaryFile() as nothing:
        is_done = send_to_server(device, project, [*IN_THE_ACCOUNT, *script], nothing)
    if not is_done:
        raise DeliveryError(f"{name} in {project} still has the old author.")
