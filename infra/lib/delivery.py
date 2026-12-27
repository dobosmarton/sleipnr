"""Brings a project's code from this Mac to its account on the server."""

import tempfile
from typing import Final

from rich.filesize import decimal

from lib.common import InfraError
from lib.devices import online_server, read_tailnet
from lib.parcel import pack
from lib.progress import working
from lib.remote import send_to_server
from lib.server_config import Server, Source
from lib.servers import read_script
from lib.sources import folder_name

# Started by the account's own services, like everything that runs for a project.
IN_THE_ACCOUNT: Final = (
    *("systemd-run", "--user", "--quiet", "--collect", "--wait", "--pipe"),
    *("--expand-environment=no", "--property=UMask=0077"),
)


class DeliveryError(InfraError):
    pass


def deliver(server: Server, project: str, source: Source) -> None:
    device = online_server(read_tailnet(), server.name)
    name = folder_name(source)
    with tempfile.TemporaryFile() as parcel:
        with working(f"Packing {name}"):
            label = pack(source, parcel)
        unpack = ("bash", "-c", read_script("unpack.sh"), "unpack.sh")
        command = [*IN_THE_ACCOUNT, *unpack, *label.arguments()]
        with working(f"Sending {name} to {project}, {decimal(parcel.tell())}"):
            has_arrived = send_to_server(device, project, command, parcel)
    if not has_arrived:
        raise DeliveryError(f"{name} did not reach {project}. You can run it again.")
