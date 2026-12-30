"""The step that gives each project's gatekeeper the keys for its repositories on GitHub."""

from collections.abc import Sequence
from functools import partial
from pathlib import Path

from gatekeeper.key_check import NO_KEY_YET
from lib.git import is_address
from lib.github import repository_at
from lib.key_store import (
    NewKey,
    SavedKey,
    look_at_keys,
    save_repositories,
    try_connection,
)
from lib.progress import working
from lib.server_config import Server, Source
from lib.sources import address_of, folder_name
from lib.step import NotYetError, Step, below_each_other
from pydantic import SecretStr

from steps.ask_for_key import Need, ask_for_key
from steps.context import Context

# --- Looking ---


def needs(server: Server, saved: Sequence[SavedKey]) -> list[Need]:
    """Code without an account needs none: everyone can read it, or nobody here can."""
    return [
        Need(project, repository, folder_name(source), account)
        for project, source in server.code
        if not source.without_key
        and (account := server.account_of(project))
        and (repository := _repository_of(project, source, saved))
    ]


def _repository_of(
    project: str, source: Source, saved: Sequence[SavedKey]
) -> str | None:
    """If you deleted the folder on this Mac, the server still knows the repository."""
    if is_address(source.place) or Path(source.place).exists():
        return repository_at(address_of(source))
    known = {(one.project, one.folder): one.repository for one in saved}
    return known.get((project, folder_name(source)))


def problem_with(need: Need, saved: Sequence[SavedKey]) -> str:
    """Empty if the key is there and works."""
    known = {(one.project, one.repository): one for one in saved}
    key = known.get((need.project, need.repository))
    if key is None:
        return NO_KEY_YET
    return need.wrong_owner(key.login) or key.problem


def has_older_list(
    project: str, wanted: Sequence[Need], saved: Sequence[SavedKey]
) -> bool:
    """Whether the server has other repositories for this project than it should."""
    known = {one.repository: one.folder for one in saved if one.project == project}
    return folders_of(project, wanted) != known


def folders_of(project: str, wanted: Sequence[Need]) -> dict[str, str]:
    return {one.repository: one.folder for one in wanted if one.project == project}


def check_keys(context: Context) -> str:
    server = context.server()
    context.require_awake()
    saved = look_at_keys(server, context.confirm)
    wanted = needs(server, saved)
    problems = [
        f"The key for {need.repository} in {need.project}: {problem}."
        for need in wanted
        if (problem := problem_with(need, saved))
    ]
    if problems:
        raise NotYetError(below_each_other(problems))
    if any(has_older_list(project, wanted, saved) for project in server.projects):
        raise NotYetError("The server doesn't know your newest choice yet.")
    if not saved:
        return "no project needs one"
    return below_each_other(_described(one) for one in saved)


def _described(key: SavedKey) -> str:
    until = f"until {key.expires}" if key.expires else "without an end"
    return f"{key.project} can work on {key.repository} as {key.login}, {until}"


# --- Doing ---


def give_keys(context: Context) -> None:
    server = context.server()
    saved = look_at_keys(server, context.confirm)
    wanted = needs(server, saved)
    for need in wanted:
        if not problem_with(need, saved):
            continue
        key = ask_for_key(context.screen, server.name, need)
        if key is None:
            leave_without_key(context, need)
        else:
            hand_over(server, need, key, folders_of(need.project, wanted))
    update_lists(context)


def hand_over(
    server: Server, need: Need, key: SecretStr, folders: dict[str, str]
) -> None:
    """At once, because GitHub shows a key only one time."""
    save_repositories(server, need.project, folders, NewKey(need.repository, key))
    with working(f"Connecting {need.project} to {need.repository}"):
        try_connection(server, need.project, need.repository)


def leave_without_key(context: Context, need: Need) -> None:
    server = context.server()
    sources = [
        one.model_copy(update={"without_key": True})
        if not one.is_whole and folder_name(one) == need.folder
        else one
        for one in server.sources[need.project]
    ]
    changed = {"sources": {**server.sources, need.project: sources}}
    context.files.save_server(server.model_copy(update=changed))
    context.screen.say(
        f"{need.project} gets no key for {need.repository}. To be asked again, take "
        f'"without_key" out of {context.files.server_path}.'
    )


def update_lists(context: Context) -> None:
    """Also takes the key away from a project that shouldn't have it any more."""
    server = context.server()
    saved = look_at_keys(server, context.confirm)
    wanted = needs(server, saved)
    for project in server.projects:
        if has_older_list(project, wanted, saved):
            save_repositories(server, project, folders_of(project, wanted))


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "GitHub keys",
            "With a key, an agent can push branches and open pull requests. A gatekeeper "
            "on the server holds it, so the agent never sees it.",
            partial(check_keys, context),
            partial(give_keys, context),
        ),
    ]
