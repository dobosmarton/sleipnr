"""A message from a program in the background, as a notification of macOS."""

import subprocess
from typing import Final

# The text is an argument, so a file name in it can never become a part of the script.
SHOW: Final = """
on run arguments
    display notification (item 1 of arguments) with title "Sleipnr"
end run
"""


def notify(text: str) -> None:
    subprocess.run(["/usr/bin/osascript", "-e", SHOW, text], check=False)
