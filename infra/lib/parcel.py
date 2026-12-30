"""Packs a project's code on this Mac. scripts/unpack.sh opens it on the server.

The history travels as a Git bundle, so the server needs no key for the repository, and
the settings of the repository on this Mac stay here. Those can hold a token. What Git
ignores stays here too. project_sync.py brings the part of it that you share.
"""

import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, Final

from lib.common import InfraError
from lib.git import Author, author_in, git, is_address, listed, setting
from lib.github import sign_in
from lib.server_config import GitHubAccount, Source
from lib.shared_folder import CLUTTER
from lib.sources import (
    STAND_IN,
    folder_name,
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


def pack(source: Source, account: GitHubAccount | None, into: IO[bytes]) -> Label:
    """The account opens the address, and is who commits. Without one, that is you."""
    try:
        with (
            tempfile.TemporaryDirectory() as workspace,
            tarfile.open(fileobj=into, mode="w:gz", compresslevel=1) as parcel,
        ):
            return _pack_source(source, account, Path(workspace), parcel)
    except OSError as error:
        raise ParcelError(f"Could not pack {source.place}: {error}") from error


def _pack_source(
    source: Source,
    account: GitHubAccount | None,
    workspace: Path,
    parcel: tarfile.TarFile,
) -> Label:
    name = folder_name(source)
    if is_address(source.place):
        clone = workspace / name
        opened = sign_in(source.place, account)
        only_history = ("--quiet", "--no-checkout")
        git("clone", *only_history, "--", source.place, clone, sign_in=opened)
        return _pack_history(name, clone, account, workspace, parcel)
    folder = Path(source.place)
    if is_repository(folder):
        _pack_files(folder, parcel)
        return _pack_history(name, folder, account, workspace, parcel)
    parcel.add(folder, FILES, filter=_clean)
    return Label(name)


def _pack_history(
    name: str,
    folder: Path,
    account: GitHubAccount | None,
    workspace: Path,
    parcel: tarfile.TarFile,
) -> Label:
    bundle = workspace / HISTORY
    everything = ("HEAD", "--branches", "--tags", "--remotes=origin")
    git("bundle", "create", "--quiet", bundle, *everything, folder=folder)
    parcel.add(bundle, HISTORY, filter=_clean)
    author = Author(account.name, account.email) if account else author_in(folder)
    return Label(
        name,
        branch=git("branch", "--show-current", folder=folder).strip(),
        origin=without_sign_in(setting("remote.origin.url", folder)),
        author=author.name,
        email=author.email,
    )


def _pack_files(folder: Path, parcel: tarfile.TarFile) -> None:
    """The files as they are now, also those with changes that aren't committed."""
    parcel.add(folder, FILES, recursive=False, filter=_clean)
    known = listed("--cached", "--others", "--exclude-standard", folder=folder)
    for name in sorted(set(known)):
        path = folder / name
        # A file that you deleted is still listed. A repository inside ends with a "/".
        if path.is_symlink() or path.exists():
            is_inner = name.endswith("/")
            parcel.add(path, f"{FILES}/{name}", recursive=is_inner, filter=_clean)


def _clean(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
    """Leave out Git's own folders, and who owns the file on this Mac."""
    is_ordinary = member.isfile() or member.isdir() or member.issym() or member.islnk()
    path = PurePosixPath(member.name)
    if path.name in (".git", CLUTTER) or path.suffix == STAND_IN or not is_ordinary:
        return None
    member.uid = member.gid = 0
    member.uname = member.gname = ""
    return member
