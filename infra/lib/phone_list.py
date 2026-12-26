"""The list of servers that the iPhone wakes. iCloud brings it from the Mac to the iPhone.

It holds each server's wake address and secret, which can only start that one server.
"""

from pathlib import Path
from typing import Final

from pydantic import BaseModel

from lib.common import InfraError, parse, write_private
from lib.wake_service import Access

FOLDER: Final = (
    Path.home() / "Library/Mobile Documents/iCloud~is~workflow~my~workflows/Documents"
)
FILE_NAME: Final = "sleipnr-servers.json"


class PhoneListError(InfraError):
    pass


class Entry(BaseModel):
    name: str
    address: str
    secret: str


class PhoneList(BaseModel):
    servers: list[Entry] = []


def _entry(name: str, access: Access) -> Entry:
    return Entry(name=name, address=access.address, secret=access.secret)


def read(folder: Path = FOLDER) -> PhoneList:
    path = folder / FILE_NAME
    return parse(PhoneList, path.read_text()) if path.exists() else PhoneList()


def holds(name: str, access: Access, folder: Path = FOLDER) -> bool:
    return _entry(name, access) in read(folder).servers


def _write(servers: list[Entry], folder: Path) -> None:
    if not folder.is_dir():
        raise PhoneListError(
            "iCloud has no folder for Shortcuts on this Mac. Turn on iCloud Drive, "
            "open the Shortcuts app once, and try again."
        )
    text = PhoneList(servers=servers).model_dump_json(indent=2)
    write_private(folder / FILE_NAME, text)


def save(name: str, access: Access, folder: Path = FOLDER) -> None:
    others = [server for server in read(folder).servers if server.name != name]
    _write([*others, _entry(name, access)], folder)


def remove(name: str, folder: Path = FOLDER) -> None:
    servers = read(folder).servers
    others = [server for server in servers if server.name != name]
    if others != servers:
        _write(others, folder)
