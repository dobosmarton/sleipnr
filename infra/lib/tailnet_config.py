"""The config file about one client's tailnet.

The rules made from it are in internal/mac/tailnet/rules.go, and internal/mac/config/tailnet.go
reads the same file.
"""

from ipaddress import IPv4Address, IPv4Network
from typing import Annotated, Final, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from lib.common import ProjectName

TAILSCALE_ADDRESSES: Final = IPv4Network("100.64.0.0/10")


def _check_address(value: str) -> str:
    if IPv4Address(value) not in TAILSCALE_ADDRESSES:
        raise ValueError(f"{value} is not a Tailscale address")
    return value


def _check_address_or_empty(value: str) -> str:
    return _check_address(value) if value else value


type DeviceAddress = Annotated[str, AfterValidator(_check_address)]
type ProjectAddress = Annotated[str, AfterValidator(_check_address_or_empty)]


class Config(BaseModel):
    """One client's tailnet. A project's address is empty until its Rex device exists."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    keychain: str = Field(min_length=1)
    login: str = Field(min_length=1)
    mac: DeviceAddress
    phone: DeviceAddress
    projects: dict[ProjectName, ProjectAddress]
    # Projects whose file account passed the tests in door_test.py. Only then may this Mac
    # use it without your confirmation.
    tested_file_accounts: list[ProjectName] = []

    @model_validator(mode="after")
    def _addresses_differ(self) -> Self:
        used = [self.mac, self.phone, *filter(None, self.projects.values())]
        if len(set(used)) != len(used):
            raise ValueError("two devices have the same address")
        return self
