"""The step that brings your code to the projects, and the questions about it."""

from collections.abc import Sequence
from functools import partial

from lib.common import InfraError
from lib.delivery import deliver
from lib.screen import Screen
from lib.server_config import Source
from lib.sources import SourceError, find_source, folder_name
from lib.step import NotYetError, Step

from steps.choose_files import NOTHING, choose_shared_files
from steps.context import Context

# --- The questions ---


def ask_for_code(
    screen: Screen, project: str, already: Sequence[Source] = ()
) -> list[Source]:
    """More than one, because repositories that belong together can share a project."""
    screen.say(
        f"Code for {project}: drag its folder from the Finder into this window, or "
        "paste its Git address. Press Enter to start empty."
    )
    found = list(already)
    question = f"Where is the code of {project}?"
    while (answer := screen.ask(question, ".+", NOTHING)) != NOTHING:
        try:
            source = find_new_source(answer, project, found)
        except InfraError as problem:
            screen.say(str(problem))
            continue
        found.append(choose_shared_files(screen, source))
        name = folder_name(source)
        question = f"{name} comes to {project}. Another repository for {project}?"
    return found


def find_new_source(answer: str, project: str, already: Sequence[Source]) -> Source:
    source = find_source(answer)
    name = folder_name(source)
    if name in map(folder_name, already):
        raise SourceError(f"{project} already has {name}.")
    return source


def add_project(context: Context) -> None:
    """Ask for more code, for a new project or for one that is already there."""
    server = context.server()
    new = server.next_project
    options = [*server.projects, new]
    context.screen.say(f"{new} would be a new project, apart from the others.")
    project = context.screen.choose("Which project gets the code?", options, new)
    already = server.sources.get(project, [])
    code = ask_for_code(context.screen, project, already)
    changed = {
        "projects": list(dict.fromkeys([*server.projects, project])),
        "sources": {**server.sources, project: code},
    }
    context.files.save_server(server.model_copy(update=changed))


# --- The step ---


def missing_code(context: Context) -> list[tuple[str, Source]]:
    code = context.server().code
    if not code:
        return []
    facts = context.facts()
    return [
        (project, source)
        for project, source in code
        if not facts.has_code(project, folder_name(source))
    ]


def names_of(code: Sequence[tuple[str, Source]]) -> str:
    return ", ".join(f"{folder_name(source)} in {project}" for project, source in code)


def check_code(context: Context) -> str:
    if missing := missing_code(context):
        raise NotYetError(f"Not on the server yet: {names_of(missing)}.")
    return names_of(context.server().code) or "the projects start empty"


def bring_code(context: Context) -> None:
    for project, source in missing_code(context):
        deliver(context.server(), project, source)


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Your code",
            "It goes from this Mac to ~/work of each project. The server needs no key.",
            partial(check_code, context),
            partial(bring_code, context),
        ),
    ]
