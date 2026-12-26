"""The devices on the tailnet, as this Mac sees them."""

import re
import socket
import subprocess
from typing import Final

from pydantic import BaseModel, Field

from lib.common import InfraError, parse

SERVER_TAG: Final = "tag:server"
MACHINES: Final = "https://login.tailscale.com/admin/machines"
SIGN_IN_LINK: Final = re.compile(r"https://login\.tailscale\.com/a/[A-Za-z0-9]+")


class DeviceError(InfraError):
    pass


class Device(BaseModel):
    dns_name: str = Field(alias="DNSName")
    addresses: list[str] = Field(alias="TailscaleIPs")
    online: bool = Field(alias="Online")
    owner: int = Field(alias="UserID")
    tags: list[str] = Field(alias="Tags", default=[])
    host_keys: list[str] = Field(alias="sshHostKeys", default=[])

    @property
    def name(self) -> str:
        return self.dns_name.split(".")[0]

    @property
    def address(self) -> str:
        return self.addresses[0]


class Tailnet(BaseModel):
    this_mac: Device = Field(alias="Self")
    others: dict[str, Device] | None = Field(alias="Peer", default=None)


def read_tailnet() -> Tailnet:
    done = subprocess.run(
        ["tailscale", "status", "--json"], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise DeviceError("Tailscale is not running on this Mac.")
    return parse(Tailnet, done.stdout)


def find_device(tailnet: Tailnet, name: str) -> Device | None:
    devices = (tailnet.others or {}).values()
    return next((device for device in devices if device.name == name), None)


def find_server(tailnet: Tailnet, name: str) -> Device | None:
    """The device must have the server's tag: the access rules apply to the tag."""
    device = find_device(tailnet, name)
    if device and SERVER_TAG not in device.tags:
        raise DeviceError(f"{name} does not have the tag {SERVER_TAG}. Do not use it.")
    return device


def find_project(tailnet: Tailnet, name: str) -> Device | None:
    """The device must be yours: Rex lets in its owner, and nobody else."""
    device = find_device(tailnet, name)
    if device and (device.tags or device.owner != tailnet.this_mac.owner):
        raise DeviceError(f"{name} does not belong to you. Remove it on {MACHINES}")
    return device


def online_server(tailnet: Tailnet, name: str) -> Device:
    device = find_server(tailnet, name)
    if device is None:
        raise DeviceError(f"{name} is not on the tailnet. Run join first.")
    if not device.online:
        raise DeviceError(f"{name} is paused or offline. Run start first.")
    return device


def open_link(link: str) -> None:
    """Open a sign-in link without printing it: whoever has it could use it."""
    subprocess.run(["open", link], check=True)


def is_open(address: str, port: int) -> bool:
    try:
        with socket.create_connection((address, port), timeout=5):
            return True
    except OSError:
        return False
