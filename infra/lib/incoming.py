"""What this Mac takes back from a project. An agent can put anything into a shared folder.

So nothing comes in that could run or change how a program here behaves. The names were
already checked by Shared.may_come_back, which refuses hidden files.
"""

import unicodedata
from collections.abc import Collection
from pathlib import PurePosixPath
from typing import Final

from lib.shared_folder import Shared, is_part_of

# How programs begin: a script, then those of Linux, macOS and Windows.
PROGRAM_STARTS: Final = (
    b"#!",
    b"\x7fELF",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"MZ",
)


def problem_with_name(name: str, shared: Shared, known: Collection[str]) -> str | None:
    """Why this file may not come in. known are the files that are here already."""
    if not shared.may_come_back(name):
        return "it isn't shared in this direction"
    if any(_is_inside(one, name) or _is_inside(name, one) for one in known):
        return "a file and a folder have the same name"
    if name in known or name in shared.both_ways:
        return None
    if _as_this_mac_sees_it(name) in map(_as_this_mac_sees_it, known):
        return "this Mac can't tell its name from another one"
    if _kind(name) not in {_kind(one) for one in _same_folder(name, shared, known)}:
        return "this folder had no such kind of file before"
    return None


def is_program(contents: bytes) -> bool:
    return contents.startswith(PROGRAM_STARTS)


def _is_inside(name: str, folder: str) -> bool:
    return name != folder and is_part_of(name, (folder,))


def _as_this_mac_sees_it(name: str) -> str:
    """macOS takes names for the same if only upper and lower case differ."""
    return unicodedata.normalize("NFC", name).casefold()


def _kind(name: str) -> str:
    return PurePosixPath(name).suffix.lower()


def _same_folder(name: str, shared: Shared, known: Collection[str]) -> list[str]:
    folders = [one for one in shared.both_ways if is_part_of(name, (one,))]
    return [one for one in known if is_part_of(one, tuple(folders))]
