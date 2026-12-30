"""What the gatekeeper of one project knows. Only the admin of the server can change it."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lib.json_shapes import as_object

from gatekeeper.messages import GateError

# If a key has anything else in it, such as a second line, Python's error shows the whole key,
# and the agent reads those errors.
PROPER_KEY: Final = re.compile(r"[!-~]+")


@dataclass(frozen=True, slots=True)
class Settings:
    # Where the repositories and the facts about them are. Tests put something else here.
    github: str
    api: str
    # The copies of the repositories and your answers. No project can open this folder.
    state: Path
    # One file for each repository.
    keys: Path
    # The folder that holds the project's code, and the list of what it shares.
    work: Path
    shared_list: Path
    # Such as "me/app", and the folder in work that has its code.
    repositories: Mapping[str, str]

    def refuse_others(self, repository: str) -> None:
        """Raises an error if this repository isn't one of the project's."""
        if repository not in self.repositories:
            own = ", ".join(self.repositories)
            raise GateError(f"This project doesn't use {repository}, only {own}.")

    def key_of(self, repository: str) -> str | None:
        """Without a key, only public code can be read."""
        file = self.keys / file_name(repository)
        key = file.read_text(errors="replace").strip() if file.exists() else ""
        if key and not PROPER_KEY.fullmatch(key):
            raise GateError(
                f"The key for {repository} is damaged. Tell the person you work for."
            )
        return key or None


def file_name(repository: str) -> str:
    """GitHub allows no @ in a name, so two repositories never get the same one."""
    return repository.replace("/", "@")


def read_settings(path: Path) -> Settings:
    found = as_object(json.loads(path.read_text()))
    repositories = as_object(found["repositories"])
    return Settings(
        github=str(found["github"]),
        api=str(found["api"]),
        state=Path(str(found["state"])),
        keys=Path(str(found["keys"])),
        work=Path(str(found["work"])),
        shared_list=Path(str(found["shared_list"])),
        repositories={name: str(folder) for name, folder in repositories.items()},
    )
