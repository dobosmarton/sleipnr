"""What the server itself says is already set up."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

from lib.common import InfraError
from lib.devices import online_server, read_tailnet
from lib.remote import run_on_server
from lib.server_config import Server
from lib.servers import read_script
from lib.sources import folder_name


class FactsError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Facts:
    lines: frozenset[str]

    def is_set_up(self, setup_id: str) -> bool:
        return f"setup {setup_id}" in self.lines

    def has_claude(self, project: str) -> bool:
        return f"claude {project}" in self.lines

    def has_code(self, project: str, folder: str) -> bool:
        return f"code {project}/{folder}" in self.lines

    @property
    def ssh_is_limited(self) -> bool:
        """Tailscale runs with the setting that forbids copying files and tunnels."""
        return "tailscale limited" in self.lines

    def shares(self, project: str, shared_list: str) -> bool:
        fingerprint = hashlib.sha256(shared_list.encode()).hexdigest()
        return f"shared {project} {fingerprint}" in self.lines

    def has_list(self, project: str) -> bool:
        return any(line.startswith(f"shared {project} ") for line in self.lines)

    def phone_was_here(self, project: str) -> bool:
        return f"phone {project}" in self.lines


def open_no_page(_link: str) -> None:
    raise FactsError(
        "Tailscale asks you to confirm your sign-in, once a day. "
        "setup and server.py check open the page for that."
    )


def look(server: Server, phone: str, confirm: Callable[[str], None]) -> Facts:
    """Tailscale may ask you to confirm your sign-in first. confirm gets the link."""
    device = online_server(read_tailnet(), server.name)
    lines: list[str] = []
    folders = [f"{project}/{folder_name(source)}" for project, source in server.code]
    arguments = [phone, *server.projects, *folders]
    script = read_script("look.sh")
    if not run_on_server(device, script, arguments, lines.append, confirm):
        raise FactsError(f"Could not look at {server.name}: {''.join(lines).strip()}")
    return Facts(frozenset(line.strip() for line in lines))
