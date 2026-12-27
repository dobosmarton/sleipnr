"""Where a project's code comes from: a folder on this Mac, or a Git address."""

import re
import shlex
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from lib.common import InfraError
from lib.git import GitError, git, listed
from lib.server_config import Source

ADDRESS: Final = re.compile(r"(https|ssh)://\S+|[\w.-]+@[\w.-]+:\S+")
SIGN_IN: Final = re.compile(r"^(https://)[^/@]*@")
NOT_IN_A_NAME: Final = re.compile(r"[^A-Za-z0-9._-]+")
# What the Finder leaves in folders.
CLUTTER: Final = ".DS_Store"


class SourceError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Ignored:
    """A file or folder that Git ignores, or all of them that have the same name."""

    # The way to it in the repository. Only a name if there are several.
    name: str
    paths: tuple[Path, ...]
    size: int


def without_sign_in(address: str) -> str:
    """An address can hold a token. That belongs neither in a config nor on a server."""
    return SIGN_IN.sub(r"\1", address)


def is_address(place: str) -> bool:
    return ADDRESS.fullmatch(place) is not None


def folder_name(source: Source) -> str:
    """What the project's folder is called on the server."""
    last = re.split(r"[/:]", source.place.rstrip("/"))[-1].removesuffix(".git")
    name = NOT_IN_A_NAME.sub("-", last).strip("-.")
    if not name:
        raise SourceError(f"{source.place} has no name that the server could use.")
    return name


def find_source(answer: str) -> Source:
    """Take what you typed, pasted or dragged into the window. It must be there."""
    if is_address(answer):
        address = without_sign_in(answer)
        check_address(address)
        return Source(place=address)
    folder = _as_path(answer)
    if not folder.is_dir():
        raise SourceError(f"There is no folder {folder}, and it isn't a Git address.")
    check_folder(folder)
    return Source(place=str(folder))


def _as_path(answer: str) -> Path:
    try:
        # The Terminal writes "My App" as My\ App when you drag it in.
        (path,) = shlex.split(answer)
    except ValueError:
        path = answer
    return Path(path).expanduser().resolve()


def check_address(address: str) -> None:
    try:
        branches = git("ls-remote", "--heads", "--", address)
    except GitError as error:
        raise SourceError(
            f"Git on this Mac can't open {address}. If it is private, sign in to it "
            f"first, or clone it yourself and enter the folder.\n{error}"
        ) from error
    if not branches:
        raise SourceError(f"{address} has no commits yet.")


def is_repository(folder: Path) -> bool:
    try:
        top = Path(git("rev-parse", "--show-toplevel", folder=folder).rstrip("\n"))
    except GitError:
        return False
    if not top.samefile(folder):
        raise SourceError(f"This is a part of {top}. Enter that folder instead.")
    return True


def check_folder(folder: Path) -> None:
    """Refuse what could only come along with a part of its history missing."""
    if is_repository(folder):
        _check_history(folder)
    else:
        _check_for_repositories_inside(folder)


def _check_for_repositories_inside(folder: Path) -> None:
    inside = sorted(str(path.parent) for path in folder.rglob(".git"))
    if inside:
        raise SourceError(
            "This folder isn't a repository, but holds some. Enter each by itself:\n"
            + "\n".join(inside)
        )


def _check_history(folder: Path) -> None:
    try:
        git("rev-parse", "--verify", "HEAD", folder=folder)
    except GitError as error:
        raise SourceError(
            f"{folder} has no commits yet. Make the first one."
        ) from error
    if not git("branch", "--show-current", folder=folder).strip():
        raise SourceError(f"{folder} is on no branch. Run git switch there first.")
    if git("rev-parse", "--is-shallow-repository", folder=folder).strip() == "true":
        raise SourceError(
            f"{folder} has only a part of its history. Run git fetch --unshallow there."
        )


def ignored_files(folder: Path) -> list[Ignored]:
    """What Git ignores. Only you know which of it can't be made again."""
    if not is_repository(folder):
        return []
    ignored = ("--others", "--ignored", "--exclude-standard", "--directory")
    same_name: defaultdict[str, list[PurePosixPath]] = defaultdict(list)
    for path in _outermost(listed(*ignored, folder=folder)):
        if path.name != CLUTTER:
            same_name[path.name].append(path)
    found = [_measured(folder, paths) for paths in same_name.values()]
    return sorted(found, key=lambda one: one.name)


def _outermost(names: list[str]) -> list[PurePosixPath]:
    """Git can list a folder and also what is in it."""
    paths = {PurePosixPath(name) for name in names}
    return sorted(path for path in paths if not paths.intersection(path.parents))


def _measured(folder: Path, same_name: list[PurePosixPath]) -> Ignored:
    first = same_name[0]
    name = str(first) if len(same_name) == 1 else first.name
    paths = tuple(folder / path for path in same_name)
    return Ignored(name, paths, sum(map(_size, paths)))


def _size(path: Path) -> int:
    if path.is_symlink() or not path.is_dir():
        return path.lstat().st_size
    return sum(one.lstat().st_size for one in path.rglob("*") if not one.is_dir())
