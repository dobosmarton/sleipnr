"""Steps in the tailnet: your devices, the key, and the rules."""

import subprocess
from functools import partial
from typing import Final

from lib.common import wait_for
from lib.devices import Device, DeviceError, Tailnet, read_tailnet
from lib.keychain import read_item, save_guarded_item
from lib.screen import insist
from lib.step import NotYetError, Step, WaitingError
from lib.tailnet_rules import Config, build_policy
from lib.tailscale_api import KeyRefusedError, apply_plan, make_plan

from steps.context import Context

CREDENTIALS: Final = "https://console.tailscale.com/admin/settings/trust-credentials"
RIGHTS: Final = (
    "Policy File, Feature Settings, Networking Settings, DNS and Devices Core"
)
KEY_ID: Final = r"[A-Za-z0-9]+"


# --- Your devices ---


def connected_tailnet() -> Tailnet | None:
    try:
        return read_tailnet()
    except DeviceError:
        return None


def check_devices(context: Context) -> str:
    tailnet = connected_tailnet()
    if tailnet is None:
        raise NotYetError("Tailscale isn't connected on this Mac.")
    if not tailnet.phones:
        raise NotYetError("Your iPhone isn't in the tailnet yet.")
    if not context.files.tailnet_path.exists():
        raise NotYetError("The addresses of your devices aren't saved yet.")
    config = context.tailnet()
    if config.mac != tailnet.this_mac.address:
        raise NotYetError("This Mac has another address than the saved one.")
    if config.phone not in [phone.address for phone in tailnet.phones]:
        raise NotYetError("Your iPhone has another address than the saved one.")
    if not {*context.server().projects} <= {*config.projects}:
        raise NotYetError("The rules don't list all projects of the server.")
    return "this Mac and your iPhone"


def pick_phone(context: Context, phones: list[Device]) -> Device:
    if len(phones) == 1:
        return phones[0]
    names = {phone.name: phone for phone in phones}
    return names[context.screen.choose("Which iPhone?", [*names], phones[0].name)]


def save_devices(context: Context) -> None:
    screen = context.screen
    if connected_tailnet() is None:
        subprocess.run(["open", "-a", "Tailscale"], check=True)
        screen.say(
            "Turn Tailscale on in the app that opened, and sign in if it asks. For a "
            "client's server, use the tailnet that this client invited you to."
        )
    tailnet = wait_for("Tailscale on this Mac", connected_tailnet)
    if not tailnet.phones:
        screen.say(
            "On the iPhone, install Tailscale from the App Store. Sign in with the "
            "same account and turn it on."
        )

    def phones() -> list[Device] | None:
        return read_tailnet().phones or None

    phone = pick_phone(context, wait_for("your iPhone", phones))
    path, server = context.files.tailnet_path, context.server()
    old = context.files.tailnet() if path.exists() else None
    context.files.save_tailnet(
        Config(
            keychain=old.keychain if old else f"sleipnr-tailscale-{server.name}",
            login=tailnet.login,
            mac=tailnet.this_mac.address,
            phone=phone.address,
            projects={
                **dict.fromkeys(server.projects, ""),
                **(old.projects if old else {}),
            },
        )
    )


# --- The key ---


def problem_with_key(context: Context) -> str | None:
    if read_item(context.tailnet().keychain) is None:
        return "The wizard has no key for your tailnet yet."
    try:
        missing = context.api().missing_rights()
    except KeyRefusedError:
        return "Tailscale no longer accepts the key."
    return f"The key may not do this: {', '.join(missing)}." if missing else None


def check_key(context: Context) -> str:
    if problem := problem_with_key(context):
        raise NotYetError(problem)
    return "in the Keychain, with all rights it needs"


def save_key(context: Context) -> None:
    screen = context.screen
    screen.open_page(CREDENTIALS)
    screen.say(
        f"Create an OAuth credential there. Give it Write for {RIGHTS}. It asks for a "
        "tag: choose tag:server. If there is no such tag, first create it under "
        "Access controls > Tags, with yourself as its owner."
    )
    client_id = screen.ask("Paste the client ID", KEY_ID)
    secret = screen.ask_secret("Paste the client secret. It stays hidden")
    save_guarded_item(context.tailnet().keychain, client_id, secret)
    context.forget_key()
    screen.say(
        "Saved. macOS asks before each use. Choose Allow, never Always Allow, or any "
        "program on this Mac could use the key."
    )


# --- The rules ---


def check_rules(context: Context) -> str:
    if problem_with_key(context):
        raise WaitingError("This comes after the Tailscale key.")
    api = context.api()
    if not api.names_are_on():
        raise NotYetError("MagicDNS or HTTPS certificates are still off.")
    if make_plan(api, build_policy(context.tailnet())).changes:
        raise NotYetError("Tailscale has other rules than the code.")
    return "only your Mac and iPhone can start a connection"


def apply_rules(context: Context) -> None:
    screen, api = context.screen, context.api()
    plan = make_plan(api, build_policy(context.tailnet()))
    if plan.changes:
        screen.say("\n".join(plan.changes))
        insist(
            screen,
            "This replaces all access rules of the tailnet. What they don't list is "
            "blocked, also between your own devices. Apply them?",
        )
        apply_plan(api, plan)
    if not api.names_are_on():
        api.turn_on_names()


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Your devices",
            "Your Mac and iPhone reach the server over a private network, Tailscale.",
            partial(check_devices, context),
            partial(save_devices, context),
        ),
        Step(
            "Tailscale key",
            "With a key, the wizard sets the network rules and approves the server.",
            partial(check_key, context),
            partial(save_key, context),
        ),
        Step(
            "Network rules",
            "They decide which device may reach what.",
            partial(check_rules, context),
            partial(apply_rules, context),
        ),
    ]
