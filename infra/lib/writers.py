"""Whether a program on this Mac is still writing a copy that should go to the server.

A database is only complete when its program has finished. It can take a while until then,
and the server keeps the last version in the meantime.
"""

import os
import stat
import subprocess
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from time import time
from typing import Final, Self

LSOF: Final = "/usr/sbin/lsof"
LSOF_SECONDS: Final = 30
# Between two parts of its work, a program can close its files for a moment.
QUIET_SECONDS: Final = 60
# Some programs keep a file open for as long as they run, and rarely write to it.
IDLE_SECONDS: Final = 600
# A database notes its newest changes in files with these beginnings, next to its own.
NOTES_AFTER_NAME: Final = (".", "-")

# The disk of a file, and its number there. Names can be written in more than one way.
type FileId = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Traces:
    """What the files of one copy tell about the programs that use them."""

    ids: frozenset[FileId]
    seconds_since_change: float

    @classmethod
    def of(cls, place: Path) -> Self:
        found = list(_files_of(place))
        newest = max((one.st_mtime for one in found), default=0)
        ids = frozenset((one.st_dev, one.st_ino) for one in found)
        # A time in the future says nothing, and must not block the file forever.
        return cls(ids, abs(time() - newest))


def still_written(root: Path, names: Iterable[str]) -> tuple[str, ...]:
    """Those of these shared files and folders. A folder waits as a whole."""
    traces = {name: Traces.of(root / name) for name in names}
    recent = {
        name: one
        for name, one in traces.items()
        if one.seconds_since_change < IDLE_SECONDS
    }
    just_changed = {
        name for name, one in recent.items() if one.seconds_since_change < QUIET_SECONDS
    }
    if len(just_changed) == len(recent):
        return tuple(recent)  # it doesn't matter who has them open
    written = _open_for_writing()
    return tuple(
        name
        for name, one in recent.items()
        if name in just_changed or written is None or one.ids & written
    )


def _files_of(place: Path) -> Iterator[os.stat_result]:
    for path in _paths_of(place):
        with suppress(FileNotFoundError):  # a program has just deleted it
            details = path.lstat()
            if stat.S_ISREG(details.st_mode):
                yield details


def _paths_of(place: Path) -> Iterator[Path]:
    """Of a file, also the notes that a database keeps next to it."""
    if place.is_dir():
        yield from place.rglob("*")
        return
    yield place
    notes = tuple(f"{place.name}{sign}" for sign in NOTES_AFTER_NAME)
    if place.parent.is_dir():
        yield from (one for one in place.parent.iterdir() if one.name.startswith(notes))


def _open_for_writing() -> frozenset[FileId] | None:
    """By all programs of this user. None if macOS doesn't tell."""
    command = [LSOF, "-w", "-n", "-P", "-u", str(os.getuid()), "-F", "aDi"]
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=LSOF_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return frozenset(_written(done.stdout.splitlines())) if done.stdout else None


def _written(lines: Iterable[str]) -> Iterator[FileId]:
    """Each line has one fact, and its first letter says which. "f" starts a new file."""
    facts: dict[str, str] = {}
    for line in (*lines, "f"):
        kind, value = line[:1], line[1:]
        if kind == "f":
            if facts.get("a") in ("w", "u") and "D" in facts and "i" in facts:
                yield int(facts["D"], 16), int(facts["i"])
            facts = {}
        facts[kind] = value
