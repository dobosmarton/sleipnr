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


def _add(item: str, secret: str) -> bool:
    """The command goes through standard input: other programs can see arguments."""
    done = subprocess.run(
        [SECURITY, "-i"],
        input=f"add-generic-password -U {item} -X {secret.encode().hex()}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode == 0


def save_item(service: str, account: str, secret: str) -> None:
    added = _add(f"-s {service} -a {account}", secret)
    saved = read_item(service, "-a", account, "-w")
    if not added or saved is None or saved.rstrip("\n") != secret:
        raise KeychainError(f"The Keychain did not save {service} for {account}.")


def save_guarded_item(service: str, account: str, secret: str) -> None:
    """macOS asks you before any program can read this one, this script included."""
    delete_item(service)
    added = _add(f'-s {service} -a {account} -T ""', secret)
    if not added or read_item(service) is None:
        raise KeychainError(f"The Keychain did not save {service}.")


def delete_item(service: str, *options: str) -> None:
    """Without an error if there is no such item."""
    subprocess.run(
        [SECURITY, "delete-generic-password", "-s", service, *options],
        capture_output=True,
        check=False,
    )
