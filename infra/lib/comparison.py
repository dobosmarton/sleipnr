"""One project folder on both sides at one moment, and what follows for each file."""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Final

from lib.common import InfraError
from lib.file_account import ServerFolder
from lib.shared_folder import EVERYTHING, UNSETTLED, Look, Shared, is_part_of
from lib.sync_plan import Act, decide, decide_copy, decide_one_way
from lib.sync_store import Memory

type Decide = Callable[[str | None, str | None, str | None], Act]

# With these, there is nothing to do for now.
AT_REST: Final = (Act.SAME, Act.LEAVE, Act.LATER)


class ComparisonError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Result:
    same: int
    # Not the same yet, for example because somebody is just writing it.
    different: int
    # What isn't synced, each with the reason. Most of it stays on the server.
    refused: Mapping[str, str]
    # Copies that follow later, because a program on this Mac is still writing them.
    busy: tuple[str, ...] = ()


def describe(result: Result) -> str:
    different = f", {result.different} not yet" if result.different else ""
    stays = [
        f"\n     {name} isn't synced: {why}" for name, why in result.refused.items()
    ]
    follows = [
        f"\n     {name} follows when no program here is writing it any more"
        for name in result.busy
    ]
    more = "".join([different, *stays, *follows])
    return f"{result.same} files are the same on both sides{more}"


@dataclass(frozen=True, slots=True)
class Comparison:
    """Each file leads to a fingerprint of its contents. A transfer updates here and there."""

    shared: Shared
    here: dict[str, str]
    there: dict[str, str]
    before: Mapping[str, str]
    # Shared names that are a link on one side. What is behind them waits as it is.
    links: tuple[str, ...]
    # What isn't synced now, each with the reason.
    left_out: Mapping[str, str]
    # Shared names of copies that a program on this Mac is still writing.
    busy: tuple[str, ...] = ()

    @property
    def names(self) -> list[str]:
        """Of everything that is shared. The server could name anything else, too."""
        names = {*self.here, *self.there, *self.before}
        return sorted(
            name
            for name in names
            if self.shared.may_reach_server(name) and not is_part_of(name, self.links)
        )

    @property
    def waiting(self) -> dict[str, str]:
        """What both sides had behind the links, to go on from there afterwards."""
        return {
            name: contents
            for name, contents in self.before.items()
            if is_part_of(name, self.links)
        }

    @property
    def changed_copies(self) -> list[str]:
        """The shared names of copies that the server doesn't have like this yet."""
        unfinished = self._unfinished()
        return [
            copy
            for copy in self.shared.copies
            if any(is_part_of(name, (copy,)) for name in unfinished)
        ]

    def act(self, name: str) -> Act:
        if is_part_of(name, self.busy):
            return Act.WAIT
        how = self._how_to_decide(name)
        return how(self.here.get(name), self.there.get(name), self.before.get(name))

    def _how_to_decide(self, name: str) -> Decide:
        if self.shared.is_copy(name):
            return decide_copy
        return decide_one_way if self.shared.is_one_way(name) else decide

    def result(self, refused: Mapping[str, str]) -> Result:
        refused = {**self.left_out, **refused}
        undone = [
            name
            for name in self._unfinished()
            if name not in refused and not is_part_of(name, self.busy)
        ]
        same = [
            name for name in self.names if self.here.get(name) and self._is_same(name)
        ]
        return Result(len(same), len(undone), refused, self.busy)

    def _unfinished(self) -> list[str]:
        return [name for name in self.names if self.act(name) not in AT_REST]

    def _is_same(self, name: str) -> bool:
        return self.here.get(name) == self.there.get(name)


def compare(
    shared: Shared,
    here: Look,
    stand_ins: Mapping[str, str],
    there: ServerFolder,
    memory: Memory,
) -> Comparison:
    known_there = (tuple(there.to_server), tuple(there.both_ways))
    if known_there != (shared.to_server, shared.both_ways):
        raise ComparisonError("The server has an older list. Run ./sleipnr files.")
    links_there = [name for name in there.links if name in shared.names]
    return Comparison(
        shared=shared,
        here={**_with_left_out(here.files, here.left_out), **stand_ins},
        there=_with_left_out(there.files, there.left_out),
        before=_files_before(memory, here, there),
        links=(*here.links, *links_there),
        left_out={
            **_left_out_there(shared, there),
            **here.left_out,
            **{_called(name): "it is a link on the server" for name in links_there},
            **{_called(name): "it is a link on this Mac" for name in here.links},
        },
    )


def _called(name: str) -> str:
    return "the whole folder" if name == EVERYTHING else name


def _left_out_there(shared: Shared, there: ServerFolder) -> dict[str, str]:
    """In our own words, because an agent can write anything into the server's."""
    why = "the server leaves it out, for its size or a character in its name"
    return {name: why for name in there.left_out if shared.may_reach_server(name)}


def _with_left_out(
    files: Mapping[str, str], left_out: Collection[str]
) -> dict[str, str]:
    """A file that is too large is still there. It must not look like a deleted one."""
    return {**files, **dict.fromkeys(left_out, UNSETTLED)}


def _files_before(memory: Memory, here: Look, there: ServerFolder) -> dict[str, str]:
    """What both sides had. Forget it where a whole shared name is gone from one side.

    Then the other side brings it back. That is how a new server gets everything, and it
    saves you if somebody cleans up the project. Only what is deleted inside a shared
    folder, while that folder stays, is deleted on the other side too.
    """
    if memory.folder_id != there.id:
        return {}
    gone = (*here.missing, *there.missing)
    return {
        name: contents
        for name, contents in memory.files.items()
        if not is_part_of(name, gone)
    }
