"""Which of the files that Git ignores somebody means by the names they type."""

from collections.abc import Sequence
from pathlib import Path
from typing import Final

from lib.sources import Ignored, SourceError, ignored_inside
from lib.suggestions import why_not

# What to type instead of a name.
NOTHING: Final = "none"


def find_named(folder: Path, ignored: list[Ignored], name: str) -> Ignored:
    """By the name in the table, or by the way to something in one of these folders."""
    for one in ignored:
        if name == one.name or name in one.ways:
            return one
    if found := ignored_inside(folder, ignored, name):
        return found
    raise SourceError(f"{name} isn't one of these files.")


def find_all_named(folder: Path, ignored: list[Ignored], answer: str) -> list[Ignored]:
    """With commas between the names."""
    names = [name.strip().removesuffix("/") for name in answer.split(",")]
    found = [find_named(folder, ignored, name) for name in names if name]
    check_possible(found)
    return list(dict.fromkeys(found))


def check_possible(files: Sequence[Ignored]) -> None:
    for one in files:
        if problem := why_not(one):
            raise SourceError(f"{one.name} can't be shared: {problem}.")
