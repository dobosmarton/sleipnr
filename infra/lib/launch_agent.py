"""A program that macOS keeps running in the background, also after a restart.

macOS calls this a launch agent.
"""

import os
import plistlib
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from lib.common import InfraError

LAUNCHCTL: Final = "/bin/launchctl"
AGENTS: Final = Path.home() / "Library/LaunchAgents"
LOGS: Final = Path.home() / "Library/Logs"
START_TRIES: Final = 10


class LaunchAgentError(InfraError):
    pass


def launchctl(*arguments: str) -> bool:
    done = subprocess.run([LAUNCHCTL, *arguments], capture_output=True, check=False)
    return done.returncode == 0


@dataclass(frozen=True, slots=True)
class LaunchAgent:
    label: str
    command: Sequence[str]
    # The name of its log in ~/Library/Logs.
    log: str
    environment: Mapping[str, str] = field(default_factory=dict)

    @property
    def file(self) -> Path:
        return AGENTS / f"{self.label}.plist"

    @property
    def settings(self) -> dict[str, object]:
        """What macOS needs to keep it running. It must hold no secret."""
        settings: dict[str, object] = {
            "Label": self.label,
            "ProgramArguments": list(self.command),
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": "/dev/null",
            "StandardErrorPath": str(LOGS / self.log),
        }
        if self.environment:
            settings["EnvironmentVariables"] = dict(self.environment)
        return settings

    def is_installed(self) -> bool:
        """It runs, with the settings this code would give it."""
        if not self.file.exists():
            return False
        if plistlib.loads(self.file.read_bytes()) != self.settings:
            return False
        return launchctl("print", f"gui/{os.getuid()}/{self.label}")

    def install(self) -> None:
        self.remove()
        AGENTS.mkdir(exist_ok=True)
        self.file.write_bytes(plistlib.dumps(self.settings))
        for _ in range(START_TRIES):
            if launchctl("bootstrap", f"gui/{os.getuid()}", str(self.file)):
                return
            time.sleep(1)  # macOS needs a moment to let go of the old one
        raise LaunchAgentError(f"macOS did not start {self.label}.")

    def remove(self) -> None:
        launchctl("bootout", f"gui/{os.getuid()}/{self.label}")
        self.file.unlink(missing_ok=True)
