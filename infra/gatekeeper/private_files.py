"""Finds the private and shared files of a project in what the agent wants to push.

By name, and by contents: a copy with another name is still private. It can't find a value
that was pasted into another file.
"""

import hashlib
import os
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Final

from lib.shared_folder import EVERYTHING, Shared, is_part_of

from gatekeeper.mirror import NewFile

CHUNK_BYTES: Final = 1024**2
LENGTH_OF_SHA1: Final = 40


def private_among(paths: Iterable[str], shared: Shared) -> set[str]:
    """By name. These are the paths in the folder that shares."""
    return {path for path in paths if is_part_of(path, shared.names)}


def copies_among(
    new: Sequence[NewFile], work: Path, shared: Mapping[str, Shared]
) -> set[str]:
    """By contents. Only files of the same size are read, because there can be many."""
    # All empty files are the same, and say nothing.
    paths = {one.id: one.path for one in new if one.size}
    sizes = {one.size for one in new if one.size}
    # A repository has either short or long IDs, so this is only one.
    lengths = {len(one.id) for one in new}
    ids = {
        _git_id(file, length)
        for file in _files_of(work, shared)
        if file.stat().st_size in sizes
        for length in lengths
    }
    return {path for one, path in paths.items() if one in ids}


def _files_of(work: Path, shared: Mapping[str, Shared]) -> Iterator[Path]:
    for folder, lists in shared.items():
        for name in lists.names:
            place = work / folder if name == EVERYTHING else work / folder / name
            if _is_real_file(place):
                yield place
            for parent, _folders, files in os.walk(place, onerror=_stop):
                yield from filter(_is_real_file, (Path(parent, one) for one in files))


def _is_real_file(place: Path) -> bool:
    return place.is_file() and not place.is_symlink()


def _stop(error: OSError) -> None:
    """A folder that can't be read would look like one without private files."""
    if not isinstance(error, (FileNotFoundError, NotADirectoryError)):
        raise error


def _git_id(file: Path, length: int) -> str:
    """The name that Git gives to these contents."""
    known = hashlib.new("sha1" if length == LENGTH_OF_SHA1 else "sha256")
    known.update(f"blob {file.stat().st_size}\0".encode())
    with file.open("rb") as contents:
        while chunk := contents.read(CHUNK_BYTES):
            known.update(chunk)
    return known.hexdigest()
