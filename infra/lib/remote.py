"""Running a script on a server, through Tailscale's own SSH."""

import shlex
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from lib.devices import SIGN_IN_LINK, Device, open_link


def ssh_command(device: Device, known_hosts: Path, command: Sequence[str]) -> list[str]:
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
        f"ubuntu@{device.address}",
        shlex.join(command),
    ]


def show_output(lines: Iterable[str], show: Callable[[str], None]) -> None:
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
            open_link(link[0])
            print("Confirm the sign-in on the page that opened.", flush=True)


def print_line(line: str) -> None:
    print(line, end="", flush=True)


def run_on_server(
    device: Device,
    script: str,
    arguments: Sequence[str],
    show: Callable[[str], None] = print_line,
) -> bool:
    """Run a shell script on the server, as root. True if it succeeded."""
    with tempfile.TemporaryDirectory() as folder:
        known_hosts = Path(folder) / "known_hosts"
        known_hosts.write_text(
            "".join(f"{device.address} {key}\n" for key in device.host_keys)
        )
        source = Path(folder) / "script"
        source.write_text(script)
        command = ["sudo", "bash", "-s", "--", *arguments]
        with (
            source.open() as script_input,
            subprocess.Popen(
                ssh_command(device, known_hosts, command),
                stdin=script_input,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            ) as process,
        ):
            show_output(process.stdout or [], show)
        return process.returncode == 0
