"""Running something on a server, through Tailscale's own SSH."""

import shlex
import subprocess
import tempfile
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Final

from lib.devices import SIGN_IN_LINK, Device
from lib.sign_in import open_sign_in_page

ADMIN: Final = "ubuntu"
# Our own ssh prints this once the server has let us in. Tailscale asks for a sign-in before
# that, and nothing that runs on the server can say a word before it.
CONNECTED: Final = "sleipnr is connected"
SAY_WHEN_CONNECTED: Final = (
    *("-o", "PermitLocalCommand=yes"),
    *("-o", f"LocalCommand=echo {CONNECTED}"),
)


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
        # Notice within a minute that the server went to sleep.
        "ServerAliveInterval": 15,
        "ServerAliveCountMax": 3,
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
    open_sign_in_page(link, "Confirm the sign-in on the page that opened.")


def show_output(
    lines: Iterable[str],
    show: Callable[[str], None],
    sign_in: Callable[[str], None] = confirm_in_browser,
) -> None:
    """Pass on what the server says, but open Tailscale's sign-in link instead.

    A link in any later line is only text from the server, and is never opened. An agent
    there could write one that lets its own device into your tailnet.
    """
    is_connected = False
    for line in lines:
        if is_connected:
            show(line)
        elif line.strip() == CONNECTED:
            is_connected = True
        elif link := SIGN_IN_LINK.search(line):
            sign_in(link[0])
        elif not line.startswith("# "):  # Tailscale's own lines, such as "Checked"
            show(line)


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
            _saying_when_connected(ssh_command(device, known_hosts, command, account)),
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


def _saying_when_connected(command: Sequence[str]) -> list[str]:
    ssh, *rest = command
    return [ssh, *SAY_WHEN_CONNECTED, *rest]


def open_terminal(device: Device, account: str, command: Sequence[str]) -> bool:
    """Let you talk to a program on the server yourself. Nothing is read or kept."""
    with known_hosts_of(device) as known_hosts:
        ssh = ssh_command(device, known_hosts, command, account)
        return subprocess.run([ssh[0], "-t", *ssh[1:]], check=False).returncode == 0
