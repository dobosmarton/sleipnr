"""What ./sleipnr restore does first: put an earlier copy of the disk back."""

from collections.abc import Sequence

from lib import disk_copies, servers
from lib.disk_copies import DiskCopy, DiskCopyError, moment
from lib.disk_restore import put_back
from lib.project_sync import start_over
from lib.screen import Screen, insist_on_name
from lib.sync_agent import sync_agent

from steps.cloud import sign_in_if_needed
from steps.context import Context


def restore(context: Context) -> None:
    sign_in_if_needed(context)
    copy = choose(context.screen, complete_copies(context))
    explain(context, copy)
    insist_on_name(context.screen, "do this", context.server().name)
    go_back_to(context, copy)


def complete_copies(context: Context) -> list[DiskCopy]:
    server = context.server()
    found = disk_copies.copies_of(context.admin(), server)
    copies = [copy for copy in found if copy.is_complete]
    if not copies:
        raise DiskCopyError(f"There is no copy of {server.name}'s disk yet.")
    return copies


def choose(screen: Screen, copies: Sequence[DiskCopy]) -> DiskCopy:
    rows = {str(number): copy for number, copy in enumerate(copies, start=1)}
    screen.say("\n".join(f"  {number}  {copy}" for number, copy in rows.items()))
    return rows[screen.choose("Which copy do you want back?", [*rows], "1")]


def explain(context: Context, copy: DiskCopy) -> None:
    context.screen.say(
        f"All of {context.server().name} goes back to {moment(copy.made)}: the files, "
        "commits and conversations of every project, and its keys. What runs there now "
        "is closed. Shared files stay as they are on this Mac.\n"
        "First, AWS copies the disk as it is now. To undo this, run it again and choose "
        "that copy.\n"
        "If it stops halfway, run ./sleipnr setup. Until then, no files are synced."
    )


def go_back_to(context: Context, copy: DiskCopy) -> None:
    server = context.server()
    disk_copies.make_copy(context.admin(), server)
    stop_syncing(context)
    put_back(context.admin(), server, copy)
    servers.wait_until_back(server)
    context.screen.done(f"{server.name} is back at {moment(copy.made)}")


def stop_syncing(context: Context) -> None:
    """The older files on that disk must not replace the newer ones on this Mac.

    Setup starts the background programs again.
    """
    server = context.server()
    for project in server.sharing_projects:
        sync_agent(server, project, context.files.server_path).remove()
        start_over(context.files, project)
