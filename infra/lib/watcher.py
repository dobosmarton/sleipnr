"""The background program on this Mac that wakes a server when Rex opens."""

import sys
from pathlib import Path
from typing import Final

from lib.common import INFRA
from lib.launch_agent import LaunchAgent
from lib.server_config import Server

REX: Final = "com.superlogical.rex"
LOG: Final = "sleipnr-wake.log"


def watcher(server: Server, config: Path) -> LaunchAgent:
    wake = [sys.executable, str(INFRA / "wake.py"), "now", str(config.resolve())]
    script = str(INFRA / "lib/rex_opened.js")
    return LaunchAgent(
        label=f"sleipnr.wake-{server.name}",
        command=["/usr/bin/osascript", "-l", "JavaScript", script, REX, *wake],
        log=LOG,
    )
