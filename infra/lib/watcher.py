"""The background program on this Mac that wakes a server when Rex opens.

macOS calls this a launch agent. It starts the program again after a restart of the Mac.
"""

import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from typing import Final

from lib.common import INFRA, InfraError
from lib.server_config import Server

LAUNCHCTL: Final = "/bin/launchctl"
REX: Final = "com.superlogical.rex"
AGENTS: Final = Path.home() / "Library/LaunchAgents"
LOG: Final = Path.home() / "Library/Logs/sleipnr-wake.log"
START_TRIES: Final = 10


class WatcherError(InfraError):
    pass


def label(server: Server) -> str:
    return f"sleipnr.wake-{server.name}"


def settings_file(server: Server) -> Path:
    return AGENTS / f"{label(server)}.plist"


def settings(server: Server, config: Path) -> dict[str, object]:
    """What macOS needs to keep the watcher running. It holds no secret."""
    wake = [sys.executable, str(INFRA / "wake.py"), "now", str(config.resolve())]
    script = [
        "/usr/bin/osascript",
        "-l",
        "JavaScript",
        str(INFRA / "lib/rex_opened.js"),
    ]
    return {
        "Label": label(server),
        "ProgramArguments": [*script, REX, *wake],
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": str(LOG),
    }


def launchctl(*arguments: str) -> bool:
    done = subprocess.run([LAUNCHCTL, *arguments], capture_output=True, check=False)
    return done.returncode == 0


def is_installed(server: Server, config: Path) -> bool:
    """It runs, with the settings this code would give it."""
    file = settings_file(server)
    if not file.exists() or plistlib.loads(file.read_bytes()) != settings(
        server, config
    ):
        return False
    return launchctl("print", f"gui/{os.getuid()}/{label(server)}")


def install(server: Server, config: Path) -> None:
    remove(server)
    AGENTS.mkdir(exist_ok=True)
    settings_file(server).write_bytes(plistlib.dumps(settings(server, config)))
    for _ in range(START_TRIES):
        if launchctl("bootstrap", f"gui/{os.getuid()}", str(settings_file(server))):
            return
        time.sleep(1)  # macOS needs a moment to let go of the old one
    raise WatcherError("macOS did not start the watcher.")


def remove(server: Server) -> None:
    launchctl("bootout", f"gui/{os.getuid()}/{label(server)}")
    settings_file(server).unlink(missing_ok=True)
