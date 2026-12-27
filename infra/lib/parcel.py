"""Packs a project's code on this Mac. scripts/unpack.sh opens it on the server.

The history travels as a Git bundle, so the server needs no key for the repository, and
the settings of the repository on this Mac stay here. Those can hold a token.
"""

import tarfile
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, Final

from lib.common import InfraError
from lib.git import git, listed, setting
from lib.server_config import Source
from lib.sources import (
    CLUTTER,
    folder_name,
    ignored_files,
    is_address,
    is_repository,
    without_sign_in,
)

HISTORY: Final = "history.bundle"
FILES: Final = "files"


class ParcelError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Label:
    """What unpack.sh has to know. Only a repository has more than a name."""

    name: str
    branch: str = ""
    origin: str = ""
    author: str = ""
    email: str = ""

    def arguments(self) -> list[str]:
        return [self.name, self.branch, self.origin, self.author, self.email]


def pack(source: Source, into: IO[bytes]) -> Label:
    try:
        with (
            tempfile.TemporaryDirectory() as workspace,
            tarfile.open(fileobj=into, mode="w:gz", compresslevel=1) as parcel,
        ):
            return _pack_source(source, Path(workspace), parcel)
    except OSError as error:
        raise ParcelError(f"Could not pack {source.place}: {error}") from error


def _pack_source(source: Source, workspace: Path, parcel: tarfile.TarFile) -> Label:
    name = folder_name(source)
    if is_address(source.place):
        clone = workspace / name
        git("clone", "--quiet", "--no-checkout", "--", source.place, clone)
        return _pack_history(name, clone, workspace, parcel)
    folder = Path(source.place)
    if is_repository(folder):
        _pack_files(folder, _chosen(folder, source.private_files), parcel)
        return _pack_history(name, folder, workspace, parcel)
    parcel.add(folder, FILES, filter=_clean)
    return Label(name)


def _pack_history(
    name: str, folder: Path, workspace: Path, parcel: tarfile.TarFile
) -> Label:
    bundle = workspace / HISTORY
    everything = ("HEAD", "--branches", "--tags", "--remotes=origin")
    git("bundle", "create", "--quiet", bundle, *everything, folder=folder)
    parcel.add(bundle, HISTORY, filter=_clean)
    return Label(
        name,
        branch=git("branch", "--show-current", folder=folder).strip(),
        origin=without_sign_in(setting("remote.origin.url", folder)),
        author=setting("user.name", folder),
        email=setting("user.email", folder),
    )


def _chosen(folder: Path, private_files: Sequence[str]) -> list[Path]:
    """The ignored files you named, by their way in the repository or only by name."""
    found = [path for one in ignored_files(folder) for path in one.paths]
    named: dict[Path, None] = {}
    for name in private_files:
        paths = [path for path in found if name in (path.name, _way(path, folder))]
        if not paths:
            raise ParcelError(f"{folder} has no ignored file called {name}.")
        named |= dict.fromkeys(paths)
    return list(named)


def _way(path: Path, folder: Path) -> str:
    return str(path.relative_to(folder))


def _pack_files(folder: Path, chosen: Iterable[Path], parcel: tarfile.TarFile) -> None:
    """The files as they are now, also those with changes that aren't committed."""
    parcel.add(folder, FILES, recursive=False, filter=_clean)
    known = listed("--cached", "--others", "--exclude-standard", folder=folder)
    for name in sorted(set(known)):
        path = folder / name
        # A file that you deleted is still listed. A repository inside ends with a "/".
        if path.is_symlink() or path.exists():
            is_inner = name.endswith("/")
            parcel.add(path, f"{FILES}/{name}", recursive=is_inner, filter=_clean)
    for path in chosen:
        parcel.add(path, f"{FILES}/{_way(path, folder)}", filter=_clean)


def _clean(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
    """Leave out Git's own folders, and who owns the file on this Mac."""
    is_ordinary = member.isfile() or member.isdir() or member.issym() or member.islnk()
    if PurePosixPath(member.name).name in (".git", CLUTTER) or not is_ordinary:
        return None
    member.uid = member.gid = 0
    member.uname = member.gname = ""
    return member
