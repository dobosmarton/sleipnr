"""Keep one client's Tailscale access rules and device approval in code.

  uv run infra/tailnet.py show  private/tailnet.json   print the rules; no network, no key
  uv run infra/tailnet.py plan  private/tailnet.json   compare with Tailscale; changes nothing
  uv run infra/tailnet.py apply private/tailnet.json   make Tailscale match

The config holds real addresses, so it stays in private/. See tailnet.example.json.
The key is an OAuth client in the macOS Keychain, never in a file or a variable.
"""

import difflib
import http.client
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Annotated, Final, Literal, NotRequired, Self, TypedDict
from urllib.parse import urlencode

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)

HOST: Final = "api.tailscale.com"
SECURITY: Final = "/usr/bin/security"
TAILSCALE_ADDRESSES: Final = IPv4Network("100.64.0.0/10")


# --- Errors ---


class TailnetError(Exception):
    """Something the person running the script has to act on."""


class ConfigError(TailnetError):
    pass


class KeychainError(TailnetError):
    pass


class ApiError(TailnetError):
    pass


# --- The config file ---


def _check_address(value: str) -> str:
    if IPv4Address(value) not in TAILSCALE_ADDRESSES:
        raise ValueError(f"{value} is not a Tailscale address")
    return value


def _check_address_or_empty(value: str) -> str:
    return _check_address(value) if value else value


type DeviceAddress = Annotated[str, AfterValidator(_check_address)]
type ProjectAddress = Annotated[str, AfterValidator(_check_address_or_empty)]
type ProjectName = Annotated[str, Field(pattern=r"^p[1-9][0-9]*$")]


class Config(BaseModel):
    """One client's tailnet. A project's address is empty until its Rex device exists."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    keychain: str = Field(min_length=1)
    login: str = Field(min_length=1)
    mac: DeviceAddress
    phone: DeviceAddress
    projects: dict[ProjectName, ProjectAddress]

    @model_validator(mode="after")
    def _addresses_differ(self) -> Self:
        used = [self.mac, self.phone, *filter(None, self.projects.values())]
        if len(set(used)) != len(used):
            raise ValueError("two devices have the same address")
        return self


def load_config(path: Path) -> Config:
    try:
        return Config.model_validate_json(path.read_bytes())
    except OSError as error:
        raise ConfigError(f"Cannot read {path}: {error.strerror}") from error
    except ValidationError as error:
        problems = [
            f"  {'.'.join(map(str, problem['loc'])) or 'file'}: {problem['msg']}"
            for problem in error.errors()
        ]
        raise ConfigError("\n".join([f"{path} is not valid:", *problems])) from error


# --- The rules. The keys are Tailscale's own names. ---


class Grant(TypedDict):
    src: list[str]
    dst: list[str]
    ip: list[str]


class SshRule(TypedDict):
    action: Literal["check"]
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


def build_policy(config: Config) -> Policy:
    """Only what is listed here is allowed. Everything else in the tailnet is blocked."""
    accounts = ["ubuntu", *config.projects]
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

    return {
        "hosts": {"mac": config.mac, "phone": config.phone, **rex},
        "tagOwners": {"tag:server": [config.login]},
        "grants": [setup, daily_use] if rex else [setup],
        "ssh": [
            {
                "action": "check",
                "src": [config.login],
                "dst": ["tag:server"],
                "users": accounts,
            }
        ],
        "tests": [
            server_test,
            *([mac_test] if rex else []),
            phone_test,
            *project_tests,
        ],
        "sshTests": [
            {
                "src": config.login,
                "dst": ["tag:server"],
                "check": accounts,
                "deny": ["root"],
            }
        ],
    }


# --- Tailscale's API ---


@dataclass(frozen=True, slots=True)
class Request:
    method: Literal["GET", "POST", "PATCH"]
    path: str
    headers: dict[str, str] = field(repr=False)
    body: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Response:
    status: int
    text: str = field(repr=False)
    etag: str | None = None


type Send = Callable[[Request], Response]


class TokenReply(BaseModel):
    access_token: SecretStr


class SettingsReply(BaseModel):
    devices_approval_on: bool | None = Field(alias="devicesApprovalOn")


@dataclass(frozen=True, slots=True)
class State:
    """What Tailscale has now. The version (ETag) guards against overwriting others."""

    policy: object
    settings: Settings
    etag: str | None


def send_https(request: Request) -> Response:
    """Send one request. Redirects are not followed, so the key only goes to HOST."""
    with closing(http.client.HTTPSConnection(HOST, timeout=30)) as connection:
        try:
            connection.request(
                request.method, request.path, request.body, request.headers
            )
            reply = connection.getresponse()
            text = reply.read().decode(errors="replace")
        except (OSError, http.client.HTTPException) as error:
            raise ApiError(f"Cannot reach {HOST}: {error}") from error
        return Response(reply.status, text, reply.getheader("ETag"))


def _accepted(request: Request, response: Response) -> Response:
    if response.status == http.client.PRECONDITION_FAILED:
        raise ApiError("The rules changed since they were read. Run plan again.")
    if response.status != http.client.OK:
        raise ApiError(
            f"Tailscale refused {request.method} {request.path} "
            f"({response.status}): {response.text}"
        )
    return response


def _parse[T: BaseModel](model: type[T], response: Response) -> T:
    try:
        return model.model_validate_json(response.text)
    except ValidationError:
        # The answer may hold the token, so it must not reach the message or the trace.
        raise ApiError(f"Tailscale sent an unreadable {model.__name__}.") from None


def _parse_json(response: Response) -> object:
    try:
        parsed: object = json.loads(response.text) if response.text.strip() else None
    except json.JSONDecodeError as error:
        raise ApiError(f"Tailscale sent something that is not JSON: {error}") from error
    return parsed


@dataclass(frozen=True, slots=True)
class Tailnet:
    send: Send
    token: SecretStr

    def read(self) -> State:
        policy = self._call("GET", "acl")
        settings = _parse(SettingsReply, self._call("GET", "settings"))
        return State(
            policy=_parse_json(policy),
            settings={"devicesApprovalOn": settings.devices_approval_on},
            etag=policy.etag,
        )

    def check(self, policy: Policy) -> None:
        """Let Tailscale run the rules' own tests. An empty answer means they passed."""
        response = self._call("POST", "acl/validate", policy)
        if _parse_json(response):
            raise ApiError(
                f"Tailscale's check of the new rules failed:\n{response.text}"
            )

    def write_settings(self, settings: Settings) -> None:
        self._call("PATCH", "settings", settings)

    def write_policy(self, policy: Policy, etag: str) -> None:
        self._call("POST", "acl", policy, {"If-Match": etag})

    def _call(
        self,
        method: Literal["GET", "POST", "PATCH"],
        resource: str,
        body: Policy | Settings | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Response:
        request = Request(
            method=method,
            path=f"/api/v2/tailnet/-/{resource}",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {self.token.get_secret_value()}",
                **({"Content-Type": "application/json"} if body else {}),
                **(extra_headers or {}),
            },
            body=json.dumps(body) if body else None,
        )
        return _accepted(request, self.send(request))


def _read_keychain(service: str, *options: str) -> str:
    found = subprocess.run(
        [SECURITY, "find-generic-password", "-s", service, *options],
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode:
        raise KeychainError(
            f"The Keychain gave no key named {service}. See step 2 of the runbook."
        )
    return found.stdout


def connect(service: str, send: Send = send_https) -> Tailnet:
    """macOS asks before it hands over the key. The token it buys lasts one hour."""
    client_id = re.search(r'"acct"<blob>="([^"]+)"', _read_keychain(service))
    if client_id is None:
        raise KeychainError(f"The key named {service} has no client ID.")
    secret = SecretStr(_read_keychain(service, "-w").strip())
    request = Request(
        method="POST",
        path="/api/v2/oauth/token",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=urlencode(
            {"client_id": client_id[1], "client_secret": secret.get_secret_value()}
        ),
    )
    reply = _accepted(request, send(request))
    return Tailnet(send, _parse(TokenReply, reply).access_token)


# --- Commands ---


@dataclass(frozen=True, slots=True)
class Plan:
    policy: Policy
    changes: tuple[str, ...]
    etag: str | None


def differences(current: object, wanted: object) -> tuple[str, ...]:
    before, after = (
        json.dumps(value, indent=2, sort_keys=True).splitlines()
        for value in (current, wanted)
    )
    return tuple(
        difflib.unified_diff(before, after, "Tailscale now", "in code", lineterm="")
    )


def make_plan(tailnet: Tailnet, policy: Policy) -> Plan:
    state = tailnet.read()
    tailnet.check(policy)
    changes = (
        *differences(state.policy, policy),
        *differences(state.settings, WANTED_SETTINGS),
    )
    return Plan(policy, changes, state.etag)


def apply_plan(tailnet: Tailnet, plan: Plan) -> None:
    if plan.etag is None:
        raise ApiError("Tailscale sent no version for its rules. Nothing was changed.")
    # Approval first: if the second call fails, the tailnet is stricter and not more open.
    tailnet.write_settings(WANTED_SETTINGS)
    tailnet.write_policy(plan.policy, plan.etag)
    left = make_plan(tailnet, plan.policy).changes
    if left:
        raise ApiError("\n".join(["Applied, but Tailscale still differs:", *left]))


def _show_plan(plan: Plan) -> None:
    print("\n".join(plan.changes) or "Tailscale already matches the code.")


def run(arguments: Sequence[str]) -> None:
    match arguments:
        case ["show", path]:
            print(json.dumps(build_policy(load_config(Path(path))), indent=2))
        case ["plan", path]:
            config = load_config(Path(path))
            _show_plan(make_plan(connect(config.keychain), build_policy(config)))
        case ["apply", path]:
            config = load_config(Path(path))
            tailnet = connect(config.keychain)
            plan = make_plan(tailnet, build_policy(config))
            _show_plan(plan)
            if plan.changes:
                apply_plan(tailnet, plan)
                print("Applied. Tailscale matches the code.")
        case _:
            raise ConfigError(__doc__ or "")


def main() -> int:
    try:
        run(sys.argv[1:])
    except TailnetError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
