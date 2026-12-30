"""The step that keeps the files you share the same on this Mac and on the server."""

from functools import partial
from typing import Final

from lib import servers
from lib.common import InfraError, wait_until
from lib.comparison import describe
from lib.devices import online_server, read_tailnet
from lib.door_test import possible_misuse
from lib.facts import Facts
from lib.launch_agent import LaunchAgent
from lib.progress import working
from lib.project_sync import compare_now, shared_list, sync_now
from lib.screen import insist
from lib.server_config import Server
from lib.step import NotYetError, Step, below_each_other
from lib.sync_agent import sync_agent

from steps.context import Context
from steps.network import trust_only

SETTLES_WITHIN_MINUTES: Final = 5


# --- Looking ---


def check_files(context: Context) -> str:
    server, facts = context.server(), context.facts()
    projects = server.sharing_projects
    stale = [agent for agent in agents_to_remove(context) if agent.file.exists()]
    tested = {*context.tailnet().tested_file_accounts}
    if stale or projects_with_older_list(facts, server) or not tested <= {*projects}:
        raise NotYetError("The server doesn't know your newest choice yet.")
    if not projects:
        return "nothing is shared. To change that, run ./sleipnr files"
    if not facts.ssh_is_limited:
        raise NotYetError("Tailscale on the server still allows more than it should.")
    if {*projects} != tested:
        raise NotYetError("This Mac may not exchange files in the background yet.")
    if not all(agent_of(context, project).is_installed() for project in projects):
        raise NotYetError("The program that does this isn't running on this Mac.")
    return below_each_other(compared(context, project) for project in projects)


def compared(context: Context, project: str) -> str:
    results = compare_now(context.files, project)
    if any(result.different for result in results.values()):
        raise NotYetError(f"Not all files of {project} are the same yet.")
    return ", ".join(
        f"{folder} in {project}: {describe(result)}"
        for folder, result in results.items()
    )


def projects_with_older_list(facts: Facts, server: Server) -> list[str]:
    """A project that never shared anything has no list, and needs none."""
    return [
        project
        for project in server.projects
        if not facts.shares(project, shared_list(server, project))
        and (server.sharing(project) or facts.has_list(project))
    ]


def agent_of(context: Context, project: str) -> LaunchAgent:
    return sync_agent(context.server(), project, context.files.server_path)


def agents_to_remove(context: Context) -> list[LaunchAgent]:
    """Of projects that share nothing any more."""
    server = context.server()
    return [
        agent_of(context, project)
        for project in server.projects
        if project not in server.sharing_projects
    ]


# --- Doing ---


def share_files(context: Context) -> None:
    server, facts = context.server(), context.facts()
    for project in projects_with_older_list(facts, server):
        servers.share(server, project)
    for agent in agents_to_remove(context):
        agent.remove()
    tested = context.tailnet().tested_file_accounts
    trust_only(context, [one for one in tested if one in server.sharing_projects])
    if not server.sharing_projects:
        return
    if not facts.ssh_is_limited:
        # Tests from before say nothing about a server that isn't limited now.
        trust_only(context, [])
        with working("Restarting Tailscale on the server"):
            servers.restart_tailscale(server)
    for project in server.sharing_projects:
        if project not in context.tailnet().tested_file_accounts:
            test_file_account(context, project)
        sync_all(context, project)
        agent_of(context, project).install()


def test_file_account(context: Context, project: str) -> None:
    """Without your confirmation, this Mac may only do what was tested here."""
    insist(
        context.screen,
        f"To sync in the background, this Mac needs access to {project}'s shared files "
        "without asking you every 12 hours. An account that can do nothing else is used "
        "for that, and the wizard tests it first. Terminals still ask you. Allow it?",
    )
    device = online_server(read_tailnet(), context.server().name)
    with working(f"Testing what {project}'s file account can do"):
        misuse = possible_misuse(device, project, context.confirm)
    if misuse:
        raise InfraError(
            f"{project}'s file account does not refuse this: {', '.join(misuse)}. So "
            "this Mac didn't get the access, and its files aren't synced."
        )
    trust_only(context, [*context.tailnet().tested_file_accounts, project])
    context.screen.done("It refuses commands, terminals, tunnels and all other files")


def sync_all(context: Context, project: str) -> None:
    def is_same() -> bool:
        results = sync_now(context.files, project, context.screen.say)
        return not any(result.different for result in results.values())

    wait_until(f"the files of {project}", is_same, SETTLES_WITHIN_MINUTES)


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Shared files",
            "Keys and data that Git ignores are the same on this Mac and on the server.",
            partial(check_files, context),
            partial(share_files, context),
        ),
    ]
