"""Wake a paused server when you open Rex, without signing in to AWS.

  uv run infra/wake.py plan    private/dev1.json   show what AWS would change; changes nothing
  uv run infra/wake.py apply   private/dev1.json   create or update the wake function in AWS
  uv run infra/wake.py renew   private/dev1.json   the same with a new secret; the old one stops working
  uv run infra/wake.py phone   private/dev1.json   copy the address and the secret for your iPhone
  uv run infra/wake.py watch   private/dev1.json   from now on, wake the server when Rex opens on this Mac
  uv run infra/wake.py unwatch private/dev1.json   stop doing that
  uv run infra/wake.py now     private/dev1.json   wake the server

The secret is made here and kept in the macOS Keychain. AWS only gets its hash.
The full guide is in infra/README.md.
"""

import hashlib
import json
import secrets
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Final
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from lib import watcher
from lib.aws import (
    Aws,
    RunAws,
    Template,
    deploy_template,
    describe,
    existing_stack,
    plan_template,
)
from lib.common import FOR_AWS, ConfigError, InfraError, exit_code, parse, read_config
from lib.keychain import read_item, save_item
from lib.server_config import Server
from pydantic import BaseModel, ConfigDict

KEYCHAIN_ITEM: Final = "sleipnr-wake"
# A made-up value: plan compares templates, and a new secret is only made by apply.
NO_SECRET: Final = "no secret yet"
SECRET_BYTES: Final = 32
# The function itself may take 70 seconds, if the server is just going to sleep.
ANSWER_SECONDS: Final = 80


class WakeError(InfraError):
    pass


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
    if server.wake_profile is None:
        raise ConfigError(f"The config of {server.name} has no wake_profile.")
    return Aws(server.wake_profile, server.region)


def template(aws: RunAws, server: Server, secret: str) -> Template:
    values = {
        "Name": server.name,
        "InstanceId": existing_stack(aws, server.stack).output("InstanceId"),
        "SecretHash": hashlib.sha256(secret.encode()).hexdigest(),
        "Code": (FOR_AWS / "wake_function.py").read_text(),
    }
    return Template(
        stack=f"wake-{server.name}",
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
    print("Applied. Next, run watch for this Mac and phone for your iPhone.")


# --- Waking ---


def wake_up(access: Access) -> str:
    body = json.dumps({"secret": access.secret}).encode()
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


def copy(text: str) -> None:
    subprocess.run(["/usr/bin/pbcopy"], input=text, text=True, check=True)


def copy_for_phone(access: Access) -> None:
    """Your iPhone can paste what the Mac copied, if both use the same Apple account."""
    try:
        copy(access.address)
        input("The address is copied. Paste it on the iPhone, then press Enter here. ")
        copy(access.secret)
        input("The secret is copied. Paste it on the iPhone, then press Enter here. ")
    finally:
        copy("")
    print("Done. The clipboard is empty again.")


# --- Commands ---


def run(arguments: Sequence[str]) -> None:
    if len(arguments) != 2:
        raise ConfigError(__doc__ or "")
    command, path = arguments
    server = read_config(Server, Path(path))
    match command:
        case "plan":
            aws = signed_in(server)
            access = find_access(server) or Access(secret=NO_SECRET)
            wanted = template(aws, server, access.secret)
            print(describe(plan_template(aws, wanted)))
        case "apply":
            apply(signed_in(server), server, find_access(server) or new_access())
        case "renew":
            apply(signed_in(server), server, new_access())
        case "phone":
            copy_for_phone(ready_access(server))
        case "watch":
            ready_access(server)
            watcher.install(server, Path(path))
            print(f"From now on, opening Rex on this Mac wakes {server.name}.")
        case "unwatch":
            watcher.remove(server)
            print(f"Opening Rex on this Mac no longer wakes {server.name}.")
        case "now":
            print(wake_up(ready_access(server)))
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    raise SystemExit(exit_code(run))
