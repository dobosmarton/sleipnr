"""Steps on this Mac: the tools, and the questions about the new server."""

import shutil
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Final

from lib import rex
from lib.common import InfraError
from lib.screen import insist
from lib.server_config import Server
from lib.step import NotYetError, Step

from steps.choose_account import choose_account, projects_without_choice
from steps.code import ask_for_code
from steps.context import Context, run_in_terminal

# Memory is what a coding agent runs out of first.
SIZES: Final = {"small": "t4g.medium", "medium": "t4g.large", "large": "t4g.xlarge"}
DISK_GIB: Final = 80
MOST_PROJECTS: Final = 9


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    # A command, or the full path of an app.
    place: str
    homebrew: tuple[str, ...]

    def is_there(self) -> bool:
        return shutil.which(self.place) is not None or Path(self.place).is_dir()


TOOLS: Final = (
    Tool("AWS CLI", "aws", ("awscli",)),
    Tool("Tailscale", "tailscale", ("--cask", "tailscale-app")),
    Tool("Rex", str(rex.APP), ("--cask", "rex-app")),
    # It builds the program that runs on the server.
    Tool("Go", "go", ("go",)),
)


def missing_tools() -> list[Tool]:
    return [tool for tool in TOOLS if not tool.is_there()]


def check_tools() -> str:
    if missing := missing_tools():
        names = " and ".join(tool.name for tool in missing)
        raise NotYetError(f"Missing: {names}.")
    return ", ".join(tool.name for tool in TOOLS)


def install_tools(context: Context) -> None:
    if shutil.which("brew") is None:
        context.screen.open_page("https://brew.sh")
        raise InfraError("Install Homebrew first. Then run the same command again.")
    missing = missing_tools()
    names = " and ".join(tool.name for tool in missing)
    insist(context.screen, f"Install {names} with Homebrew?")
    for tool in missing:
        if not run_in_terminal(["brew", "install", *tool.homebrew]):
            raise InfraError(f"Homebrew could not install {tool.name}.")


def check_answers(context: Context) -> str:
    if not context.files.server_path.exists():
        raise NotYetError("A few questions. Press Enter to take the suggestion.")
    server = context.server()
    if unasked := projects_without_choice(server):
        names = " and ".join(unasked)
        raise NotYetError(f"Not asked yet: which GitHub account {names} uses.")
    return f"{', '.join(server.projects)} on {server.name}, {server.instance_type}"


def ask_what_is_missing(context: Context) -> None:
    if context.files.server_path.exists():
        ask_for_accounts(context)
    else:
        ask_questions(context)


def ask_for_accounts(context: Context) -> None:
    """For a server that was set up before the wizard asked this."""
    server = context.server()
    new = {
        project: choose_account(context.screen, project, server.sources[project])
        for project in projects_without_choice(server)
    }
    changed = {"github": {**server.github, **new}}
    context.files.save_server(server.model_copy(update=changed))


def ask_questions(context: Context) -> None:
    screen = context.screen
    count = screen.ask("How many projects?", f"[1-{MOST_PROJECTS}]", "1")
    projects = [f"p{number}" for number in range(1, int(count) + 1)]
    code = {project: ask_for_code(screen, project) for project in projects}
    screen.say("small has 4 GB of memory, medium 8 GB and large 16 GB.")
    size = screen.choose("How big?", list(SIZES), "medium")
    region = screen.ask("Which AWS region?", r"[a-z]{2}-[a-z]+-[0-9]", "eu-north-1")
    profile = screen.ask(
        "What should your AWS sign-in be called on this Mac?", r"[\w-]+", "sleipnr"
    )
    server = Server(
        name=context.files.name,
        profile=f"{profile}-deploy",
        admin_profile=profile,
        region=region,
        instance_type=SIZES[size],
        disk_gib=DISK_GIB,
        projects=projects,
        sources={project: list(one.sources) for project, one in code.items()},
        github={
            project: one.account
            for project, one in code.items()
            if one.account is not None
        },
    )
    context.files.save_server(server)


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Tools on this Mac",
            "The wizard needs a few programs.",
            check_tools,
            partial(install_tools, context),
        ),
        Step(
            "Your answers",
            "They go into a file in private/, which never leaves this Mac.",
            partial(check_answers, context),
            partial(ask_what_is_missing, context),
        ),
    ]
