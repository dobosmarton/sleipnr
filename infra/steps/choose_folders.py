"""The questions about folders that a project shares as a whole, next to its code."""

import shlex
from collections.abc import Sequence
from pathlib import Path

from lib.common import InfraError
from lib.named_files import NOTHING
from lib.screen import Screen
from lib.server_config import Source
from lib.shared_folder import MAX_FILE_BYTES
from lib.sources import SourceError, find_folders, folder_name
from lib.suggestions import files_of_whole, too_much
from rich.filesize import decimal


def choose_folders(
    screen: Screen, project: str, sources: Sequence[Source]
) -> list[Source]:
    """All sources of the project, with its new choice of whole folders."""
    code = [one for one in sources if not one.is_whole]
    before = [one.place for one in sources if one.is_whole]
    screen.say(
        f"This is for data that {project} needs, but that isn't inside its code. Drag "
        "in the folder, or several at once. Everything in it stays the same here and on "
        "the server from now on, except hidden files and links."
    )
    question = f"Which folders does {project} share?"
    default = shlex.join(before) or NOTHING
    while (answer := screen.ask(question, ".+", default)) != NOTHING:
        try:
            folders = find_folders(answer)
            _check_names(project, [*code, *folders])
            _confirm(screen, project, folders)
        except InfraError as problem:
            screen.say(str(problem))
            continue
        return [*code, *folders]
    return code


def _check_names(project: str, sources: Sequence[Source]) -> None:
    names = [folder_name(source) for source in sources]
    for name in names:
        if names.count(name) > 1:
            raise SourceError(f"{project} can have only one folder called {name}.")


def _confirm(screen: Screen, project: str, folders: Sequence[Source]) -> None:
    screen.say(
        "\n".join(map(_describe, folders))
        + "\nThe agent can read all of it, and what it changes comes back to this Mac. So "
        "leave out folders with programs that you start here."
    )
    if not screen.confirm(f"Share this with {project}?"):
        raise SourceError("Then it stays here.")


def _describe(source: Source) -> str:
    files = files_of_whole(Path(source.place))
    if problem := too_much(files, MAX_FILE_BYTES):
        raise SourceError(f"{source.place} can't be shared: {problem}.")
    kinds = ", ".join(sorted({file.suffix or "no ending" for file in files}))
    size = decimal(sum(file.lstat().st_size for file in files))
    return (
        f"  {source.place}\n"
        f"    arrives as ~/work/{folder_name(source)}, {len(files)} files, {size}: {kinds}"
    )
