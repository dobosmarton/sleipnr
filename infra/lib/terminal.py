"""Whether what this terminal shows stays between it and you."""

import os
import sys
from typing import Final

# Each of these programs sets the variable, and keeps what its terminals show.
KEEPS_OUTPUT: Final = {
    "REX_BLOCK": "a Rex terminal",
    "CLAUDECODE": "Claude Code",
    "PARADEV_TERMINAL_ID": "Paradev",
}


def recorded_by() -> str | None:
    """The program that keeps what this terminal shows, if there is one."""
    programs = (KEEPS_OUTPUT[name] for name in KEEPS_OUTPUT if name in os.environ)
    return next(programs, None)


def is_only_for_you() -> bool:
    """Not true for a file or a pipe either: nobody knows where that ends up."""
    return sys.stdout.isatty() and recorded_by() is None
