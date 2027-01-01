"""The shared files of one project folder, seen the same way on this Mac and on the server.

The setup also installs this file on the server, so it needs nothing but Python itself.
"""

import hashlib
import os
import stat
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from time import time
from typing import Final

# Of a file that may come back, so the server can't send more than this either.
MAX_FILE_BYTES: Final = 50 * 1024**2
# Of a file that only goes to the server.
MAX_ONE_WAY_BYTES: Final = 200 * 1024**2
MAX_FILES: Final = 5_000
# A file that was written this short ago may not be complete yet.
SETTLED_AFTER_SECONDS: Final = 1
# The only name of a folder that is shared as a whole.
EVERYTHING: Final = "."
# Stands for the contents of a file that is just being written.
UNSETTLED: Final = ""
DRAFT: Final = ".sleipnr-draft-"
# What the Finder leaves in folders.
CLUTTER: Final = ".DS_Store"
# Nobody but the owner may read a new file, and nothing that arrives can be started.
NEW_FILE: Final = 0o600
WITHOUT_EXECUTE: Final = 0o666


class SharedFolderError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Shared:
    """What a folder shares. Each name is a file or a folder, by its way in the project."""

    to_server: tuple[str, ...] = ()
    both_ways: tuple[str, ...] = ()
    # Those of to_server that an agent may change until the next version arrives. Only the
    # Mac has to know them.
    copies: tuple[str, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return (*self.to_server, *self.both_ways)

    def may_reach_server(self, path: str) -> bool:
        return self.is_one_way(path) or self.may_come_back(path)

    def is_one_way(self, path: str) -> bool:
        return is_plain(path) and is_part_of(path, self.to_server)

    def may_come_back(self, path: str) -> bool:
        """Hidden files are keys and the settings of tools, so they never come back."""
        is_shared = is_plain(path) and is_part_of(path, self.both_ways)
        return is_shared and not is_hidden(path) and not self.is_one_way(path)

    def is_copy(self, path: str) -> bool:
        return is_part_of(path, self.copies)

    def max_bytes(self, path: str) -> int:
        return MAX_ONE_WAY_BYTES if self.is_one_way(path) else MAX_FILE_BYTES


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


@dataclass(frozen=True, slots=True)
class File:
    contents: bytes
    # When its contents last changed, in nanoseconds. Programs judge the age of data by it.
    modified: int


@dataclass(frozen=True, slots=True)
class Look:
    """What was there. Each path leads to a fingerprint of the file's contents."""

    files: Mapping[str, str]
    # Shared names that lead to nothing at all.
    missing: tuple[str, ...]
    # Shared names that are links now. Nobody deleted these files: maybe they only moved.
    links: tuple[str, ...]
    # Files that stay where they are, each with the reason.
    left_out: Mapping[str, str]
    size: int


@dataclass(slots=True)
class SharedFolder:
    """It remembers what it has read, so only files that changed are read again."""

    root: Path
    _known: dict[Path, tuple[tuple[int, ...], str]] = field(default_factory=dict)

    def look(self, shared: Shared) -> Look:
        files: dict[str, str] = {}
        left_out: dict[str, str] = {}
        size = 0
        for path in self._paths(shared):
            name = path.relative_to(self.root).as_posix()
            if not is_plain(name):
                left_out[ascii(name)] = "its name has a character that isn't allowed"
            if not shared.may_reach_server(name):
                continue
            details = _details(path)
            if details is None:
                continue
            if details.st_size > shared.max_bytes(name):
                left_out[name] = "it is too large"
                continue
            files[name] = self._fingerprint(path, details)
            size += details.st_size
            if len(files) > MAX_FILES:
                raise SharedFolderError(
                    f"{self.root} shares more than {MAX_FILES} files."
                )
        links = tuple(one for one in shared.names if (self.root / one).is_symlink())
        missing = tuple(
            name
            for name in shared.names
            if name not in links and not (self.root / name).exists()
        )
        return Look(files, missing, links, left_out, size)

    def _paths(self, shared: Shared) -> Iterator[Path]:
        for name in shared.names:
            start = self.root / name
            # A link is never followed, because it could lead anywhere.
            if start.is_symlink():
                continue
            if start.is_dir():
                for folder, _, names in start.walk(on_error=_stop):
                    yield from (folder / one for one in names if _is_wanted(one))
            else:
                yield start

    def _fingerprint(self, path: Path, details: os.stat_result) -> str:
        if abs(time() - details.st_mtime) < SETTLED_AFTER_SECONDS:
            return UNSETTLED
        stamp = (
            details.st_ino,
            details.st_size,
            details.st_mtime_ns,
            details.st_ctime_ns,
        )
        known = self._known.get(path)
        if known is None or known[0] != stamp:
            known = (stamp, fingerprint(_read(path)))
            self._known[path] = known
        return known[1]


def _stop(error: OSError) -> None:
    """A folder that can't be read would look empty, and its files like deleted ones."""
    raise error


def _is_wanted(name: str) -> bool:
    return name != CLUTTER and not name.startswith(DRAFT)


def _details(path: Path) -> os.stat_result | None:
    """Only of ordinary files: no folder, no link, and nothing that waits for a reader."""
    try:
        details = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return details if stat.S_ISREG(details.st_mode) else None


def fingerprint(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


# --- One file ---


def _read(path: Path) -> bytes:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
        return file.read(MAX_ONE_WAY_BYTES + 1)


def _place(root: Path, name: str) -> Path:
    """Where the file belongs. No folder on the way may be a link to somewhere else."""
    if not is_plain(name):
        raise SharedFolderError("A shared file has a name that isn't allowed.")
    for parent in list(PurePosixPath(name).parents)[:-1]:
        if (root / parent).is_symlink():
            raise SharedFolderError(f"{name} is behind a link.")
    return root / name


def read(root: Path, name: str) -> File | None:
    path = _place(root, name)
    details = _details(path)
    return None if details is None else File(_read(path), details.st_mtime_ns)


def _still_has(path: Path, expected: str | None) -> bool:
    """Whether nobody changed the file since it was looked at. None: there was no file."""
    if _details(path) is None:
        return expected is None and not os.path.lexists(path)
    return fingerprint(_read(path)) == expected


def write(root: Path, name: str, new: File, expected: str | None) -> bool:
    """Replace the file in one step, unless somebody changed it in the meantime."""
    path = _place(root, name)
    if not _still_has(path, expected):
        return False
    details = _details(path)
    mode = NEW_FILE if details is None else details.st_mode & WITHOUT_EXECUTE
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, draft = tempfile.mkstemp(prefix=DRAFT, dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(new.contents)
            os.fchmod(file.fileno(), mode)
        os.utime(draft, ns=(new.modified, new.modified))
        Path(draft).replace(path)
    finally:
        Path(draft).unlink(missing_ok=True)
    return True


def delete(root: Path, name: str, expected: str | None) -> bool:
    path = _place(root, name)
    if not _still_has(path, expected):
        return False
    path.unlink(missing_ok=True)
    return True
