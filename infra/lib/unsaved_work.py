"""What a project has only on the server, such as commits that were never pushed."""

from collections.abc import Callable
from typing import Final

from lib.common import FOR_SERVER, InfraError
from lib.devices import online_server, read_tailnet
from lib.remote import send_to_server
from lib.server_config import Server
from lib.servers import PROJECT_SHELL

MOST_LINES: Final = 60
LONGEST_LINE: Final = 200


class UnsavedWorkError(InfraError):
    pass


def find_unsaved_work(
    server: Server, project: str, confirm: Callable[[str], None]
) -> list[str]:
    """It asks the project itself, so an agent there could leave something out.

    A repository can start programs when Git looks at it. So this runs in the project's own
    account and network, like everything else of it.
    """
    device = online_server(read_tailnet(), server.name)
    lines: list[str] = []
    with (FOR_SERVER / "unsaved_work.sh").open("rb") as script:
        is_done = send_to_server(
            device, project, PROJECT_SHELL, script, lines.append, confirm
        )
    if not is_done:
        raise UnsavedWorkError(f"{project} could not look at all of its work.")
    shown = [_readable(line) for line in lines[:MOST_LINES]]
    left_out = len(lines) - len(shown)
    return [*shown, f"... and {left_out} more lines"] if left_out else shown


def _readable(line: str) -> str:
    """A file name could otherwise change what your terminal shows."""
    text = line.rstrip("\n")[:LONGEST_LINE]
    return text if text.isprintable() else ascii(text)
