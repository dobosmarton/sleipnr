"""The background program on this Mac that keeps a project's shared files in sync.

It never wakes the server and asks you nothing. While the server sleeps, it waits.
"""

import shutil
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Final

from lib.common import INFRA, InfraError
from lib.config_files import ConfigFiles
from lib.devices import Device, DeviceError, find_server, read_tailnet
from lib.file_account import open_exchange
from lib.launch_agent import LaunchAgent
from lib.notice import notify
from lib.project_sync import ProjectSync
from lib.server_config import Server

LOOK_EVERY_SECONDS: Final = 3
TRY_AGAIN_AFTER_SECONDS: Final = 15
SYSTEM_FOLDERS: Final = "/usr/bin:/bin:/usr/sbin:/sbin"
LOG: Final = "sleipnr-files.log"


def sync_agent(server: Server, project: str, config: Path) -> LaunchAgent:
    """One per project, so that a project can't keep another one waiting."""
    program = str(INFRA / "files.py")
    return LaunchAgent(
        label=f"sleipnr.files-{server.name}-{project}",
        command=[sys.executable, program, "watch", str(config.resolve()), project],
        log=LOG,
        environment={"PATH": f"{_folder_of_tailscale()}:{SYSTEM_FOLDERS}"},
    )


def _folder_of_tailscale() -> Path:
    """A program in the background doesn't know where your terminal finds it."""
    return Path(shutil.which("tailscale") or "/usr/local/bin/tailscale").parent


def server_if_awake(name: str) -> Device | None:
    with suppress(DeviceError):  # Tailscale is off, or connected to another client
        device = find_server(read_tailnet(), name)
        return device if device and device.online else None
    return None


def keep_in_sync(files: ConfigFiles, project: str) -> None:
    sync = ProjectSync(files, project, notify)
    last_problem = ""
    while True:
        try:
            device = server_if_awake(files.name)
            if device:
                _sync_while_connected(sync, device)
        except InfraError as problem:
            if str(problem) != last_problem:
                last_problem = str(problem)
                print(f"{project}: {problem}", file=sys.stderr, flush=True)
        time.sleep(TRY_AGAIN_AFTER_SECONDS)


def _sync_while_connected(sync: ProjectSync, device: Device) -> None:
    """Ends with an error when the server goes to sleep."""
    with open_exchange(device, sync.project) as exchange:
        while True:
            sync.run(exchange)
            time.sleep(LOOK_EVERY_SECONDS)
