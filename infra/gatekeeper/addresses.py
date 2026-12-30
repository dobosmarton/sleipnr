"""Which addresses lead Git to the gatekeeper, and how door.py reads them.

Git gets a rule for each repository of the project. Rules only compare how an address
starts, so the one for me/app also catches me/app-two. A colon keeps the rest apart:

    https://github.com/me/app.git      becomes  sleipnr::me/app:.git
    https://github.com/me/app-two.git  becomes  sleipnr::me/app:-two.git
"""

import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from lib.json_shapes import as_object

GITHUB: Final = "https://github.com/"
STARTS: Final = (GITHUB, "git@github.com:", "ssh://git@github.com/")
# What can follow the name of a repository in its address.
ENDINGS: Final = frozenset({"", "/", ".git", ".git/"})


def rules_for(repositories: Iterable[str]) -> str:
    """As a file with settings for Git."""
    lines = (
        line
        for repository in repositories
        for line in (
            f'[url "sleipnr::{repository}:"]',
            *(f"\tinsteadOf = {start}{repository}" for start in STARTS),
        )
    )
    return "".join(f"{line}\n" for line in lines)


def own_repository(address: str) -> str | None:
    """None if only the start is the same. Git leaves out "sleipnr::" when it asks."""
    repository, _, ending = address.partition(":")
    return repository if ending in ENDINGS else None


def on_github(address: str) -> str:
    """What the address was before the rule."""
    return GITHUB + address.replace(":", "", 1)


if __name__ == "__main__":
    # The list that github.sh saves for the gatekeeper.
    sys.stdout.write(rules_for(as_object(json.loads(Path(sys.argv[1]).read_text()))))
