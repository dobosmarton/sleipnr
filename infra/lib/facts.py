"""What the server itself says is already set up."""

from dataclasses import dataclass

from lib.common import InfraError
from lib.devices import online_server, read_tailnet
from lib.remote import run_on_server
from lib.server_config import Server
from lib.servers import read_script


class FactsError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Facts:
    lines: frozenset[str]

    def is_set_up(self, setup_id: str) -> bool:
        return f"setup {setup_id}" in self.lines

    def has_claude(self, project: str) -> bool:
        return f"claude {project}" in self.lines

    def phone_was_here(self, project: str) -> bool:
        return f"phone {project}" in self.lines


def _do_not_sign_in(_link: str) -> None:
    raise FactsError(
        "Tailscale asks you to confirm your sign-in, once a day. "
        "setup and server.py check open the page for that."
    )


def look(server: Server, phone: str) -> Facts:
    """Only looks, so it opens no page either."""
    device = online_server(read_tailnet(), server.name)
    lines: list[str] = []
    arguments = [phone, *server.projects]
    script = read_script("look.sh")
    if not run_on_server(device, script, arguments, lines.append, _do_not_sign_in):
        raise FactsError(f"Could not look at {server.name}: {''.join(lines).strip()}")
    return Facts(frozenset(line.strip() for line in lines))
