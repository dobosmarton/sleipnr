"""Steps that let a sleeping server wake up when you open Rex."""

from collections.abc import Mapping
from functools import partial
from typing import Final

from lib import wake_service
from lib.common import wait_until
from lib.step import NotYetError, Step, WaitingError
from lib.wake_service import SHORTCUT, Missing

from steps.context import Context

IN_WORDS: Final[Mapping[Missing, str]] = {
    "function": "There is nothing in AWS yet that can wake the server.",
    "newest function": "AWS has an older version of the wake function.",
    "watcher": "This Mac doesn't wake the server yet.",
    "phone entry": "The iPhone's list doesn't have this server yet.",
    "shortcut": f"The shortcut {SHORTCUT} isn't there yet.",
    "call": "Your iPhone hasn't called in the last 30 days.",
}


def check_mac(context: Context) -> str:
    server = context.server()
    context.renew_sign_in()
    missing = wake_service.missing_on_mac(context.files)
    if missing != "nothing":
        raise NotYetError(IN_WORDS[missing])
    return f"opening Rex on this Mac wakes {server.name}"


def set_up_mac(context: Context) -> None:
    context.with_new_sign_in(partial(wake_service.apply, context.files))
    wake_service.watch(context.files)


def check_shortcut(context: Context) -> str:
    server = context.server()
    require_nothing(wake_service.missing_on_phone(context.files))
    return f"{SHORTCUT} can wake {server.name}"


def add_shortcut(context: Context) -> None:
    def is_added() -> bool:
        return wake_service.missing_on_phone(context.files) == "nothing"

    wake_service.prepare_phone(context.files)
    if is_added():
        return
    context.screen.your_turn(
        "The Shortcuts app opened. Click Add Shortcut. iCloud brings it to the iPhone."
    )
    wait_until("the shortcut", is_added)


def check_automation(context: Context) -> str:
    server = context.server()
    context.renew_sign_in()
    require_nothing(wake_service.missing_call(context.files))
    return f"your iPhone has called to wake {server.name}"


def require_nothing(missing: Missing) -> None:
    """The iPhone calls the same function as the Mac, so that comes first."""
    if missing == "function":
        raise WaitingError("This comes after waking from the Mac.")
    if missing != "nothing":
        raise NotYetError(IN_WORDS[missing])


def explain_automation(context: Context) -> None:
    context.screen.your_turn(
        "Apple lets only you do this part.\n"
        "Once per iPhone, for all servers:\n"
        "  1. Open Shortcuts and tap Automation, then +.\n"
        "  2. Choose App, then Rex, and tick Is Opened.\n"
        "  3. Choose Run Immediately, then Next.\n"
        f"  4. Choose {SHORTCUT}.\n"
        "Once per server:\n"
        f"  5. In the library, tap {SHORTCUT} and choose Always Allow. That question "
        "shows the secrets of your servers, so never share a picture of it.\n"
        "  6. If it doesn't ask: the first tap can still use an old list. Wait a minute "
        "and tap again."
    )
    wait_until(
        "a call from your iPhone",
        lambda: wake_service.missing_call(context.files) == "nothing",
    )


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Waking from the Mac",
            "The server sleeps when nobody uses it. A small function in AWS can start "
            "this one server, and nothing else.",
            partial(check_mac, context),
            partial(set_up_mac, context),
        ),
        Step(
            "The iPhone shortcut",
            "It calls the same function. iCloud brings it the addresses it needs.",
            partial(check_shortcut, context),
            partial(add_shortcut, context),
        ),
        Step(
            "The iPhone automation",
            "It runs the shortcut each time you open Rex.",
            partial(check_automation, context),
            partial(explain_automation, context),
        ),
    ]
