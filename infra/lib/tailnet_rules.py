"""One client's tailnet: its config file, and the rules made from it."""

from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Annotated, Final, Literal, NotRequired, Self, TypedDict

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from lib.common import ProjectName, file_account, read_config

TAILSCALE_ADDRESSES: Final = IPv4Network("100.64.0.0/10")


# --- The config file ---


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


def load_config(path: Path) -> Config:
    return read_config(Config, path)


# --- The rules. The keys are Tailscale's own names. ---


class Grant(TypedDict):
    src: list[str]
    dst: list[str]
    ip: list[str]


class SshRule(TypedDict):
    # "check" wants your confirmation in the browser, every 12 hours. "accept" doesn't.
    action: Literal["check", "accept"]
    src: list[str]
    dst: list[str]
    users: list[str]


class AccessTest(TypedDict):
    src: str
    accept: NotRequired[list[str]]
    deny: NotRequired[list[str]]


class SshTest(TypedDict):
    src: str
    dst: list[str]
    accept: NotRequired[list[str]]
    check: list[str]
    deny: list[str]


class Policy(TypedDict):
    hosts: dict[str, str]
    tagOwners: dict[str, list[str]]
    grants: list[Grant]
    ssh: list[SshRule]
    tests: list[AccessTest]
    sshTests: list[SshTest]


class Settings(TypedDict):
    devicesApprovalOn: bool | None


WANTED_SETTINGS: Final[Settings] = {"devicesApprovalOn": True}


def closed_policy(config: Config) -> Policy:
    """Nothing may reach anything. The tag stays, because the key is tied to it."""
    return {
        "hosts": {},
        "tagOwners": {"tag:server": [config.login]},
        "grants": [],
        "ssh": [],
        "tests": [],
        "sshTests": [],
    }


def build_policy(config: Config) -> Policy:
    """Only what is listed here is allowed. Everything else in the tailnet is blocked."""
    tested = [file_account(name) for name in config.tested_file_accounts]
    untested = [
        file_account(name)
        for name in config.projects
        if name not in config.tested_file_accounts
    ]
    accounts = ["ubuntu", *config.projects, *untested]
    rex = {name: address for name, address in config.projects.items() if address}
    ports = {name: f"{name}:443" for name in rex}

    setup: Grant = {"src": ["mac"], "dst": ["tag:server"], "ip": ["tcp:22"]}
    daily_use: Grant = {"src": ["mac", "phone"], "dst": [*rex], "ip": ["tcp:443"]}

    server_test: AccessTest = {
        "src": "tag:server",
        "deny": ["mac:22", "phone:443", *ports.values()],
    }
    mac_test: AccessTest = {
        "src": "mac",
        "accept": ["tag:server:22", *ports.values()],
    }
    phone_test: AccessTest = {"src": "phone", "deny": ["tag:server:22"]}
    if rex:
        phone_test = {**phone_test, "accept": [*ports.values()]}
    project_tests: list[AccessTest] = [
        {
            "src": name,
            "deny": [
                "mac:22",
                "phone:443",
                "tag:server:22",
                *(port for other, port in ports.items() if other != name),
            ],
        }
        for name in rex
    ]

    confirmed: SshRule = {
        "action": "check",
        "src": [config.login],
        "dst": ["tag:server"],
        "users": accounts,
    }
    shared_files: SshRule = {**confirmed, "action": "accept", "users": tested}
    ssh_test: SshTest = {
        "src": config.login,
        "dst": ["tag:server"],
        "check": accounts,
        "deny": ["root"],
    }
    if tested:
        ssh_test = {**ssh_test, "accept": tested}

    return {
        "hosts": {"mac": config.mac, "phone": config.phone, **rex},
        "tagOwners": {"tag:server": [config.login]},
        "grants": [setup, daily_use] if rex else [setup],
        "ssh": [confirmed, shared_files] if tested else [confirmed],
        "tests": [
            server_test,
            *([mac_test] if rex else []),
            phone_test,
            *project_tests,
        ],
        "sshTests": [ssh_test],
    }
