"""What a folder may share, for the wizard's questions and for the config.

The sync itself follows internal/sharing. If you change something here, change it there
too: tests/test_file_sync.py compares them.
"""

from dataclasses import dataclass
from typing import Final

# Of a file that may come back, so the server can't send more than this either.
MAX_FILE_BYTES: Final = 50 * 1024**2
# Of a file that only goes to the server.
MAX_ONE_WAY_BYTES: Final = 200 * 1024**2
# Of all shared files of one folder together.
MAX_BYTES_HERE: Final = 500 * 1024**2
MAX_FILES: Final = 5_000
# The only name of a folder that is shared as a whole.
EVERYTHING: Final = "."
# What the Finder leaves in folders.
CLUTTER: Final = ".DS_Store"


@dataclass(frozen=True, slots=True)
class Shared:
    """What a folder shares. Each name is a file or a folder, by its way in the project."""

    to_server: tuple[str, ...] = ()
    both_ways: tuple[str, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return (*self.to_server, *self.both_ways)


def is_plain(path: str) -> bool:
    """It leads to a place below the folder, and has no character that could deceive you."""
    parts = path.split("/")
    return path.isprintable() and not any(part in ("", ".", "..") for part in parts)


def is_hidden(path: str) -> bool:
    return any(part.startswith(".") for part in path.split("/"))


def is_part_of(path: str, names: tuple[str, ...]) -> bool:
    return any(
        name == EVERYTHING or path == name or path.startswith(f"{name}/")
        for name in names
    )
