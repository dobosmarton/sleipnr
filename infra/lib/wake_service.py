"""Wakes the server when you open Rex. The program that does it is cmd/sleipnr.

Its code is in internal/mac/wake. Here is how the wizard uses it.
"""

from typing import Final, Literal

from lib import mac_program
from lib.config_files import ConfigFiles
from lib.mac_program import Answer
from lib.progress import working

# The name of the shortcut on the iPhone.
SHORTCUT: Final = "Sleipnr Wake"
# internal/mac/wake/shortcut.go says the same, and why.
OLD_LIST: Final = (
    "The first tap can still use an old list. Wait a minute and tap again."
)

# The first thing that waking still needs.
type Missing = Literal[
    "nothing",
    "function",
    "newest function",
    "watcher",
    "phone entry",
    "shortcut",
    "call",
]


def missing_on_mac(files: ConfigFiles) -> Missing:
    return _ask("missing-on-mac", files)


def missing_on_phone(files: ConfigFiles) -> Missing:
    return _ask("missing-on-phone", files)


def missing_call(files: ConfigFiles) -> Missing:
    return _ask("missing-call", files)


def apply(files: ConfigFiles) -> None:
    """Create or update the function in AWS. Only a server without a secret gets a new one."""
    with working("AWS is setting up what wakes the server"):
        _do("apply", files)


def watch(files: ConfigFiles) -> None:
    """From now on, opening Rex on this Mac wakes the server."""
    _do("watch", files)


def prepare_phone(files: ConfigFiles) -> None:
    """Update the iPhone's list, and open the Shortcuts app if the shortcut is missing."""
    with working("Preparing the iPhone shortcut"):
        _do("phone", files)


def remains(files: ConfigFiles) -> bool:
    """Whether there is anything to remove."""
    return mac_program.ask(Answer[bool], "wake", "remains", str(files.server_path))


def remove(files: ConfigFiles) -> None:
    with working("AWS is deleting what wakes the server"):
        _do("remove", files)


def _do(command: str, files: ConfigFiles) -> None:
    mac_program.do("wake", command, str(files.server_path))


def _ask(question: str, files: ConfigFiles) -> Missing:
    return mac_program.ask(Answer[Missing], "wake", question, str(files.server_path))
