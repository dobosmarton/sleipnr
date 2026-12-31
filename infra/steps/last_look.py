"""What exists only on a server, shown and fetched before the server is deleted."""

from collections.abc import Mapping

from lib import servers
from lib.common import InfraError
from lib.comparison import Result, describe
from lib.progress import working
from lib.project_sync import sync_now
from lib.server_config import Server
from lib.unsaved_work import find_unsaved_work

from steps.context import AsleepError, Context


def take_a_last_look(context: Context) -> None:
    server = context.files.server()
    offer_to_wake(context)
    for project in server.projects:
        show_unsaved_work(context, project)
    context.screen.say(
        "Files that Git ignores are not in this list, unless they are shared."
    )
    for project in server.sharing_projects:
        fetch_last_changes(context, project)


def offer_to_wake(context: Context) -> None:
    """Only a server that runs can say what exists nowhere else."""
    server = context.files.server()
    try:
        context.require_awake()
    except AsleepError:
        if context.screen.confirm(
            f"{server.name} is asleep. Start it, to look for work that exists only "
            "there? AWS charges for it while it runs."
        ):
            start_if_possible(context, server)
    except InfraError:
        return  # it never joined, so there is nobody to ask


def start_if_possible(context: Context, server: Server) -> None:
    """You may be removing it because it doesn't start any more."""
    try:
        servers.start(context.aws(), server)
    except InfraError as problem:
        context.screen.missing(f"{server.name} didn't start: {problem}")


def show_unsaved_work(context: Context, project: str) -> None:
    screen, server = context.screen, context.files.server()
    try:
        context.require_awake()
        with working(f"Looking for work that only {server.name} has, in {project}"):
            found = find_unsaved_work(server, project, context.confirm)
    except InfraError as problem:
        screen.missing(f"{project} may have work that exists only there: {problem}")
        return
    if found:
        rows = "\n".join(f"     {line}" for line in found)
        screen.missing(f"Only on {server.name}, in {project}:\n{rows}")
    else:
        screen.done(f"Nothing in {project} exists only on {server.name}")


def fetch_last_changes(context: Context, project: str) -> None:
    """What the agents wrote into shared files, before the only copy of it is deleted."""
    try:
        context.require_awake()
        with working(f"Fetching the last changes of {project}'s shared files"):
            results = sync_now(context.files, project, context.screen.say)
    except InfraError as problem:
        context.screen.missing(
            f"The last changes of {project}'s shared files may be missing here: "
            f"{problem}\nTo fetch them first, stop here, open Rex to wake the "
            "server, and run this again."
        )
    else:
        show_what_is_left(context, results)


def show_what_is_left(context: Context, results: Mapping[str, Result]) -> None:
    for folder, result in results.items():
        if result.different or result.refused:
            context.screen.missing(
                f"Not everything of {folder} is here. What is only on the server will "
                f"be gone: {describe(result)}"
            )
        else:
            context.screen.done(f"The shared files of {folder} are all here")
