"""Steps for the server itself, and for the projects on it."""

from collections.abc import Callable
from functools import partial
from typing import Final

from lib import servers
from lib.approval import Approver, Expected
from lib.aws import NEVER_CREATED, Aws, describe, find_stack, matches_code
from lib.common import parse, wait_for, wait_until
from lib.devices import SERVER_TAG, find_project, find_server, read_tailnet
from lib.prices import PRICE_LIST_REGION, describe_price
from lib.screen import insist
from lib.step import NotYetError, Step
from lib.tailnet_rules import build_policy
from lib.tailscale_api import ListedDevice, apply_plan, make_plan
from pydantic import BaseModel, Field

from steps.context import Context
from steps.network import trust_only

# The newest version with long-term support. A change here only affects new servers.
UBUNTU: Final = (
    "/aws/service/canonical/ubuntu/server/26.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
)


# --- The server ---


class SavedValue(BaseModel):
    value: str = Field(alias="Value")


class SavedParameter(BaseModel):
    parameter: SavedValue = Field(alias="Parameter")


def check_server(context: Context) -> str:
    aws, server = context.aws(), context.server()
    stack = find_stack(aws, server.stack)
    if stack is None:
        raise NotYetError(f"{server.name} doesn't exist yet.")
    if stack.status == NEVER_CREATED:
        raise NotYetError("AWS could not create the server the last time.")
    if stack.status.endswith("_IN_PROGRESS"):
        raise NotYetError("AWS is still working on the server.")
    servers.check_firewall(aws, stack)
    # An existing server is never changed here: that could restart or even replace it.
    if matches_code(aws, servers.template(aws, server)):
        return f"{server.name} exists, and nothing can reach it from the internet"
    return f"{server.name} exists. The code has changed since: see server.py plan"


def find_image(aws: Aws) -> str:
    text = aws(["ssm", "get-parameter", "--name", UBUNTU])
    return parse(SavedParameter, text).parameter.value


def wait_until_settled(aws: Aws, stack_name: str) -> None:
    def is_settled() -> bool:
        stack = find_stack(aws, stack_name)
        return stack is None or not stack.status.endswith("_IN_PROGRESS")

    if not is_settled():
        wait_until("AWS to finish", is_settled)


def create_server(context: Context) -> None:
    screen, aws, server = context.screen, context.aws(), context.server()
    wait_until_settled(aws, server.stack)
    stack = find_stack(aws, server.stack)
    if stack and stack.status == NEVER_CREATED:
        # Such a stack is empty: AWS has already deleted what it had created.
        insist(screen, "Remove what is left of the failed try, and try again?")
        servers.delete(aws, server)
    elif stack:
        return
    if server.image is None:
        server = server.model_copy(update={"image": find_image(context.admin())})
        context.files.save_server(server)
    screen.say(f"AWS would create:\n{describe(servers.plan(aws, server))}")
    price = describe_price(Aws(server.admin_profile, PRICE_LIST_REGION), server)
    screen.say(f"{server.name} costs {price}")
    insist(screen, f"Create {server.name}? AWS charges for it from now on.")
    trust_only(context, [])  # what was tested on an older server says nothing here
    servers.apply(aws, server)


# --- Waking it for the next steps ---


def check_awake(context: Context) -> str:
    server = context.server()
    if not servers.is_running(context.aws(), server):
        raise NotYetError(f"{server.name} is asleep.")
    return f"{server.name} is running"


def wake(context: Context) -> None:
    server = context.server()
    insist(context.screen, f"Start {server.name}? AWS charges for it while it runs.")
    servers.start(context.aws(), server)


# --- Joining the tailnet ---


def is_it_yours(context: Context) -> Callable[[ListedDevice], bool]:
    def ask(device: ListedDevice) -> bool:
        since = f" since {device.created:%d %B, %H:%M} UTC" if device.created else ""
        return context.screen.confirm(
            f"{device.name} has been waiting for approval{since}. Did you sign it in?"
        )

    return ask


def check_joined(context: Context) -> str:
    server = context.server()
    device = find_server(context.network(), server.name)
    if device is None:
        raise NotYetError(f"{server.name} isn't in your tailnet yet.")
    if not device.online and servers.is_running(context.aws(), server):
        raise NotYetError(f"{server.name} is running, but Tailscale can't reach it.")
    return f"{server.name} is in your tailnet, with {SERVER_TAG}"


def join(context: Context) -> None:
    server = context.server()
    expected = Expected(server.name, tags=(SERVER_TAG,))
    approver = Approver.before_sign_in(context.api(), expected)
    if approver.approve_earlier(is_it_yours(context)):
        wait_for(
            f"{server.name} to join",
            lambda: find_server(read_tailnet(), server.name),
        )
        return
    servers.join(context.aws(), server, approver.approve_newcomer)


# --- The software ---


def check_software(context: Context) -> str:
    server = context.server()
    _, setup_id = servers.setup_script(server)
    facts = context.facts()
    if not facts.has_a_setup:
        raise NotYetError("Not all software is installed yet.")
    if not facts.is_set_up(setup_id):
        raise NotYetError(
            "The server still has an older setup. That goes on working, and "
            "./sleipnr setup updates it."
        )
    return "Rex, Claude Code, the project accounts and the sleep timer"


def install_software(context: Context) -> None:
    servers.set_up(context.server())


# --- The projects ---


def check_projects(context: Context) -> str:
    server, config = context.server(), context.tailnet()
    tailnet = context.network()
    for project in server.projects:
        device = find_project(tailnet, servers.project_device(server, project))
        if device is None:
            raise NotYetError(f"{project} isn't in your tailnet yet.")
        if config.projects.get(project) != device.address:
            raise NotYetError(f"The network rules don't know {project} yet.")
    return ", ".join(server.projects)


def connect_projects(context: Context) -> None:
    server = context.server()
    for project in server.projects:
        config = context.tailnet()
        name = servers.project_device(server, project)
        expected = Expected(name, owner=config.login)
        approver = Approver.before_sign_in(context.api(), expected)
        approver.approve_earlier(is_it_yours(context))
        device = servers.connect_project(server, project, approver.approve_newcomer)
        projects = {**config.projects, project: device.address}
        context.files.save_tailnet(config.model_copy(update={"projects": projects}))
    # You agreed to the rules before. This only adds the addresses of your projects.
    api = context.api()
    plan = make_plan(api, build_policy(context.tailnet()))
    if plan.changes:
        apply_plan(api, plan)


def final_check(context: Context) -> None:
    servers.check(context.aws(), context.server())


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "The server",
            "One server in AWS, in a network of its own that nothing can enter.",
            partial(check_server, context),
            partial(create_server, context),
        ),
        Step(
            "Awake",
            "The next steps need a running server.",
            partial(check_awake, context),
            partial(wake, context),
            only_in_setup=True,
        ),
        Step(
            "Joining your network",
            "A page opens where you connect the server. The wizard then approves it.",
            partial(check_joined, context),
            partial(join, context),
        ),
        Step(
            "Software",
            "This takes a few minutes. Tailscale may ask you to confirm your sign-in.",
            partial(check_software, context),
            partial(install_software, context),
        ),
        Step(
            "Projects",
            "Each project gets its own Rex. You connect each one, on its own page.",
            partial(check_projects, context),
            partial(connect_projects, context),
        ),
    ]
