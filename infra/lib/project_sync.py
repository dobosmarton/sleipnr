"""Keeps the shared files of one project the same on this Mac and on the server."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from lib.common import InfraError
from lib.comparison import Comparison, Result, compare
from lib.config_files import ConfigFiles
from lib.devices import online_server, read_tailnet
from lib.file_account import Exchange, ServerFolder, open_exchange
from lib.server_config import Server, Source
from lib.shared_folder import UNSETTLED, Look, SharedFolder, SharedFolderError
from lib.sources import folder_name
from lib.stand_ins import StandIns, find_stand_ins
from lib.sync_store import Memory, SyncStore
from lib.transfer import Transfer
from lib.writers import still_written


class SyncError(InfraError):
    pass


@dataclass(slots=True)
class FolderSync:
    """One project folder on this Mac, with its other half on the server."""

    source: Source
    root: Path
    store: SyncStore
    tell: Callable[[str], None]
    _here: SharedFolder = field(init=False)

    def __post_init__(self) -> None:
        self._here = SharedFolder(self.root)

    def compare(self, there: ServerFolder) -> Result:
        """Only look, and change nothing."""
        memory = self.store.recall()
        stand_ins = self._stand_ins(memory)
        comparison = self._compare(self._look(), stand_ins, there, memory)
        return comparison.result({**memory.refused, **stand_ins.lost})

    def run(self, exchange: Exchange, there: ServerFolder) -> Result:
        with self.store.one_at_a_time():
            memory, here = self.store.recall(), self._look()
            stand_ins = self._stand_ins(memory)
            comparison = self._compare(here, stand_ins, there, memory)
            files, refused, programs = Transfer(
                comparison=comparison,
                exchange=exchange,
                store=self.store,
                root=self.root,
                folder=folder_name(self.source),
                stand_ins=stand_ins.names,
                size_here=here.size,
                tell=self.tell,
                memory=memory,
            ).run()
            not_synced = {**comparison.left_out, **stand_ins.lost}
            self._tell_about(not_synced, memory)
            now = Memory(
                folder_id=there.id,
                files={**comparison.waiting, **files},
                refused={**refused, **not_synced},
                programs=programs,
                stand_ins=stand_ins.names,
            )
            if now != memory:
                self.store.remember(now)
            self.store.forget_old_versions(datetime.now())
        return comparison.result(now.refused)

    def _look(self) -> Look:
        if not self.root.is_dir():
            raise SyncError(
                f"{self.root} isn't on this Mac, so its files aren't shared."
            )
        return self._here.look(self.source.shared)

    def _stand_ins(self, memory: Memory) -> StandIns:
        return find_stand_ins(self.root, self.source.private_files, memory.stand_ins)

    def _compare(
        self, here: Look, stand_ins: StandIns, there: ServerFolder, memory: Memory
    ) -> Comparison:
        keys = {**stand_ins.found, **dict.fromkeys(stand_ins.lost, UNSETTLED)}
        comparison = compare(self.source.shared, here, keys, there, memory)
        busy = still_written(self.root, comparison.changed_copies)
        return replace(comparison, busy=busy)

    def _tell_about(self, not_synced: Mapping[str, str], memory: Memory) -> None:
        for name, reason in not_synced.items():
            if name not in memory.refused:
                self.tell(f"{name} isn't synced: {reason}.")


def shared_list(server: Server, project: str) -> str:
    """What the server has to know. share.sh saves it and internal/sharing reads it."""
    folders = {
        folder_name(source): {
            "to_server": source.shared.to_server,
            "both_ways": source.shared.both_ways,
        }
        for source in server.sharing(project)
    }
    return json.dumps(folders)


def store_of(files: ConfigFiles, project: str, source: Source) -> SyncStore:
    return SyncStore(files.shared_folder / project / folder_name(source))


def start_over(files: ConfigFiles, project: str) -> None:
    """Before the server gets an older disk. Stop the background program first."""
    for source in files.server().sharing(project):
        store_of(files, project, source).start_over()


@dataclass(slots=True)
class ProjectSync:
    files: ConfigFiles
    project: str
    # Gets what you should know, such as a file that changed on both sides.
    tell: Callable[[str], None]
    _folders: dict[str, FolderSync] = field(default_factory=dict)

    def run(self, exchange: Exchange) -> dict[str, Result]:
        return self._each(exchange, lambda sync, there: sync.run(exchange, there))

    def compare(self, exchange: Exchange) -> dict[str, Result]:
        return self._each(exchange, lambda sync, there: sync.compare(there))

    def _each(
        self, exchange: Exchange, do: Callable[[FolderSync, ServerFolder], Result]
    ) -> dict[str, Result]:
        there = exchange.look()
        results: dict[str, Result] = {}
        for source in self.files.server().sharing(self.project):
            name = folder_name(source)
            if name not in there:
                raise SyncError(f"{name} isn't on the server yet.")
            try:
                results[name] = do(self._sync_of(name, source), there[name])
            except (SharedFolderError, OSError) as error:
                raise SyncError(f"{name} can't share its files: {error}") from error
        return results

    def _sync_of(self, name: str, source: Source) -> FolderSync:
        """The same one as the last time, because it remembers what it has read."""
        sync = self._folders.get(name)
        if sync is None or sync.source != source:
            if source.folder_here is None:
                raise SyncError(f"{name} has no folder on this Mac.")
            store = store_of(self.files, self.project, source)
            sync = FolderSync(
                source,
                source.folder_here,
                store,
                lambda news: self.tell(f"{name}: {news}"),
            )
            self._folders[name] = sync
        return sync


def sync_now(
    files: ConfigFiles, project: str, tell: Callable[[str], None]
) -> dict[str, Result]:
    device = online_server(read_tailnet(), files.name)
    with open_exchange(device, project) as exchange:
        return ProjectSync(files, project, tell).run(exchange)


def compare_now(files: ConfigFiles, project: str) -> dict[str, Result]:
    """Only look, and change nothing."""
    device = online_server(read_tailnet(), files.name)
    with open_exchange(device, project) as exchange:
        return ProjectSync(files, project, lambda _news: None).compare(exchange)
