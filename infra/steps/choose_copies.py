"""The question which of the shared data only goes to the server.

It is for data that a program on this Mac keeps up to date, such as a database. The agent
works with a copy, and nothing that it changes there comes back.
"""

from collections.abc import Sequence
from pathlib import Path

from lib.named_files import NOTHING, find_all_named
from lib.screen import Screen
from lib.server_config import Source
from lib.sources import Ignored, SourceError
from lib.suggestions import is_too_large_to_return


def choose_copies(
    screen: Screen, source: Source, folder: Path, data: list[Ignored]
) -> list[Ignored]:
    """What is too large to come back is one of them without a question."""
    large = [one for one in data if is_too_large_to_return(one)]
    others = [one for one in data if one not in large]
    copies = [*large, *_ask(screen, source, folder, others)]
    if copies:
        screen.say(
            f"Only to the server: {_names(copies)}. It gets each new version once no "
            "program here is writing it any more. That replaces what an agent changed."
        )
    return copies


def is_copied(source: Source, ignored: Ignored) -> bool:
    return {*ignored.ways} <= {*source.copied_files}


def _ask(
    screen: Screen, source: Source, folder: Path, data: list[Ignored]
) -> list[Ignored]:
    if not data:
        return []
    screen.say(
        f"What an agent changes in {_names(data)} comes back to this Mac. A database "
        "that a program here keeps up to date should only go to the server."
    )
    question = "Which of these should only go to the server? Type names, or none."
    default = _names([one for one in data if is_copied(source, one)]) or NOTHING
    while (answer := screen.ask(question, ".+", default)) != NOTHING:
        try:
            return find_all_named(folder, data, answer)
        except SourceError as problem:
            screen.say(str(problem))
    return []


def _names(files: Sequence[Ignored]) -> str:
    return ", ".join(one.name for one in files)
