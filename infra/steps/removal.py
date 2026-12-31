"""Taking everything away again that the wizard set up for one server."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Final

from lib import disk_copies, phone_list, rex, servers, shortcut, wake_service
from lib.aws import delete_stack, has_stack
from lib.common import InfraError, parse
from lib.devices import MACHINES
from lib.disk_copies import DiskCopy
from lib.keychain import delete_item, read_item
from lib.launch_agent import LaunchAgent
from lib.screen import insist_on_name
from lib.sync_agent import sync_agent
from lib.tailnet_rules import closed_policy
from lib.tailscale_api import (
    KeyRefusedError,
    ListedDevice,
    NotAllowedError,
    apply_plan,
    make_plan,
)
from lib.watcher import watcher
from pydantic import BaseModel, Field

from steps.apps import address_of
from steps.ask_for_key import KEYS
from steps.cloud import ACCESS, sign_in_if_needed
from steps.context import Context
from steps.last_look import take_a_last_look
from steps.network import CREDENTIALS

GONE: Final = "DELETE_COMPLETE"
ACCESS_CONTROLS: Final = "https://login.tailscale.com/admin/acls"


class StackSummary(BaseModel):
    name: str = Field(alias="StackName")
    status: str = Field(alias="StackStatus")


class StackSummaries(BaseModel):
    stacks: list[StackSummary] = Field(alias="StackSummaries")


@dataclass(frozen=True, slots=True)
class Item:
    what: str
    is_there: Callable[[], bool]
    remove: Callable[[], None]


def device_names(context: Context) -> list[str]:
    server = context.files.server()
    projects = [servers.project_device(server, name) for name in server.projects]
    return [server.name, *projects]


def has_other_servers(context: Context) -> bool:
    text = context.admin()(["cloudformation", "list-stacks"])
    own = context.files.server().stack
    return any(
        stack.name.startswith("sleipnr-") and stack.name != own and stack.status != GONE
        for stack in parse(StackSummaries, text).stacks
    )


def remove_wake_function(context: Context) -> None:
    server = context.files.server()
    delete_stack(context.admin(), wake_service.stack_name(server))
    delete_item(wake_service.KEYCHAIN_ITEM, "-a", server.name)


def has_key(context: Context) -> bool:
    files = context.files
    return files.tailnet_path.exists() and bool(read_item(files.tailnet().keychain))


def key_works(context: Context) -> bool:
    """Also asks for the key now: before anything is deleted, not halfway."""
    try:
        return has_key(context) and bool(context.api())
    except KeyRefusedError:
        return False


def devices_there(context: Context) -> list[ListedDevice]:
    if not key_works(context):
        return []
    names = device_names(context)
    return [device for device in context.api().devices() if device.name in names]


def remove_devices(context: Context) -> None:
    for device in devices_there(context):
        context.api().remove(device)


def addresses_in_rex(context: Context) -> list[str]:
    """Only those that the tailnet still knows. Without an address, you look yourself."""
    projects = context.files.server().projects
    try:
        addresses = [address_of(context, project) for project in projects]
        return [address for address in addresses if rex.knows_host(address)]
    except (InfraError, OSError):
        return []


def forget_in_rex(context: Context) -> None:
    for address in addresses_in_rex(context):
        rex.forget_host(address)


def close_network(context: Context) -> None:
    api = context.api()
    apply_plan(api, make_plan(api, closed_policy(context.files.tailnet())))


def remove_agents(agents: Sequence[LaunchAgent]) -> None:
    for agent in agents:
        agent.remove()


def all_copies(context: Context) -> list[DiskCopy]:
    return disk_copies.copies_with_its_name(context.admin(), context.files.server())


def copy_to_keep(context: Context) -> DiskCopy | None:
    newest = next((copy for copy in all_copies(context) if copy.is_complete), None)
    if newest and context.screen.confirm(
        f"Keep the newest copy of its disk, from {newest}? It holds everything that was "
        "on the server, also its keys. AWS charges for it until you delete it."
    ):
        return newest
    return None


def copies_to_delete(context: Context, kept: DiskCopy | None) -> list[DiskCopy]:
    return [copy for copy in all_copies(context) if kept is None or copy.id != kept.id]


def delete_copies(context: Context, kept: DiskCopy | None) -> None:
    disk_copies.delete_copies(context.admin(), copies_to_delete(context, kept))


def put_files_away(context: Context) -> None:
    files = context.files
    folder = files.folder / f"removed-{files.name}-{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir()
    for path in (files.server_path, files.tailnet_path, files.shared_folder):
        if path.exists():
            path.rename(folder / path.name)


def items(context: Context, kept: DiskCopy | None) -> list[Item]:
    """In this order: what could wake the server goes first, the key goes last."""
    return [*on_your_devices(context), *in_aws(context, kept), *around_it(context)]


def on_your_devices(context: Context) -> list[Item]:
    files, server = context.files, context.files.server()
    waker = watcher(server, files.server_path)
    syncs = [
        sync_agent(server, name, files.server_path) for name in server.sharing_projects
    ]
    return [
        Item(
            "the background programs that sync your shared files. The files stay here",
            lambda: any(sync.file.exists() for sync in syncs),
            partial(remove_agents, syncs),
        ),
        Item(
            "the background program that wakes the server",
            waker.file.exists,
            waker.remove,
        ),
        Item(
            f"{server.name} in Rex on this Mac",
            lambda: bool(addresses_in_rex(context)),
            partial(forget_in_rex, context),
        ),
        Item(
            f"{server.name} in the iPhone's list",
            lambda: any(one.name == server.name for one in phone_list.read().servers),
            partial(phone_list.remove, server.name),
        ),
    ]


def in_aws(context: Context, kept: DiskCopy | None) -> list[Item]:
    """The copies go after the server: if that fails, they are still there."""
    server = context.files.server()
    wake_function = wake_service.stack_name(server)
    schedule = disk_copies.stack_name(server)
    return [
        Item(
            "the wake function in AWS and its secret",
            lambda: has_stack(context.admin(), wake_function),
            partial(remove_wake_function, context),
        ),
        Item(
            "the schedule in AWS that copies its disk every night",
            lambda: has_stack(context.admin(), schedule),
            lambda: delete_stack(context.admin(), schedule),
        ),
        Item(
            f"THE SERVER {server.name}, WITH ITS DISK AND ALL FILES ON IT",
            lambda: has_stack(context.admin(), server.stack),
            lambda: servers.delete(context.admin(), server),
        ),
        Item(
            "the older copies of its disk" if kept else "ALL COPIES OF ITS DISK",
            lambda: bool(copies_to_delete(context, kept)),
            partial(delete_copies, context, kept),
        ),
        Item(
            "the two roles in AWS",
            lambda: (
                has_stack(context.admin(), ACCESS.stack)
                and not has_other_servers(context)
            ),
            lambda: delete_stack(context.admin(), ACCESS.stack),
        ),
    ]


def around_it(context: Context) -> list[Item]:
    """Its network, the key for that, and what this Mac knows about the server."""
    files = context.files
    return [
        Item(
            f"the devices {' and '.join(device_names(context))} in your tailnet",
            lambda: bool(devices_there(context)),
            partial(remove_devices, context),
        ),
        Item(
            "the network rules: afterwards, nothing in the tailnet reaches anything",
            partial(key_works, context),
            partial(close_network, context),
        ),
        Item(
            "the Tailscale key in the Keychain",
            partial(has_key, context),
            lambda: delete_item(files.tailnet().keychain),
        ),
        Item(
            "the config files, which move to a backup folder in private/",
            files.server_path.exists,
            partial(put_files_away, context),
        ),
    ]


def by_hand(context: Context, kept: DiskCopy | None) -> str:
    """What stays behind, and what to do with it."""
    name = context.files.name
    return (
        f"{'' if key_works(context) else needs_the_key(context)}"
        f"{keys_on_github(context)}"
        f"{the_kept_copy(context, kept) if kept else ''}"
        f"If you set up {name} again, leave the rest as it is: setup uses it again, or "
        "replaces it.\n"
        "If you don't, only you can remove these:\n"
        f"  - the shortcut {shortcut.NAME} and its automation on the iPhone, unless "
        "you have other servers\n"
        f"  - {name} in Rex on the iPhone, under Remote Hosts. On this Mac too, if it is "
        "still there\n"
        f"  - the key in Tailscale. This Mac's copy is gone: {CREDENTIALS}"
    )


def keys_on_github(context: Context) -> str:
    """Setup makes new ones, because nobody can read the old ones any more."""
    server = context.files.server()
    accounts = [server.account_of(project) for project in server.projects]
    logins = dict.fromkeys(account.login for account in accounts if account)
    if not logins:
        return ""
    return (
        "The keys for GitHub are gone with the server, but GitHub still accepts them. "
        f"Delete those of this server, signed in as {' and '.join(logins)}. Their "
        f"names start with Sleipnr: {KEYS}\n"
    )


def the_kept_copy(context: Context, kept: DiskCopy) -> str:
    server = context.files.server()
    return (
        f"The copy of its disk from {kept} stays in AWS, and costs money until you "
        "delete it:\n"
        f"  aws ec2 delete-snapshot --snapshot-id {kept.id} --region {server.region} "
        f"--profile {server.admin_profile}\n"
    )


def needs_the_key(context: Context) -> str:
    return (
        "The Tailscale key doesn't work, so only you can remove these:\n"
        f"  - the devices {' and '.join(device_names(context))}, or they block the "
        f"next server with this name: {MACHINES}\n"
        f"  - the network rules: {ACCESS_CONTROLS}\n"
    )


def remove_everything(context: Context) -> None:
    screen = context.screen
    sign_in_if_needed(context)
    take_a_last_look(context)
    kept = copy_to_keep(context)
    found = [item for item in items(context, kept) if item.is_there()]
    hint = by_hand(context, kept)
    screen.say("This deletes:")
    screen.say("\n".join(f"  - {item.what}" for item in found))
    screen.say("There is no way back. Push or copy what you want to keep first.")
    insist_on_name(screen, "delete all this", context.files.name)
    for item in found:
        remove(context, item)
    screen.say(hint)


def remove(context: Context, item: Item) -> None:
    try:
        context.with_new_sign_in(item.remove)
    except NotAllowedError:
        context.screen.missing(f"{item.what}: the key may not do this. See {MACHINES}")
    else:
        context.screen.done(f"removed: {item.what}")
