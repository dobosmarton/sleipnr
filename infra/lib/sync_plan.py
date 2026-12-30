"""What to do with one shared file, from how it is here, there, and was the last time.

Each of the three is a fingerprint of the contents, or None if there is no file.
"""

from enum import Enum, auto

from lib.shared_folder import UNSETTLED


class Act(Enum):
    SAME = auto()
    WAIT = auto()  # somebody is just writing it
    LEAVE = auto()
    LATER = auto()  # an agent changed its copy, which it keeps until yours changes
    SEND = auto()
    FETCH = auto()
    DELETE_HERE = auto()
    DELETE_THERE = auto()
    # Changed on both sides. This Mac's version counts, and the other one is kept too.
    SEND_AND_KEEP_OTHER = auto()


def decide(here: str | None, there: str | None, before: str | None) -> Act:
    """For a file that both sides may change."""
    if UNSETTLED in (here, there):
        return Act.WAIT
    if here == there:
        return Act.SAME
    if there == before:
        return Act.DELETE_THERE if here is None else Act.SEND
    if here == before:
        return Act.DELETE_HERE if there is None else Act.FETCH
    if here is None:
        return Act.FETCH
    return Act.SEND if there is None else Act.SEND_AND_KEEP_OTHER


def decide_copy(here: str | None, there: str | None, before: str | None) -> Act:
    """For data that programs on this Mac keep up to date, and that an agent works with."""
    act = decide_one_way(here, there, before)
    is_only_changed_there = here == before and there is not None
    return Act.LATER if act is Act.SEND and is_only_changed_there else act


def decide_one_way(here: str | None, there: str | None, before: str | None) -> Act:
    """For a key, or anything else that only this Mac may change."""
    if UNSETTLED in (here, there):
        return Act.WAIT
    if here == there:
        return Act.SAME
    if here is not None:
        return Act.SEND
    return Act.DELETE_THERE if there == before else Act.LEAVE
