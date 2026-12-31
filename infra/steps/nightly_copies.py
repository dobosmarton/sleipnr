"""The step that lets AWS copy the server's disk every night."""

from datetime import UTC, datetime
from functools import partial

from lib import disk_copies
from lib.aws import Aws, delete_stack, deploy_template, has_stack, matches_code
from lib.prices import PRICE_LIST_REGION, describe_copy_price
from lib.screen import insist
from lib.step import NotYetError, Step

from steps.context import Context


def check_copies(context: Context) -> str:
    wanted = context.server().nightly_copies
    if wanted is None:
        raise NotYetError("Not asked yet: whether AWS copies the disk every night.")
    return check_schedule(context) if wanted else check_nothing_is_left(context)


def check_schedule(context: Context) -> str:
    aws, server = context.admin(), context.server()
    if not matches_code(aws, disk_copies.template(server)):
        raise NotYetError("AWS doesn't copy the disk yet, or in an older way.")
    copies, now = disk_copies.copies_of(aws, server), datetime.now(UTC)
    if disk_copies.overdue(copies, now):
        raise NotYetError(
            f"There are copies from more than {disk_copies.KEEP} days ago."
        )
    return disk_copies.describe(disk_copies.read_schedule(aws, server), copies, now)


def check_nothing_is_left(context: Context) -> str:
    aws, server = context.admin(), context.server()
    if has_stack(aws, disk_copies.stack_name(server)):
        raise NotYetError("AWS still copies the disk every night.")
    if disk_copies.copies_of(aws, server):
        raise NotYetError("There are still copies, and AWS charges for them.")
    return "none, as you chose"


def set_up_copies(context: Context) -> None:
    wanted = context.server().nightly_copies
    if wanted is None:
        wanted = ask_once(context)
    if wanted:
        make_copies(context)
    else:
        stop_copies(context)


def ask_once(context: Context) -> bool:
    """The answer goes into the config file, where you can change it."""
    server = context.server()
    price = describe_copy_price(Aws(server.admin_profile, PRICE_LIST_REGION), server)
    context.screen.say(
        f"AWS would keep the last {disk_copies.KEEP} copies, encrypted and in your own "
        "account. They hold everything on the server, also its keys. So a key that you "
        f"replace stays in them for up to {disk_copies.KEEP} days.\n{price}"
    )
    wanted = context.screen.confirm("Let AWS copy the disk every night?")
    changed = server.model_copy(update={"nightly_copies": wanted})
    context.files.save_server(changed)
    return wanted


def make_copies(context: Context) -> None:
    server = context.server()
    context.with_new_sign_in(
        lambda: deploy_template(context.admin(), disk_copies.template(server))
    )
    copies = disk_copies.copies_of(context.admin(), server)
    old = disk_copies.overdue(copies, datetime.now(UTC))
    disk_copies.delete_copies(context.admin(), old)


def stop_copies(context: Context) -> None:
    server, aws = context.server(), context.admin()
    stack = disk_copies.stack_name(server)
    copies = disk_copies.copies_of(aws, server)
    if not copies and not has_stack(aws, stack):
        return
    insist(
        context.screen,
        f"Stop the nightly copies, and delete the {len(copies)} that are there?",
    )
    context.with_new_sign_in(lambda: delete_stack(context.admin(), stack))
    disk_copies.delete_copies(aws, copies)


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "Nightly copies",
            "Work that isn't pushed exists only on the server's disk. With a copy, you "
            "can go back to an earlier day.",
            partial(check_copies, context),
            partial(set_up_copies, context),
        ),
    ]
