"""Set up a server from nothing, one step at a time.

  ./sleipnr setup   [NAME]   go through every step, and skip what is already done
  ./sleipnr add     [NAME]   add a project or more code, then do the same
  ./sleipnr files   [NAME]   choose the keys and data to share, then do the same
  ./sleipnr restore [NAME]   put an earlier copy of the disk back, then do the same
  ./sleipnr status  [NAME]   show the same steps, and change nothing
  ./sleipnr remove  [NAME]   delete the server and everything around it

You can stop at any time with Ctrl-C. The next run looks at what is there and continues.
The full guide is in infra/README.md.
"""

import sys
from collections.abc import Callable, Sequence
from typing import Final

from lib.common import ConfigError, exit_code
from lib.config_files import ConfigFiles, known_servers
from lib.facts import open_no_page
from lib.remote import confirm_in_browser
from lib.screen import Screen, Terminal
from lib.step import Step, set_up, show_status
from steps import (
    apps,
    cloud,
    code,
    github_keys,
    mac,
    machine,
    network,
    nightly_copies,
    shared_files,
    waking,
)
from steps.choose_again import choose_again
from steps.code import add_project
from steps.context import Context
from steps.removal import remove_everything
from steps.restore import restore

NAME: Final = r"[a-z][a-z0-9-]{0,30}"
STOPPED_BY_CTRL_C: Final = 130


def all_steps(context: Context) -> list[Step]:
    server = (mac, cloud, network, machine)
    projects = (code, github_keys, shared_files, apps, waking)
    parts = (*server, *projects, nightly_copies)
    return [step for part in parts for step in part.steps(context)]


def pick_server(screen: Screen, given: Sequence[str]) -> str:
    known = known_servers()
    match given, known:
        case [name], _:
            return name
        case [], [only]:
            return only
        case [], []:
            screen.say(
                "One server is for all projects of one client. Anyone can look up its "
                "name on the internet, but not connect to it. So name its purpose, such "
                "as personal or studio, and not the client."
            )
            return screen.ask("What should the server be called?", NAME, "dev1")
        case [], _:
            return screen.choose("Which server?", known, known[0])
        case _:
            raise ConfigError(__doc__ or "")


def open_server(given: Sequence[str], confirm: Callable[[str], None]) -> Context:
    screen = Terminal()
    return Context(screen, ConfigFiles(pick_server(screen, given)), confirm)


def open_existing(given: Sequence[str], confirm: Callable[[str], None]) -> Context:
    context = open_server(given, confirm)
    if not context.files.server_path.exists():
        raise ConfigError(f"There is no {context.files.name} yet. Run ./sleipnr setup.")
    return context


def set_up_server(context: Context) -> None:
    screen = context.screen
    set_up(all_steps(context), screen)
    screen.heading("Final check")
    machine.final_check(context)
    screen.say(f"{context.files.name} is ready. Open Rex to start.")


def show_server(context: Context) -> None:
    if show_status(all_steps(context), context.screen):
        context.screen.say("Everything is set up. To test it all, run server.py check.")
    else:
        context.screen.say("To do what is missing, run ./sleipnr setup.")


def run(arguments: Sequence[str]) -> None:
    match arguments:
        case ["setup", *given]:
            set_up_server(open_server(given, confirm_in_browser))
        case ["add", *given]:
            context = open_existing(given, confirm_in_browser)
            add_project(context)
            set_up_server(context)
        case ["files", *given]:
            context = open_existing(given, confirm_in_browser)
            choose_again(context)
            set_up_server(context)
        case ["status", *given]:
            show_server(open_existing(given, open_no_page))
        case ["restore", *given]:
            context = open_existing(given, confirm_in_browser)
            restore(context)
            set_up_server(context)
        case ["remove", *given]:
            remove_everything(open_existing(given, confirm_in_browser))
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    try:
        status = exit_code(run)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Run the same command again to continue.", file=sys.stderr)
        status = STOPPED_BY_CTRL_C
    raise SystemExit(status)
