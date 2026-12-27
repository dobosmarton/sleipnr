"""Running something on a server, through Tailscale's own SSH."""

import shlex
import subprocess
import tempfile
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Final

from lib.devices import SIGN_IN_LINK, Device, open_link
from lib.progress import your_turn

ADMIN: Final = "ubuntu"


@contextmanager
def known_hosts_of(device: Device) -> Generator[Path]:
    """The keys come from Tailscale, so nobody else can pretend to be the server."""
    with tempfile.TemporaryDirectory() as folder:
        known_hosts = Path(folder) / "known_hosts"
        keys = [f"{device.address} {key}\n" for key in device.host_keys]
        known_hosts.write_text("".join(keys))
        yield known_hosts


def ssh_command(
    device: Device, known_hosts: Path, command: Sequence[str], account: str = ADMIN
) -> list[str]:
    """Tailscale checks who connects, and says which host keys the server has."""
    options = {
        "UserKnownHostsFile": known_hosts,
        "StrictHostKeyChecking": "yes",
        "ConnectTimeout": 10,
        "IdentitiesOnly": "yes",
        "IdentityFile": "/dev/null",
    }
    return [
        *("ssh", "-F", "/dev/null"),
        *(part for key, value in options.items() for part in ("-o", f"{key}={value}")),
        f"{account}@{device.address}",
        shlex.join(command),
    ]


def confirm_in_browser(link: str) -> None:
    open_link(link)
    your_turn("Confirm the sign-in on the page that opened.")


def show_output(
    lines: Iterable[str],
    show: Callable[[str], None],
    sign_in: Callable[[str], None] = confirm_in_browser,
) -> None:
    """Pass on what the server says, but open Tailscale's sign-in link instead.

    Tailscale's own lines start with "# " and come first. A link in any later line is
    only text from the server, and is never opened.
    """
    signing_in = True
    for line in lines:
        signing_in = signing_in and line.startswith("# ")
        if not signing_in:
            show(line)
        elif link := SIGN_IN_LINK.search(line):
            sign_in(link[0])


def print_line(line: str) -> None:
    print(line, end="", flush=True)


def run_on_server(
    device: Device,
    script: str,
    arguments: Sequence[str],
    show: Callable[[str], None] = print_line,
    sign_in: Callable[[str], None] = confirm_in_browser,
) -> bool:
    """Run a shell script on the server, as root. True if it succeeded."""
    command = ["sudo", "bash", "-s", "--", *arguments]
    with tempfile.TemporaryFile() as source:
        source.write(script.encode())
        return send_to_server(device, ADMIN, command, source, show, sign_in)


def send_to_server(
    device: Device,
    account: str,
    command: Sequence[str],
    source: IO[bytes],
    show: Callable[[str], None] = print_line,
    sign_in: Callable[[str], None] = confirm_in_browser,
) -> bool:
    """Run a command that reads this file. True if it succeeded."""
    source.seek(0)
    with (
        known_hosts_of(device) as known_hosts,
        subprocess.Popen(
            ssh_command(device, known_hosts, command, account),
            stdin=source,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as process,
    ):
        try:
            show_output(process.stdout or [], show, sign_in)
        except BaseException:
            process.kill()  # it would wait for a sign-in that never comes
            raise
    return process.returncode == 0


def open_terminal(device: Device, account: str, command: Sequence[str]) -> bool:
    """Let you talk to a program on the server yourself. Nothing is read or kept."""
    with known_hosts_of(device) as known_hosts:
        ssh = ssh_command(device, known_hosts, command, account)
        return subprocess.run([ssh[0], "-t", *ssh[1:]], check=False).returncode == 0
