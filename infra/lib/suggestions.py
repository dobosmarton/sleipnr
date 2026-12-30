"""Which ignored files a project probably needs, and which of them are keys.

Git ignores three kinds of files: keys, data, and what a tool can make again. Only the
first two are worth sharing. Nothing here knows any language or tool by its name.
"""

import re
from collections.abc import Sequence
from itertools import islice
from pathlib import Path
from typing import Final

from lib.git import listed
from lib.shared_folder import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_ONE_WAY_BYTES,
    is_hidden,
    is_plain,
)
from lib.sources import Ignored
from lib.transfer import MAX_BYTES_HERE

# A project can say itself what a second copy of it needs. Some coding agents read this
# file too. It has the same rules as .gitignore.
WISHES: Final = ".worktreeinclude"
SMALL_BYTES: Final = 1024**2
# Tools mark a folder this way if they can make it again: https://bford.info/cachedir
CACHE_MARK: Final = "CACHEDIR.TAG"
KEY: Final = re.compile(
    r"(^|[^a-z])(keys?|secrets?|credentials?|tokens?|passwords?)([^a-z]|$)"
    r"|\.(pem|p12|pfx)$",
    re.IGNORECASE,
)


def suggested(folder: Path, ignored: Sequence[Ignored]) -> list[Ignored]:
    possible = [one for one in ignored if why_not(one) is None]
    if (folder / WISHES).is_file():
        wanted = _wishes(folder)
        return [one for one in possible if wanted.issuperset(_files_of(one))]
    return [one for one in possible if _looks_needed(one)]


def why_not(ignored: Ignored) -> str | None:
    """Why this can't be shared at all."""
    if not all(map(is_plain, ignored.ways)):
        return "a character in its name"
    if any(path.is_symlink() for path in ignored.paths):
        return "a link"
    if ignored.size > MAX_BYTES_HERE:
        return "too large"
    return too_much(_files_of(ignored), MAX_ONE_WAY_BYTES)


def too_much(files: Sequence[Path], most_per_file: int) -> str | None:
    if len(files) > MAX_FILES:
        return "too many files"
    sizes = [file.lstat().st_size for file in files]
    if sum(sizes) > MAX_BYTES_HERE:
        return "too large"
    if any(size > most_per_file for size in sizes):
        return "has a file that is too large"
    return None


def is_too_large_to_return(ignored: Ignored) -> bool:
    """It can still go to the server."""
    return any(file.lstat().st_size > MAX_FILE_BYTES for file in _files_of(ignored))


def files_of_whole(folder: Path) -> list[Path]:
    """What is shared of a whole folder. It stops at one more than are allowed."""
    files = (
        path
        for path in folder.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and not is_hidden(path.relative_to(folder).as_posix())
    )
    return list(islice(files, MAX_FILES + 1))


def is_key(ignored: Ignored) -> bool:
    """It then goes only to the server. That is also right for the settings of tools."""
    if any(map(is_hidden, ignored.ways)):
        return True
    files = [file.relative_to(ignored.folder) for file in _files_of(ignored)]
    return any(KEY.search(part) for file in files for part in file.parts)


def _files_of(ignored: Ignored) -> list[Path]:
    inside = [file for path in ignored.paths for file in path.rglob("*")]
    return [file for file in (*ignored.paths, *inside) if not file.is_dir()]


def _wishes(folder: Path) -> set[Path]:
    rules = ("--others", "--ignored", f"--exclude-from={folder / WISHES}")
    return {folder / name for name in listed(*rules, folder=folder)}


def _looks_needed(ignored: Ignored) -> bool:
    if ignored.size > SMALL_BYTES:
        return False
    first = ignored.paths[0]
    if not first.is_dir():
        return True
    is_settings = first.name.startswith(".")
    is_cache = (first / CACHE_MARK).exists()
    return len(ignored.ways) == 1 and not is_settings and not is_cache
