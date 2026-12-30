"""Moves the files of one comparison, so that both sides are the same afterwards.

What doesn't work this time stays as it was, and the next comparison finds it again.
"""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Final

from lib.comparison import Comparison
from lib.file_account import Exchange
from lib.incoming import is_program, problem_with_name
from lib.shared_folder import File, delete, fingerprint, read, write
from lib.sources import STAND_IN
from lib.sync_plan import Act
from lib.sync_store import Memory, SyncStore

IS_PROGRAM: Final = "it is a program"
MAX_BYTES_HERE: Final = 500 * 1024**2


@dataclass(slots=True)
class Transfer:
    comparison: Comparison
    exchange: Exchange
    store: SyncStore
    # The project's folder on this Mac, and its name on the server.
    root: Path
    folder: str
    # Keys of which the server gets a limited one instead.
    stand_ins: Collection[str]
    # Grows with each file that arrives, so that one sync can't fill the disk either.
    size_here: int
    # Gets what you should know, such as a file that changed on both sides.
    tell: Callable[[str], None]
    memory: Memory
    _started: datetime = field(default_factory=datetime.now)
    _after: dict[str, str] = field(default_factory=dict)
    _refused: dict[str, str] = field(default_factory=dict)
    _programs: set[str] = field(default_factory=set)

    def run(self) -> tuple[Mapping[str, str], Mapping[str, str], list[str]]:
        """What both sides have now, what stays on the server, and the programs in it."""
        for name in self.comparison.names:
            self._do(name, self.comparison.act(name))
        return self._after, self._refused, sorted(self._programs)

    def _do(self, name: str, act: Act) -> None:
        match act:
            case Act.SAME | Act.LEAVE:
                is_done = True
            case Act.WAIT | Act.LATER:
                is_done = False
            case Act.SEND:
                is_done = self._send(name)
            case Act.FETCH:
                is_done = self._fetch(name)
            case Act.SEND_AND_KEEP_OTHER:
                is_done = self._keep_other(name) and self._send(name)
            case Act.DELETE_HERE:
                is_done = self._delete_here(name)
            case Act.DELETE_THERE:
                is_done = self._delete_there(name)
        now = self.comparison.here if is_done else self.comparison.before
        if name in now and act is not Act.LEAVE:
            self._after[name] = now[name]

    # --- To the server ---

    def _send(self, name: str) -> bool:
        file = self._for_the_server(name)
        here, there = self.comparison.here[name], self.comparison.there.get(name)
        if file is None or fingerprint(file.contents) != here:
            return False
        if not self.exchange.put(self.folder, name, file, there):
            return False
        before = self.comparison.before.get(name)
        if self._is_one_way(name) and before and there not in (None, before):
            self.tell(f"{name} changed on the server. Your version replaced it.")
        self.comparison.there[name] = here
        return True

    def _for_the_server(self, name: str) -> File | None:
        """Never the full key in the place of a limited one that has just disappeared."""
        if name in self.stand_ins:
            return read(self.root, f"{name}{STAND_IN}")
        return read(self.root, name)

    def _is_one_way(self, name: str) -> bool:
        return self.comparison.shared.is_one_way(name)

    def _delete_there(self, name: str) -> bool:
        there = self.comparison.there
        if not self.exchange.delete(self.folder, name, there[name]):
            return False
        del there[name]
        return True

    # --- To this Mac ---

    def _fetch(self, name: str) -> bool:
        file = self._incoming(name)
        if file is None:
            return False
        old_size = self._keep_old(name)
        if not write(self.root, name, file, self.comparison.here.get(name)):
            return False
        self.size_here += len(file.contents) - old_size
        self.comparison.here[name] = self.comparison.there[name]
        return True

    def _delete_here(self, name: str) -> bool:
        here = self.comparison.here
        self._keep_old(name)
        if not delete(self.root, name, here[name]):
            return False
        del here[name]
        return True

    def _keep_old(self, name: str) -> int:
        """How large it was."""
        old = read(self.root, name)
        if old is None:
            return 0
        self.store.keep(name, old.contents, self._started)
        return len(old.contents)

    def _keep_other(self, name: str) -> bool:
        file = self._incoming(name)
        if file is None:
            return False
        path = self.store.keep(name, file.contents, self._started)
        self.tell(
            f"{name} changed on both sides. Yours counts. The server's is in {path}"
        )
        return True

    def _incoming(self, name: str) -> File | None:
        """The file from the server, if it may come to this Mac."""
        expected = self.comparison.there[name]
        problem = self._problem(name, expected)
        if problem is None:
            file = self.exchange.get(self.folder, name)
            if fingerprint(file.contents) != expected:
                return None
            if not is_program(file.contents):
                return file
            problem = IS_PROGRAM
        if problem == IS_PROGRAM:
            self._programs.add(expected)
        self._refused[name] = problem
        if name not in self.memory.refused:
            self.tell(f"{name} stays on the server, because {problem}.")
        return None

    def _problem(self, name: str, expected: str) -> str | None:
        known = {*self.comparison.here, *self.memory.files}
        if problem := problem_with_name(name, self.comparison.shared, known):
            return problem
        if expected in self.memory.programs:
            return IS_PROGRAM
        if self.size_here > MAX_BYTES_HERE or not self.store.has_room():
            return "the shared files and their old versions need too much space"
        return None
