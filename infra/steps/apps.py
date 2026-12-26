"""Steps for the agent and the apps: Claude's sign-in, and Rex on the Mac and iPhone."""

import os
import subprocess
import sys
from functools import partial
from typing import Final

from lib import rex
from lib.common import InfraError, wait_until
from lib.devices import find_project, online_server, read_tailnet
from lib.remote import open_terminal
from lib.servers import project_device
from lib.step import NotYetError, Step, WaitingError

from steps.context import Context

# Programs that keep what their terminals show. The token appears on the screen once.
KEEPS_OUTPUT: Final = {"REX_BLOCK": "a Rex terminal", "CLAUDECODE": "Claude Code"}


# --- Claude ---


def check_claude(context: Context) -> str:
    facts, projects = context.facts(), context.server().projects
    missing = [project for project in projects if not facts.has_claude(project)]
    if missing:
        raise NotYetError(f"Not signed in yet: {', '.join(missing)}.")
    return f"signed in for {', '.join(projects)}"


def refuse_recorded_terminal() -> None:
    for variable, program in KEEPS_OUTPUT.items():
        if variable in os.environ:
            raise InfraError(
                f"Claude shows its token on the screen, and {program} saves what it "
                "shows. Run the same command in a normal terminal, such as Terminal."
            )
    if not sys.stdin.isatty():
        raise InfraError("This step needs a normal terminal.")


def sign_in_claude(context: Context) -> None:
    refuse_recorded_terminal()
    server, facts = context.server(), context.facts()
    for project in server.projects:
        if facts.has_claude(project):
            continue
        context.screen.say(
            f"{project}: open the link that appears and approve. Then copy the token "
            "from this window and paste it where it asks. The wizard never sees it."
        )
        device = online_server(read_tailnet(), server.name)
        if not open_terminal(device, project, ["sleipnr-claude-login"]):
            raise InfraError(f"{project} is not signed in. Run the same command again.")


# --- Rex ---


def address_of(context: Context, project: str) -> str:
    name = project_device(context.server(), project)
    device = find_project(context.network(), name)
    if device is None:
        raise WaitingError(f"This comes after {project} has joined.")
    return f"https://{device.dns_name.rstrip('.')}"


def check_mac_app(context: Context) -> str:
    projects = context.server().projects
    for project in projects:
        if not rex.knows_host(address_of(context, project)):
            raise NotYetError(f"It doesn't know {project} yet.")
    return f"knows {', '.join(projects)}"


def connect_mac_app(context: Context) -> None:
    screen = context.screen
    subprocess.run(["open", "-a", str(rex.APP)], check=True)
    screen.wait_for_enter(
        "In Rex, open Settings > General > Client Info and turn Remote Control off. "
        "Otherwise an agent on the server could use the app."
    )
    for project in context.server().projects:
        address = address_of(context, project)
        if rex.knows_host(address):
            continue
        subprocess.run(["/usr/bin/pbcopy"], input=address, text=True, check=True)
        screen.say(
            f"The address of {project} is copied. In Rex, open Settings > Remote Hosts "
            "> Add Remote Host, and paste it."
        )
        wait_until(f"{project} in Rex", partial(rex.knows_host, address))


def check_phone_app(context: Context) -> str:
    facts, projects = context.facts(), context.server().projects
    for project in projects:
        if not facts.phone_was_here(project):
            raise NotYetError(f"It hasn't opened {project} yet.")
    return f"has opened {', '.join(projects)}"


def connect_phone_app(context: Context) -> None:
    screen, facts = context.screen, context.facts()
    screen.wait_for_enter(
        "On the iPhone, install Rex from the App Store. In its settings, under "
        "General, turn Remote Control off."
    )
    for project in context.server().projects:
        if facts.phone_was_here(project):
            continue
        address = address_of(context, project)
        rex.show_pairing_code(address)
        screen.say(f"Scan this in Rex on the iPhone and open {project}.")
        wait_until("your iPhone", partial(rex.phone_is_connected, address))


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Claude",
            "Each project uses your Claude subscription, with a token of its own.",
            partial(check_claude, context),
            partial(sign_in_claude, context),
        ),
        Step(
            "Rex on this Mac",
            "Rex shows the sessions on the server.",
            partial(check_mac_app, context),
            partial(connect_mac_app, context),
        ),
        Step(
            "Rex on your iPhone",
            "The same sessions, on the phone.",
            partial(check_phone_app, context),
            partial(connect_phone_app, context),
        ),
    ]
