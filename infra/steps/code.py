"""The step that brings your code to the projects, and the questions about it."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import Final

from lib.common import InfraError
from lib.delivery import deliver, set_author
from lib.facts import Facts
from lib.git import is_address
from lib.named_files import NOTHING
from lib.screen import Screen
from lib.server_config import (
    AccountChoice,
    GitHubAccount,
    Server,
    Source,
    as_account,
)
from lib.sources import SourceError, check_address, find_source, folder_name
from lib.step import NotYetError, Step

from steps.choose_account import choose_account
from steps.choose_files import choose_shared_files
from steps.context import Context

# --- The questions ---


@dataclass(frozen=True, slots=True)
class Code:
    """What you said about one project."""

    sources: tuple[Source, ...] = ()
    # None if you were not asked, because none of it is on GitHub.
    account: AccountChoice | None = None


EMPTY: Final = Code()


def ask_for_code(screen: Screen, project: str, code: Code = EMPTY) -> Code:
    """More than one, because repositories that belong together can share a project."""
    screen.say(
        f"Code for {project}: drag its folder from the Finder into this window, or "
        "paste its Git address. Press Enter to start empty."
    )
    question = f"Where is the code of {project}?"
    while (answer := screen.ask(question, ".+", NOTHING)) != NOTHING:
        try:
            code = _with_more(screen, project, code, answer)
        except InfraError as problem:
            screen.say(str(problem))
            continue
        name = folder_name(code.sources[-1])
        question = f"{name} comes to {project}. Another repository for {project}?"
    return code


def _with_more(screen: Screen, project: str, code: Code, answer: str) -> Code:
    source = find_new_source(answer, project, code.sources)
    choice = choose_account(screen, project, [*code.sources, source], code.account)
    account = as_account(choice)
    if is_address(source.place):
        check_address(source.place, account)
    source = choose_shared_files(screen, source, account)
    return Code((*code.sources, source), choice)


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
    before = Code(tuple(server.sources.get(project, [])), server.github.get(project))
    code = ask_for_code(context.screen, project, before)
    changed: dict[str, object] = {
        "projects": list(dict.fromkeys([*server.projects, project])),
        "sources": {**server.sources, project: list(code.sources)},
    }
    if code.account is not None:
        changed["github"] = {**server.github, project: code.account}
    context.files.save_server(server.model_copy(update=changed))


# --- The step ---


def missing_code(server: Server, facts: Facts) -> list[tuple[str, Source]]:
    return [
        (project, source)
        for project, source in server.code
        if not facts.has_code(project, folder_name(source))
    ]


def other_authors(
    server: Server, facts: Facts
) -> list[tuple[str, Source, GitHubAccount]]:
    """Code on the server that doesn't commit as the project's account yet."""
    return [
        (project, source, account)
        for project, source in server.code
        if (account := server.account_of(project))
        and facts.has_other_author(project, folder_name(source), account)
    ]


def names_of(code: Sequence[tuple[str, Source]]) -> str:
    return ", ".join(f"{folder_name(source)} in {project}" for project, source in code)


def check_code(context: Context) -> str:
    server = context.server()
    if not server.code:
        return "the projects start empty"
    facts = context.facts()
    if missing := missing_code(server, facts):
        raise NotYetError(f"Not on the server yet: {names_of(missing)}.")
    if others := other_authors(server, facts):
        code = [(project, source) for project, source, _account in others]
        raise NotYetError(f"Commits with an old name or email: {names_of(code)}.")
    return names_of(server.code)


def bring_code(context: Context) -> None:
    server, facts = context.server(), context.facts()
    for project, source in missing_code(server, facts):
        deliver(server, project, source)
    for project, source, account in other_authors(server, facts):
        set_author(server, project, source, account)


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Your code",
            "It goes from this Mac to ~/work of each project. The server needs no key.",
            partial(check_code, context),
            partial(bring_code, context),
        ),
    ]
