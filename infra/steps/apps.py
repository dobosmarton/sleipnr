"""Steps for the agent and the apps: Claude's sign-in, and Rex on the Mac and iPhone."""

import os
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from typing import Final

from lib import rex
from lib.common import InfraError, WaitError, wait_until
from lib.devices import find_project, online_server, read_tailnet
from lib.remote import open_terminal
from lib.servers import project_device
from lib.step import NotYetError, Step, WaitingError

from steps.context import Context

# Programs that keep what their terminals show. The token appears on the screen once.
KEEPS_OUTPUT: Final = {
    "REX_BLOCK": "a Rex terminal",
    "CLAUDECODE": "Claude Code",
    "PARADEV_TERMINAL_ID": "Paradev",
}
CONNECTS_WITHIN_MINUTES: Final = 0.25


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
        context.screen.your_turn(
            f"{project}: open the link that appears and approve. Then copy the token "
            "from this window and paste it where it asks. The wizard never sees it."
        )
        device = online_server(read_tailnet(), server.name)
        if not open_terminal(device, project, ["sleipnr-claude-login"]):
            raise InfraError(f"{project} is not signed in. Run the same command again.")


# --- Rex ---


@dataclass(frozen=True, slots=True)
class App:
    platform: rex.Platform
    name: str
    setting: str


MAC: Final = App("macos", "this Mac", "Settings > General > Client Info")
PHONE: Final = App("ios", "the iPhone", "Settings > General")


def address_of(context: Context, project: str) -> str:
    name = project_device(context.server(), project)
    device = find_project(context.network(), name)
    if device is None:
        raise WaitingError(f"This comes after {project} has joined.")
    return f"https://{device.dns_name.rstrip('.')}"


def check_mac_app(context: Context) -> str:
    context.require_awake()
    projects = context.server().projects
    for project in projects:
        address = address_of(context, project)
        if not rex.answers(address):
            raise NotYetError(f"{project} doesn't answer yet.")
        if not rex.is_connected(MAC.platform, address):
            raise NotYetError(f"It isn't connected to {project}, or it is closed.")
    if rex.is_connected(MAC.platform) and not rex.refuses_actions(MAC.platform):
        raise NotYetError("Remote Control is on: an agent on the server could use it.")
    return f"is connected to {', '.join(projects)}"


def keep_agents_out(context: Context, app: App, address: str | None = None) -> None:
    """An agent on the server could otherwise use the app, and paste your clipboard."""
    if rex.refuses_actions(app.platform, address):
        return
    context.screen.your_turn(
        f"In Rex on {app.name}, open {app.setting} and turn Remote Control off. "
        "Otherwise an agent on the server could use the app. Leave Rex open."
    )
    is_off = partial(rex.refuses_actions, app.platform, address)
    wait_until("Remote Control to be off", is_off)


def connect_mac_app(context: Context) -> None:
    subprocess.run(["open", "-a", str(rex.APP)], check=True)
    wait_until("the Rex app", partial(rex.is_connected, MAC.platform))
    keep_agents_out(context, MAC)
    for project in context.server().projects:
        address = address_of(context, project)
        wait_until(f"{project} to answer", partial(rex.answers, address))
        if not connects_by_itself(address):
            add_to_mac_app(context, project, address)


def connects_by_itself(address: str) -> bool:
    """The app does so for every host in its own list. So wait a moment, and see."""
    is_connected = partial(rex.is_connected, MAC.platform, address)
    with suppress(WaitError):
        wait_until("Rex to connect", is_connected, CONNECTS_WITHIN_MINUTES)
        return True
    return False


def add_to_mac_app(context: Context, project: str, address: str) -> None:
    """You paste the address: "rex hosts add" never reaches the app."""
    subprocess.run(["pbcopy"], input=address, text=True, check=True)
    context.screen.your_turn(
        f"Add {project} to Rex on this Mac:\n"
        "  1. If macOS asks whether your terminal may control Rex, click Allow.\n"
        "  2. Rex opens the window Add Remote Host. Paste the address with Cmd-V, and "
        f"confirm. The wizard has copied it for you:\n     {address}\n"
        "Rex closes the window when you switch to another app. It opens again when you "
        "go back to Rex. If it doesn't, click the session name at the top left of Rex "
        "and choose Add Remote Host."
    )
    is_connected = partial(rex.is_connected, MAC.platform, address)
    with rex.add_host_window():
        wait_until(f"Rex to open {project}", is_connected)


def check_phone_app(context: Context) -> str:
    facts, projects = context.facts(), context.server().projects
    for project in projects:
        if not facts.phone_was_here(project):
            raise NotYetError(f"It hasn't opened {project} yet.")
    return f"has opened {', '.join(projects)}"


def connect_phone_app(context: Context) -> None:
    facts = context.facts()
    for project in context.server().projects:
        if facts.phone_was_here(project):
            continue
        address = address_of(context, project)
        rex.show_pairing_code(address)
        context.screen.your_turn(
            f"Scan the code above with Rex on the iPhone, and open {project}. If it is "
            "still in Rex from an earlier setup, just open it. If you don't have Rex "
            "there yet, install it from the App Store first."
        )
        wait_until("your iPhone", partial(rex.is_connected, PHONE.platform, address))
        keep_agents_out(context, PHONE, address)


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
