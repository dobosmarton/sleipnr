"""Wake a paused server when you open Rex, without signing in to AWS.

  uv run infra/wake.py plan    private/dev1.json   show what AWS would change; changes nothing
  uv run infra/wake.py apply   private/dev1.json   create or update the wake function in AWS
  uv run infra/wake.py renew   private/dev1.json   the same with a new secret; the old one stops working
  uv run infra/wake.py phone   private/dev1.json   give your iPhone the shortcut that wakes the server
  uv run infra/wake.py watch   private/dev1.json   from now on, wake the server when Rex opens on this Mac
  uv run infra/wake.py unwatch private/dev1.json   stop doing that
  uv run infra/wake.py now     private/dev1.json   wake the server

The secret is made here and kept in the macOS Keychain. AWS only gets its hash.
The full guide is in infra/README.md.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Final

from lib import phone_list, shortcut, wake_service
from lib.aws import describe, plan_template
from lib.common import ConfigError, exit_code, read_config
from lib.server_config import Server
from lib.wake_service import NO_SECRET, Access
from lib.watcher import watcher

APPLIED: Final = "Applied. Next, run watch for this Mac and phone for your iPhone."


def prepare_phone(server: Server) -> None:
    """iCloud brings the list and the shortcut to your iPhone."""
    phone_list.save(server.name, wake_service.ready_access(server))
    shortcut.offer()
    print("Click Add Shortcut in the Shortcuts app, or Replace if you have it already.")


def update_phone(server: Server) -> None:
    """After a new secret, the iPhone needs it too. Only if it wakes this server."""
    if any(entry.name == server.name for entry in phone_list.read().servers):
        phone_list.save(server.name, wake_service.ready_access(server))
        print(f"Now tap {shortcut.NAME} on your iPhone. {shortcut.OLD_LIST_HINT}")


def run(arguments: Sequence[str]) -> None:
    if len(arguments) != 2:
        raise ConfigError(__doc__ or "")
    command, path = arguments
    server = read_config(Server, Path(path))
    match command:
        case "plan":
            aws = wake_service.signed_in(server)
            access = wake_service.find_access(server) or Access(secret=NO_SECRET)
            wanted = wake_service.template(aws, server, access.secret)
            print(describe(plan_template(aws, wanted)))
        case "apply":
            access = wake_service.find_access(server) or wake_service.new_access()
            wake_service.apply(wake_service.signed_in(server), server, access)
            update_phone(server)
            print(APPLIED)
        case "renew":
            access = wake_service.new_access()
            wake_service.apply(wake_service.signed_in(server), server, access)
            update_phone(server)
            print(APPLIED)
        case "phone":
            prepare_phone(server)
        case "watch":
            wake_service.ready_access(server)
            watcher(server, Path(path)).install()
            print(f"From now on, opening Rex on this Mac wakes {server.name}.")
        case "unwatch":
            watcher(server, Path(path)).remove()
            print(f"Opening Rex on this Mac no longer wakes {server.name}.")
        case "now":
            print(wake_service.wake_up(wake_service.ready_access(server)))
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    raise SystemExit(exit_code(run))
