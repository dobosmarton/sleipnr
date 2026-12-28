"""Limited keys for the server: it gets .env.sleipnr in the place of .env, if you have one."""

import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from lib.shared_folder import fingerprint, read
from lib.sources import STAND_IN


@dataclass(frozen=True, slots=True)
class StandIns:
    # Each key leads to a fingerprint of its limited one.
    found: Mapping[str, str]
    # Keys whose limited one can't be used now, each with the reason. The full key must
    # not go in its place, so nothing is sent.
    lost: Mapping[str, str]

    @property
    def names(self) -> list[str]:
        return sorted({*self.found, *self.lost})


def find_stand_ins(
    root: Path, keys: Collection[str], before: Collection[str]
) -> StandIns:
    found: dict[str, str] = {}
    lost: dict[str, str] = {}
    for key in keys:
        name = f"{key}{STAND_IN}"
        if file := read(root, name):
            found[key] = fingerprint(file.contents)
        elif os.path.lexists(root / name):
            lost[key] = f"{name} is a link or a folder, not a file"
        elif key in before:
            lost[key] = f"{name} is gone. To send the full key, run ./sleipnr files"
    return StandIns(found, lost)
