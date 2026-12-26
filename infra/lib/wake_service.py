"""The small service in AWS that wakes one server, and the secret that calls it."""

import hashlib
import json
import secrets
from typing import Final, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict

from lib.aws import Aws, RunAws, Template, deploy_template, existing_stack
from lib.common import FOR_AWS, InfraError, parse
from lib.keychain import read_item, save_item
from lib.server_config import Server

KEYCHAIN_ITEM: Final = "sleipnr-wake"
# A made-up value: plan compares templates, and a new secret is only made by apply.
NO_SECRET: Final = "no secret yet"
SECRET_BYTES: Final = 32
# The function itself may take 70 seconds, if the server is just going to sleep.
ANSWER_SECONDS: Final = 80


class WakeError(InfraError):
    pass


type Caller = Literal["Mac", "iPhone"]


# --- The secret and the address ---


class Access(BaseModel):
    """What it takes to wake a server. The Keychain holds it as JSON."""

    model_config = ConfigDict(frozen=True)

    secret: str
    address: str = ""


def new_access() -> Access:
    return Access(secret=secrets.token_urlsafe(SECRET_BYTES))


def find_access(server: Server) -> Access | None:
    found = read_item(KEYCHAIN_ITEM, "-a", server.name, "-w")
    return parse(Access, found) if found else None


def save_access(server: Server, access: Access) -> None:
    save_item(KEYCHAIN_ITEM, server.name, access.model_dump_json())


def ready_access(server: Server) -> Access:
    access = find_access(server)
    if access is None or not access.address:
        raise WakeError(f"{server.name} can't be woken yet. Run apply first.")
    return access


# --- AWS ---


def signed_in(server: Server) -> Aws:
    return Aws(server.admin_profile, server.region)


def stack_name(server: Server) -> str:
    return f"wake-{server.name}"


def template(aws: RunAws, server: Server, secret: str) -> Template:
    values = {
        "Name": server.name,
        "InstanceId": existing_stack(aws, server.stack).output("InstanceId"),
        "SecretHash": hashlib.sha256(secret.encode()).hexdigest(),
        "Code": (FOR_AWS / "wake_function.py").read_text(),
    }
    return Template(
        stack=stack_name(server),
        file="wake.yaml",
        values=values,
        server=server.name,
        makes_roles=True,
    )


def apply(aws: RunAws, server: Server, access: Access) -> None:
    """Create or update the function, and save what it takes to call it."""
    wanted = template(aws, server, access.secret)
    # Saved first, so that AWS never has the hash of a secret that got lost.
    save_access(server, access)
    deploy_template(aws, wanted)
    address = existing_stack(aws, wanted.stack).output("Address")
    save_access(server, access.model_copy(update={"address": address}))


class LoggedEvents(BaseModel):
    events: list[object]


def has_called(aws: RunAws, server: Server, caller: Caller) -> bool:
    """Whether this kind of device woke the server in the last 30 days."""
    log = ("--log-group-name", f"/sleipnr/wake-{server.name}")
    pattern = ("--filter-pattern", f'"{caller} called."')
    found = aws(["logs", "filter-log-events", *log, *pattern])
    return bool(parse(LoggedEvents, found).events)


# --- Waking ---


def wake_up(access: Access) -> str:
    body = json.dumps({"secret": access.secret, "from": "Mac"}).encode()
    headers = {"content-type": "application/json"}
    request = Request(access.address, body, headers, method="POST")
    try:
        with urlopen(request, timeout=ANSWER_SECONDS) as answer:
            return str(answer.read().decode())
    except HTTPError as error:
        with error:
            raise WakeError(error.read().decode() or str(error)) from None
    except URLError as error:
        raise WakeError(f"Cannot reach the wake function: {error.reason}") from None
