"""The background program on this Mac that keeps a project's shared files in sync.

It never wakes the server and asks you nothing. While the server sleeps, it waits.
"""

import shutil
from pathlib import Path
from typing import Final

from lib import file_sync
from lib.go_programs import MAC_PROGRAM
from lib.launch_agent import LaunchAgent
from lib.server_config import Server

SYSTEM_FOLDERS: Final = "/usr/bin:/bin:/usr/sbin:/sbin"
LOG: Final = "sleipnr-files.log"


def sync_agent(server: Server, project: str, config: Path) -> LaunchAgent:
    """One per project, so that a project can't keep another one waiting."""
    program = str(file_sync.PROGRAMS / MAC_PROGRAM.name)
    return LaunchAgent(
        label=f"sleipnr.files-{server.name}-{project}",
        command=[program, "files", "watch", str(config.resolve()), project],
        log=LOG,
        environment={
            "PATH": f"{_folder_of_tailscale()}:{SYSTEM_FOLDERS}",
            # With other code, it doesn't count as installed any more. A program that runs
            # would go on with the old code.
            "SLEIPNR_CODE": MAC_PROGRAM.fingerprint(),
        },
    )


def start_syncing(agent: LaunchAgent) -> None:
    MAC_PROGRAM.build(file_sync.PROGRAMS)
    agent.install()


def _folder_of_tailscale() -> Path:
    """A program in the background doesn't know where your terminal finds it."""
    return Path(shutil.which("tailscale") or "/usr/local/bin/tailscale").parent
