"""Steps that let a sleeping server wake up when you open Rex."""

from functools import partial

from lib import phone_list, shortcut, wake_service
from lib.aws import matches_code
from lib.common import wait_until
from lib.step import NotYetError, Step, WaitingError
from lib.wake_service import Access
from lib.watcher import watcher

from steps.context import Context


def check_mac(context: Context) -> str:
    server, admin = context.server(), context.admin()
    access = wake_service.find_access(server)
    if access is None or not access.address:
        raise NotYetError("There is nothing in AWS yet that can wake the server.")
    if not matches_code(admin, wake_service.template(admin, server, access.secret)):
        raise NotYetError("AWS has an older version of the wake function.")
    if not watcher(server, context.files.server_path).is_installed():
        raise NotYetError("This Mac doesn't wake the server yet.")
    return f"opening Rex on this Mac wakes {server.name}"


def set_up_mac(context: Context) -> None:
    server = context.server()
    access = wake_service.find_access(server) or wake_service.new_access()
    context.with_new_sign_in(
        lambda: wake_service.apply(context.admin(), server, access)
    )
    watcher(server, context.files.server_path).install()


def known_access(context: Context) -> Access:
    access = wake_service.find_access(context.server())
    if access is None or not access.address:
        raise WaitingError("This comes after waking from the Mac.")
    return access


def check_shortcut(context: Context) -> str:
    server = context.server()
    if not phone_list.holds(server.name, known_access(context)):
        raise NotYetError("The iPhone's list doesn't have this server yet.")
    if not shortcut.is_installed():
        raise NotYetError(f"The shortcut {shortcut.NAME} isn't there yet.")
    return f"{shortcut.NAME} can wake {server.name}"


def add_shortcut(context: Context) -> None:
    server = context.server()
    phone_list.save(server.name, wake_service.ready_access(server))
    if shortcut.is_installed():
        return
    shortcut.offer()
    context.screen.your_turn(
        "The Shortcuts app opened. Click Add Shortcut. iCloud brings it to the iPhone."
    )
    wait_until("the shortcut", shortcut.is_installed)


def phone_has_called(context: Context) -> bool:
    server = context.server()
    return wake_service.has_called(context.admin(), server, "iPhone")


def check_automation(context: Context) -> str:
    known_access(context)
    if not phone_has_called(context):
        raise NotYetError("Your iPhone hasn't called in the last 30 days.")
    return f"your iPhone has called to wake {context.server().name}"


def explain_automation(context: Context) -> None:
    context.screen.your_turn(
        "Apple lets only you do this part.\n"
        "Once per iPhone, for all servers:\n"
        "  1. Open Shortcuts and tap Automation, then +.\n"
        "  2. Choose App, then Rex, and tick Is Opened.\n"
        "  3. Choose Run Immediately, then Next.\n"
        f"  4. Choose {shortcut.NAME}.\n"
        "Once per server:\n"
        f"  5. In the library, tap {shortcut.NAME} and choose Always Allow. That question "
        "shows the secrets of your servers, so never share a picture of it.\n"
        f"  6. If it doesn't ask: {shortcut.OLD_LIST_HINT}"
    )
    wait_until("a call from your iPhone", partial(phone_has_called, context))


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
