"""The macOS Keychain, through Apple's own security command."""

import subprocess
from typing import Final

from lib.common import InfraError

SECURITY: Final = "/usr/bin/security"


class KeychainError(InfraError):
    pass


def read_item(service: str, *options: str) -> str | None:
    """What the Keychain knows about an item. With the option -w, only its secret."""
    found = subprocess.run(
        [SECURITY, "find-generic-password", "-s", service, *options],
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout if found.returncode == 0 else None


def save_item(service: str, account: str, secret: str) -> None:
    """The command goes through standard input: other programs can see arguments."""
    item = f"-U -s {service} -a {account} -X {secret.encode().hex()}"
    done = subprocess.run(
        [SECURITY, "-i"],
        input=f"add-generic-password {item}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    saved = read_item(service, "-a", account, "-w")
    if done.returncode or saved is None or saved.rstrip("\n") != secret:
        raise KeychainError(f"The Keychain did not save {service} for {account}.")
