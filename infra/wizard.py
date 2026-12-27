"""Set up a server from nothing, one step at a time.

  ./sleipnr setup  [NAME]   go through every step, and skip what is already done
  ./sleipnr status [NAME]   show the same steps, and change nothing
  ./sleipnr remove [NAME]   delete the server and everything around it

You can stop at any time with Ctrl-C. The next run looks at what is there and continues.
The full guide is in infra/README.md.
"""

import sys
from collections.abc import Sequence
from typing import Final

from lib.common import ConfigError, exit_code
from lib.config_files import ConfigFiles, known_servers
from lib.facts import open_no_page
from lib.remote import confirm_in_browser
from lib.screen import Screen, Terminal
from lib.step import Step, set_up, show_status
from steps import apps, cloud, mac, machine, network, waking
from steps.context import Context
from steps.removal import remove_everything

NAME: Final = r"[a-z][a-z0-9-]{0,30}"
STOPPED_BY_CTRL_C: Final = 130


def all_steps(context: Context) -> list[Step]:
    parts = (mac, cloud, network, machine, apps, waking)
    return [step for part in parts for step in part.steps(context)]


def pick_server(screen: Screen, given: Sequence[str]) -> str:
    known = known_servers()
    match given, known:
        case [name], _:
            return name
        case [], [only]:
            return only
        case [], []:
            return screen.ask("What should the server be called?", NAME, "dev1")
        case [], _:
            return screen.choose("Which server?", known, known[0])
    raise ConfigError(__doc__ or "")


def run(arguments: Sequence[str]) -> None:
    match arguments:
        case ["setup" | "status" | "remove" as command, *given]:
            screen = Terminal()
            files = ConfigFiles(pick_server(screen, given))
            confirm = confirm_in_browser if command == "setup" else open_no_page
            context = Context(screen, files, confirm)
        case _:
            raise ConfigError(__doc__ or "")
    if command != "setup" and not context.files.server_path.exists():
        raise ConfigError(f"There is no {context.files.name} yet. Run ./sleipnr setup.")
    if command == "setup":
        set_up(all_steps(context), screen)
        screen.heading("Final check")
        machine.final_check(context)
        screen.say(f"{context.files.name} is ready. Open Rex to start.")
    elif command == "remove":
        remove_everything(context)
    elif show_status(all_steps(context), screen):
        screen.say("Everything is set up. To test it all, run server.py check.")
    else:
        screen.say("To do what is missing, run ./sleipnr setup.")


if __name__ == "__main__":
    try:
        code = exit_code(run)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Run the same command again to continue.", file=sys.stderr)
        code = STOPPED_BY_CTRL_C
    raise SystemExit(code)
