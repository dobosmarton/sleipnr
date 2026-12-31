"""What this Mac remembers about the shared files of one project folder.

These are the contents after the last sync, and the older versions of what the server
changed. Both are in private/shared/, which git ignores.
"""

import fcntl
import shutil
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from lib.common import read_config, write_private

KEEP_FOR: Final = timedelta(days=30)
MAX_OLD_BYTES: Final = 2 * 1024**3
MOMENT: Final = "%Y-%m-%d %H.%M.%S.%f"


class Memory(BaseModel):
    """What both sides had after the last sync, and of which folder on the server."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    folder_id: str = ""
    files: dict[str, str] = {}
    # What isn't synced, each with the reason. Most of it stays on the server.
    refused: dict[str, str] = {}
    # Fingerprints of files that turned out to be programs, so they come only once.
    programs: list[str] = []
    # Keys of which the server has a limited one.
    stand_ins: list[str] = []


@dataclass(frozen=True, slots=True)
class SyncStore:
    folder: Path

    @property
    def _memory(self) -> Path:
        return self.folder / "last-sync.json"

    @property
    def old_versions(self) -> Path:
        return self.folder / "old versions"

    def recall(self) -> Memory:
        return read_config(Memory, self._memory) if self._memory.exists() else Memory()

    def remember(self, memory: Memory) -> None:
        write_private(self._memory, memory.model_dump_json(indent=2) + "\n")

    def allow_full_keys(self) -> None:
        """After you saw which keys are sent, and said yes."""
        with self.one_at_a_time():
            self.remember(self.recall().model_copy(update={"stand_ins": []}))

    def start_over(self) -> None:
        """Compare with nothing the next time. This Mac's version counts then.

        Otherwise a server that got an older disk would look as if somebody had changed
        its files, and they would replace the newer ones here.
        """
        with self.one_at_a_time():
            nothing = {"folder_id": "", "files": {}}
            self.remember(self.recall().model_copy(update=nothing))

    @contextmanager
    def one_at_a_time(self) -> Generator[None]:
        """The wizard and the background program could otherwise sync at the same time."""
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.folder / "lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def keep(self, name: str, contents: bytes, moment: datetime) -> Path:
        path = self.old_versions / moment.strftime(MOMENT) / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600)
        path.write_bytes(contents)
        return path

    def has_room(self) -> bool:
        """Old versions are never thrown away early, or an agent could get rid of them."""
        files = (path for path in self.old_versions.rglob("*") if path.is_file())
        return sum(path.stat().st_size for path in files) < MAX_OLD_BYTES

    def forget_old_versions(self, now: datetime) -> None:
        if not self.old_versions.exists():
            return
        for path in self.old_versions.iterdir():
            if now - _moment_of(path) > KEEP_FOR:
                shutil.rmtree(path)


def _moment_of(path: Path) -> datetime:
    """A folder that isn't from here counts as new, so it is never deleted."""
    try:
        return datetime.strptime(path.name, MOMENT)
    except ValueError:
        return datetime.max
