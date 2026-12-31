"""The keys for GitHub on a server. Each project's gatekeeper holds its own.

A key only goes there. What comes back is whether it still works.
"""

import shlex
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, ConfigDict, SecretStr

from lib.common import InfraError, parse
from lib.delivery import IN_THE_ACCOUNT
from lib.devices import online_server, read_tailnet
from lib.git_sign_in import HOST
from lib.remote import run_on_server, send_to_server
from lib.server_config import Server
from lib.servers import read_script

# Through the gatekeeper, because the project's Git has a rule for this address.
CONNECT: Final = (
    f'GIT_TERMINAL_PROMPT=0 git ls-remote "https://{HOST}/$1.git" > /dev/null'
)
# The program on the server says the same about a repository that has no key.
NO_KEY_YET: Final = "there is none yet"


class KeyStoreError(InfraError):
    pass


class SavedKey(BaseModel):
    """What the program on the server says about one repository of a project."""

    model_config = ConfigDict(frozen=True)

    project: str
    repository: str
    folder: str
    login: str
    expires: str
    problem: str


@dataclass(frozen=True, slots=True)
class NewKey:
    repository: str
    key: SecretStr

    def as_settings(self) -> str:
        """For github.sh, which reads them before it starts."""
        values = {
            "NEW_KEY_FOR": self.repository,
            "NEW_KEY": self.key.get_secret_value(),
        }
        return "".join(f"{name}={shlex.quote(one)}\n" for name, one in values.items())


def look_at_keys(server: Server, confirm: Callable[[str], None]) -> list[SavedKey]:
    """Tailscale may ask you to confirm your sign-in first. confirm gets the link."""
    device = online_server(read_tailnet(), server.name)
    lines: list[str] = []
    script = read_script("look_at_keys.sh")
    if not run_on_server(device, script, server.projects, lines.append, confirm):
        said = "".join(lines).strip()
        raise KeyStoreError(f"Could not look at the keys for GitHub: {said}")
    return [parse(SavedKey, line) for line in lines if line.strip()]


def save_repositories(
    server: Server,
    project: str,
    folders: Mapping[str, str],
    new: NewKey | None = None,
) -> None:
    """The project may use these and no others. Keys that are there already stay."""
    device = online_server(read_tailnet(), server.name)
    script = f"{new.as_settings() if new else ''}{read_script('github.sh')}"
    pairs = [part for pair in folders.items() for part in pair]
    if not run_on_server(device, script, [project, *pairs]):
        raise KeyStoreError(f"The server did not save the repositories of {project}.")


def try_connection(server: Server, project: str, repository: str) -> None:
    """As the project itself, with the address that everyone uses."""
    device = online_server(read_tailnet(), server.name)
    command = [*IN_THE_ACCOUNT, "bash", "-c", CONNECT, "connect", repository]
    lines: list[str] = []
    with tempfile.TemporaryFile() as nothing:
        works = send_to_server(device, project, command, nothing, lines.append)
    if not works:
        raise KeyStoreError(
            f"The key is saved, but {project} doesn't reach {repository}: "
            f"{''.join(lines).strip()}"
        )
