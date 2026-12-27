"""Tailscale's API: reading and changing what one tailnet allows."""

import difflib
import http.client
import json
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field, SecretStr, ValidationError

from lib.common import InfraError
from lib.keychain import KeychainError, read_item
from lib.tailnet_rules import WANTED_SETTINGS, Policy, Settings

HOST: Final = "api.tailscale.com"
# "-" stands for the tailnet that the key belongs to.
TAILNET: Final = "tailnet/-"
# What the wizard's key must be allowed to do, by Tailscale's own names.
RIGHTS: Final = (
    "policy_file",
    "feature_settings",
    "networking_settings",
    "dns",
    "devices:core",
)


class ApiError(InfraError):
    pass


class NotAllowedError(ApiError):
    """The key works, but lacks a right."""


class KeyRefusedError(ApiError):
    """Tailscale doesn't know this key. Usually somebody deleted it there."""


# --- Requests ---


type Method = Literal["GET", "POST", "PATCH", "DELETE"]


@dataclass(frozen=True, slots=True)
class Request:
    method: Method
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
    scope: str = ""


class NewKey(BaseModel):
    """Tailscale shows the secret only in this one answer."""

    id: str
    secret: SecretStr = Field(alias="key")


class ListedKey(BaseModel):
    """A key as Tailscale lists it, without its secret."""

    id: str
    kind: str = Field(alias="keyType", default="")
    description: str = ""


class KeysReply(BaseModel):
    keys: list[ListedKey]


class SettingsReply(BaseModel):
    devices_approval_on: bool | None = Field(alias="devicesApprovalOn")
    https_enabled: bool | None = Field(alias="httpsEnabled", default=None)


class DnsReply(BaseModel):
    magic_dns: bool = Field(alias="magicDNS")


class ListedDevice(BaseModel):
    """A device as Tailscale's API knows it, also before it is approved."""

    id: str = Field(alias="nodeId")
    dns_name: str = Field(alias="name")
    owner: str = Field(alias="user", default="")
    approved: bool = Field(alias="authorized")
    created: datetime | None = None
    tags: list[str] = []

    @property
    def name(self) -> str:
        return self.dns_name.split(".")[0]


class DevicesReply(BaseModel):
    devices: list[ListedDevice]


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
    if response.status == http.client.UNAUTHORIZED:
        raise KeyRefusedError("Tailscale no longer accepts this key.")
    if response.status == http.client.FORBIDDEN:
        raise NotAllowedError(
            f"The Tailscale key lacks a right: {request.method} {request.path}"
        )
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
class TailnetApi:
    send: Send
    token: SecretStr
    rights: frozenset[str] = frozenset()

    def missing_rights(self) -> list[str]:
        """Tailscale answers "not found" when a right is missing, so look here first."""
        return [right for right in RIGHTS if right not in self.rights]

    def _need(self, right: str) -> None:
        if right not in self.rights:
            raise NotAllowedError(f"The Tailscale key lacks the right {right}.")

    def read(self) -> State:
        policy = self._call("GET", f"{TAILNET}/acl")
        settings = _parse(SettingsReply, self._call("GET", f"{TAILNET}/settings"))
        return State(
            policy=_parse_json(policy),
            settings={"devicesApprovalOn": settings.devices_approval_on},
            etag=policy.etag,
        )

    def check(self, policy: Policy) -> None:
        """Let Tailscale run the rules' own tests. An empty answer means they passed."""
        response = self._call("POST", f"{TAILNET}/acl/validate", {**policy})
        if _parse_json(response):
            raise ApiError(
                f"Tailscale's check of the new rules failed:\n{response.text}"
            )

    def write_settings(self, settings: Settings) -> None:
        self._call("PATCH", f"{TAILNET}/settings", {**settings})

    def write_policy(self, policy: Mapping[str, object], etag: str) -> None:
        self._call("POST", f"{TAILNET}/acl", {**policy}, {"If-Match": etag})

    def names_are_on(self) -> bool:
        """MagicDNS gives devices a name, and HTTPS gives that name a certificate."""
        self._need("dns")
        dns = _parse(DnsReply, self._call("GET", f"{TAILNET}/dns/preferences"))
        settings = _parse(SettingsReply, self._call("GET", f"{TAILNET}/settings"))
        return dns.magic_dns and settings.https_enabled is True

    def turn_on_names(self) -> None:
        self._call("POST", f"{TAILNET}/dns/preferences", {"magicDNS": True})
        self._call("PATCH", f"{TAILNET}/settings", {"httpsEnabled": True})

    def devices(self) -> list[ListedDevice]:
        return _parse(DevicesReply, self._call("GET", f"{TAILNET}/devices")).devices

    def approve(self, device: ListedDevice) -> None:
        self._need("devices:core")
        self._call("POST", f"device/{device.id}/authorized", {"authorized": True})

    def remove(self, device: ListedDevice) -> None:
        self._need("devices:core")
        self._call("DELETE", f"device/{device.id}")

    def create_key(
        self, description: str, scopes: Sequence[str], tags: Sequence[str]
    ) -> NewKey:
        wanted = {
            "keyType": "client",
            "description": description,
            "scopes": [*scopes],
            "tags": [*tags],
        }
        return _parse(NewKey, self._call("POST", f"{TAILNET}/keys", wanted))

    def list_keys(self) -> list[ListedKey]:
        """With your access token, these are only the keys that you own."""
        return _parse(KeysReply, self._call("GET", f"{TAILNET}/keys")).keys

    def delete_key(self, key_id: str) -> None:
        self._call("DELETE", f"{TAILNET}/keys/{key_id}")

    def _call(
        self,
        method: Method,
        resource: str,
        body: Mapping[str, object] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Response:
        request = Request(
            method=method,
            path=f"/api/v2/{resource}",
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
    found = read_item(service, *options)
    if found is None:
        raise KeychainError(
            f"The Keychain gave no key named {service}. See infra/README.md."
        )
    return found


def connect(service: str, send: Send = send_https) -> TailnetApi:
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
    token = _parse(TokenReply, _accepted(request, send(request)))
    return TailnetApi(send, token.access_token, frozenset(token.scope.split()))


# --- Comparing and applying ---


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


def make_plan(tailnet: TailnetApi, policy: Policy) -> Plan:
    """Compare without changing anything. Tailscale also tests the new rules here."""
    state = tailnet.read()
    tailnet.check(policy)
    changes = (
        *differences(state.policy, policy),
        *differences(state.settings, WANTED_SETTINGS),
    )
    return Plan(policy, changes, state.etag)


def apply_plan(tailnet: TailnetApi, plan: Plan) -> None:
    """Write the changes, then read everything back to see that they arrived."""
    if plan.etag is None:
        raise ApiError("Tailscale sent no version for its rules. Nothing was changed.")
    # Approval first: if the second call fails, the tailnet is stricter and not more open.
    tailnet.write_settings(WANTED_SETTINGS)
    tailnet.write_policy(plan.policy, plan.etag)
    left = make_plan(tailnet, plan.policy).changes
    if left:
        raise ApiError("\n".join(["Applied, but Tailscale still differs:", *left]))
