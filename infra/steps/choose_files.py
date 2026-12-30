"""The questions about files that Git ignores: which of them a project gets as well."""

import shlex
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Final

from lib.common import InfraError
from lib.git import is_address
from lib.progress import working
from lib.screen import Screen
from lib.server_config import GitHubAccount, Source
from lib.sources import (
    STAND_IN,
    Ignored,
    SourceError,
    find_copy,
    find_files,
    folder_name,
    ignored_files,
    ignored_inside,
    is_same_repository,
    origin_of,
    tracked_at,
)
from lib.suggestions import is_key, suggested, why_not
from rich.filesize import decimal

NOTHING: Final = "none"
ALL: Final = "all"
THE_MARKED_ONES: Final = "marked"


def choose_shared_files(
    screen: Screen, source: Source, account: GitHubAccount | None
) -> Source:
    if is_address(source.place):
        return _choose_for_address(screen, source, account)
    return _choose_from_list(screen, source, Path(source.place))


# --- For a Git address ---


def _choose_for_address(
    screen: Screen, source: Source, account: GitHubAccount | None
) -> Source:
    """It has no ignored files. This Mac can have them, in a copy or by themselves."""
    name = folder_name(source)
    screen.say(
        "Files that Git ignores, such as keys and data, aren't at this address. To give "
        f"{name} some from this Mac, drag one of these into this window:\n"
        "  its folder, to choose from a list\n"
        "  or only a file, such as .env. Several at once are fine"
    )
    question = f"Which folder or file on this Mac is for {name}?"
    default = _answer_before(source)
    while (answer := screen.ask(question, ".+", default)) != NOTHING:
        try:
            if files := find_files(source.place, answer):
                return _with_only(screen, source, files, account)
            folder = _find_folder(screen, source, answer)
        except InfraError as problem:
            screen.say(str(problem))
            continue
        here = source.model_copy(update={"folder": str(folder)})
        return _choose_from_list(screen, here, folder)
    nothing: dict[str, object] = {
        "folder": None,
        "private_files": [],
        "shared_files": [],
    }
    return source.model_copy(update=nothing)


def _answer_before(source: Source) -> str:
    """With it, Enter keeps what is shared."""
    folder = source.folder_here
    if folder is None:
        return NOTHING
    files = [folder / name for name in source.private_files]
    is_from_list = (
        source.shared_files
        or is_same_repository(origin_of(folder), source.place)
        or any(file.is_dir() for file in files)
    )
    if is_from_list or not files:
        return str(folder)
    return shlex.join(map(str, files))


def _find_folder(screen: Screen, source: Source, answer: str) -> Path:
    folder = find_copy(source.place, answer)
    if not origin_of(folder) and not screen.confirm(
        f"{folder} doesn't say where it comes from. Is it really {folder_name(source)}?"
    ):
        raise SourceError("Then its files stay here.")
    return folder


def _with_only(
    screen: Screen,
    source: Source,
    files: list[Ignored],
    account: GitHubAccount | None,
) -> Source:
    """These files need not be ignored, so an agent's changes to them never come back.

    One of them could be a program that you start here.
    """
    _check_possible(files)
    _check_not_limited(files)
    folder = _only_folder(files)
    _check_untracked(source, files, account)
    _explain_only(screen, source, files)
    _warn_of_other_project(screen, source, folder)
    if not screen.confirm(f"Share this with {folder_name(source)}?"):
        raise SourceError("Then it stays here.")
    only: dict[str, object] = {
        "folder": str(folder),
        "private_files": [one.name for one in files],
        "shared_files": [],
    }
    return source.model_copy(update=only)


def _check_not_limited(files: list[Ignored]) -> None:
    for one in files:
        if one.name.endswith(STAND_IN):
            full = one.name.removesuffix(STAND_IN)
            raise SourceError(
                f"Drag in {full} instead. The server then gets {one.name}."
            )


def _only_folder(files: list[Ignored]) -> Path:
    folder, *others = {one.folder for one in files}
    if others:
        raise SourceError("These are in different places. Drag in files of one folder.")
    return folder


def _explain_only(screen: Screen, source: Source, files: list[Ignored]) -> None:
    name = folder_name(source)
    rows = [
        f"  {one.paths[0]}\n    arrives as ~/work/{name}/{one.name}, {_one_way(one)}"
        for one in files
    ]
    screen.say(
        "\n".join(["From now on, this is all that is shared:", *rows])
        + "\nIt never comes back, and the agent can read it."
    )


def _warn_of_other_project(screen: Screen, source: Source, folder: Path) -> None:
    origin = origin_of(folder)
    if origin and not is_same_repository(origin, source.place):
        screen.say(f"Careful: {folder} belongs to another project, {origin}.")


def _check_untracked(
    source: Source, files: list[Ignored], account: GitHubAccount | None
) -> None:
    """The server can hide a new file from Git, but not one that Git already keeps."""
    with working("Looking at what Git keeps there"):
        tracked = tracked_at(source.place, account)
    for one in files:
        if one.name in tracked:
            raise SourceError(
                f"Git keeps {one.name} at {source.place}, so your version could be "
                "published with the code. Remove it from Git there first."
            )


# --- From the list of what Git ignores ---


def _choose_from_list(screen: Screen, source: Source, folder: Path) -> Source:
    """What is shared already stays marked. Otherwise, the marks are a suggestion."""
    with working("Looking at the files"):
        ignored = ignored_files(folder)
        marked = _shared_before(source, folder, ignored) or suggested(folder, ignored)
        rows = [*ignored, *(one for one in marked if one not in ignored)]
        table = "\n".join(_row(one, marked) for one in rows)
    if not rows:
        return source.model_copy(update={"private_files": [], "shared_files": []})
    screen.say(
        "Git ignores these files, so the code arrives without them. What you share is "
        "the same here and on the server from now on:\n"
        f"{table}\n"
        "Keys only go to the server, and never come back. The agent can read everything "
        "that you share. Leave out what can be made again on the server."
    )
    chosen = _ask_for_files(screen, folder, ignored, marked)
    return _with_shared(source, chosen)


def _shared_before(
    source: Source, folder: Path, ignored: list[Ignored]
) -> list[Ignored]:
    """Without what is gone on this Mac, or no longer ignored."""
    found: dict[Ignored, None] = {}
    for name in source.shared.names:
        with suppress(SourceError):
            found[_find(folder, ignored, name)] = None
    return list(found)


def _find(folder: Path, ignored: list[Ignored], name: str) -> Ignored:
    """By the name in the table, or by the way to something in one of these folders."""
    for one in ignored:
        if name == one.name or name in one.ways:
            return one
    if found := ignored_inside(folder, ignored, name):
        return found
    raise SourceError(f"{name} isn't one of these files.")


def _row(ignored: Ignored, marked: Sequence[Ignored]) -> str:
    is_marked = ignored in marked
    name = f"{ignored.name}/" if ignored.paths[0].is_dir() else ignored.name
    count = len(ignored.ways)
    places = f" in {count} places" if count > 1 else ""
    sign = "✓" if is_marked else " "
    way = ""
    if problem := why_not(ignored):
        way = f"can't be shared: {problem}"
    elif is_marked:
        way = _direction(ignored)
    return f"  {sign} {decimal(ignored.size):>10}  {name}{places}  {way}".rstrip()


def _direction(ignored: Ignored) -> str:
    return _one_way(ignored) if is_key(ignored) else "both ways"


def _one_way(ignored: Ignored) -> str:
    limited = f"{ignored.name}{STAND_IN}"
    if (ignored.folder / limited).is_file():
        return f"only to the server, which gets {limited} instead"
    return "only to the server"


def _ask_for_files(
    screen: Screen, folder: Path, ignored: list[Ignored], marked: list[Ignored]
) -> list[Ignored]:
    question = (
        "Which do you share? Press Enter for the marked ones. Or type names with "
        "commas between them, all, or none."
    )
    default = THE_MARKED_ONES if marked else NOTHING
    while True:
        answer = screen.ask(question, ".+", default)
        if answer == THE_MARKED_ONES:
            return marked
        if answer == NOTHING:
            return []
        if answer == ALL:
            return [one for one in ignored if why_not(one) is None]
        try:
            return _find_all(folder, ignored, answer)
        except SourceError as problem:
            screen.say(str(problem))


def _find_all(folder: Path, ignored: list[Ignored], answer: str) -> list[Ignored]:
    names = [name.strip().removesuffix("/") for name in answer.split(",")]
    found = list(dict.fromkeys(_find(folder, ignored, name) for name in names if name))
    _check_possible(found)
    return found


def _check_possible(files: Sequence[Ignored]) -> None:
    for one in files:
        if problem := why_not(one):
            raise SourceError(f"{one.name} can't be shared: {problem}.")


def _with_shared(source: Source, chosen: Sequence[Ignored]) -> Source:
    keys = [way for one in chosen if is_key(one) for way in one.ways]
    others = [way for one in chosen if not is_key(one) for way in one.ways]
    return source.model_copy(update={"private_files": keys, "shared_files": others})
