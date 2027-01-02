"""Steps in the tailnet: your devices, the key, and the rules."""

import subprocess
from functools import partial
from typing import Final

from lib.common import InfraError, wait_for
from lib.devices import SERVER_TAG, Device, DeviceError, Tailnet, read_tailnet
from lib.screen import insist
from lib.step import NotYetError, Step, WaitingError
from lib.tailnet_config import Config
from lib.tailscale import EndedError, NotAllowedError
from pydantic import SecretStr

from steps.context import Context

CREDENTIALS: Final = "https://console.tailscale.com/admin/settings/trust-credentials"
KEYS: Final = "https://console.tailscale.com/admin/settings/keys"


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
        screen.your_turn(
            "Turn Tailscale on in the app that opened, and sign in if it asks. For a "
            "client's server, use the tailnet that this client invited you to."
        )
    tailnet = wait_for("Tailscale on this Mac", connected_tailnet)
    if not tailnet.phones:
        screen.your_turn(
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
    context.tailnet()
    key = context.tailscale.look_at_key()
    match key.state:
        case "missing":
            return "The wizard has no key for your tailnet yet."
        case "refused":
            return "Tailscale no longer accepts the key."
        case "works" if key.lacks:
            return f"The key may not do this: {', '.join(key.lacks)}."
        case "works":
            return None


def check_key(context: Context) -> str:
    if problem := problem_with_key(context):
        raise NotYetError(problem)
    return "in the Keychain, with all rights it needs"


def make_key(context: Context) -> None:
    screen = context.screen
    screen.your_turn(
        "Tailscale needs your permission once. On the page that opens:\n"
        "  1. Next to API access tokens, click Generate access token. The list there is "
        "still empty.\n"
        "  2. Give it any name, set it to 1 day, and copy it.\n"
        "It can do everything that you can. So the wizard only uses it to make its own "
        "limited key and to delete that key's older versions. Then it deletes the token."
    )
    screen.open_page(KEYS)
    token = screen.ask_secret(
        "Paste the access token and press Enter. Nothing appears while you paste"
    )
    context.tailscale.lend(SecretStr(token))
    try:
        save_limited_key(context)
    except NotAllowedError as error:
        raise InfraError(
            "Your role in this tailnet may not make this key. An owner or admin can."
        ) from error
    finally:
        give_back(context)


def give_back(context: Context) -> None:
    screen = context.screen
    try:
        is_gone = context.tailscale.give_back()
    except EndedError:
        if context.tailscale.end():
            return  # Ctrl-C reached it too, so it gave the token back and told you
        is_gone = False
    if is_gone:
        screen.say("The access token no longer works.")
    else:
        screen.missing(f"Delete the access token yourself, on {KEYS}")


def save_limited_key(context: Context) -> None:
    screen, tailscale = context.screen, context.tailscale
    if not tailscale.has_tag():
        insist(
            screen,
            f"Your tailnet has no {SERVER_TAG} yet, and the key needs it. Add it? It "
            "opens nothing. If your access rules have comments, those get lost.",
        )
        tailscale.add_tag()
    made = tailscale.make_key()
    screen.say("The limited key is in the Keychain.")
    if made.older == "deleted":
        screen.say("The key from an earlier setup is deleted.")
    elif made.older == "stay":
        screen.missing(
            f'Delete older keys "{made.description}" yourself, on {CREDENTIALS}'
        )
    screen.your_turn(
        "macOS asks before each use of the key, also in a moment. Choose Allow, never "
        "Always Allow, or any program on this Mac could use the key."
    )


# --- The rules ---


def check_rules(context: Context) -> str:
    if problem_with_key(context):
        raise WaitingError("This comes after the Tailscale key.")
    if not context.tailscale.names_are_on():
        raise NotYetError("MagicDNS or HTTPS certificates are still off.")
    if context.tailscale.plan():
        raise NotYetError("Tailscale has other rules than the code.")
    return "only your Mac and iPhone can start a connection"


def apply_rules(context: Context) -> None:
    screen, tailscale = context.screen, context.tailscale
    changes = tailscale.plan()
    if changes:
        screen.say("\n".join(changes))
        insist(
            screen,
            "This replaces all access rules of the tailnet. What they don't list is "
            "blocked, also between your own devices. Apply them?",
        )
        tailscale.apply()
    if not tailscale.names_are_on():
        tailscale.turn_on_names()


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
            partial(make_key, context),
        ),
        Step(
            "Network rules",
            "They decide which device may reach what.",
            partial(check_rules, context),
            partial(apply_rules, context),
        ),
    ]
