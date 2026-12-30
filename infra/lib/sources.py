"""Where a project's code comes from: a folder on this Mac, or a Git address."""

import re
import shlex
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Final

from lib.common import InfraError
from lib.git import (
    Author,
    GitError,
    author_in,
    git,
    is_address,
    listed,
    setting,
    usual_author,
)
from lib.github import sign_in
from lib.server_config import GitHubAccount, Source
from lib.shared_folder import CLUTTER, EVERYTHING, is_part_of, is_plain

SIGN_IN: Final = re.compile(r"^(https://)[^/@]*@")
NOT_IN_A_NAME: Final = re.compile(r"[^A-Za-z0-9._-]+")
# The server gets .env.sleipnr in the place of .env, if you have one.
STAND_IN: Final = ".sleipnr"


class SourceError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Ignored:
    """A file or folder that Git ignores, or all of them that have the same name."""

    # The way to it in the repository. Only a name if there are several.
    name: str
    folder: Path
    ways: tuple[str, ...]
    size: int

    @property
    def paths(self) -> list[Path]:
        return [self.folder / way for way in self.ways]


def without_sign_in(address: str) -> str:
    """An address can hold a token. That belongs neither in a config nor on a server."""
    return SIGN_IN.sub(r"\1", address)


def folder_name(source: Source) -> str:
    """What the project's folder is called on the server."""
    last = re.split(r"[/:]", source.place.rstrip("/"))[-1].removesuffix(".git")
    name = NOT_IN_A_NAME.sub("-", last).strip("-.")
    if not name:
        raise SourceError(f"{source.place} has no name that the server could use.")
    return name


def find_source(answer: str) -> Source:
    """Take what you typed, pasted or dragged into the window.

    A folder must be there. check_address does the same for an address.
    """
    if is_address(answer):
        return Source(place=without_sign_in(answer))
    folder = _as_path(answer)
    if not folder.is_dir():
        raise SourceError(f"There is no folder {folder}, and it isn't a Git address.")
    check_folder(folder)
    return Source(place=str(folder))


def _as_path(answer: str) -> Path:
    parts = _parts(answer)
    path = parts[0] if len(parts) == 1 else answer
    return Path(path).expanduser().resolve()


def _parts(answer: str) -> list[str]:
    """The Terminal writes "My App" as My\\ App when you drag it in."""
    try:
        return shlex.split(answer)
    except ValueError:
        return [answer]


def check_address(address: str, account: GitHubAccount | None) -> None:
    try:
        branches = git(
            "ls-remote", "--heads", "--", address, sign_in=sign_in(address, account)
        )
    except GitError as error:
        raise SourceError(
            f"Git on this Mac can't open {address}. If it is private, sign in to it "
            "first, on GitHub with gh auth login. Or clone it yourself and enter the "
            f"folder.\n{error}"
        ) from error
    if not branches:
        raise SourceError(f"{address} has no commits yet.")


def _top_of(folder: Path) -> Path | None:
    """Where the repository starts that this folder is in."""
    try:
        return Path(git("rev-parse", "--show-toplevel", folder=folder).rstrip("\n"))
    except GitError:
        return None


def is_repository(folder: Path) -> bool:
    top = _top_of(folder)
    if top is None:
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


def find_copy(address: str, answer: str) -> Path:
    """The folder that you say is a copy of this address on this Mac.

    A wrong one would share the keys of another project. If it doesn't say where it comes
    from, only you can know: origin_of is empty then.
    """
    folder = _as_path(answer)
    if not folder.is_dir():
        raise SourceError(f"There is no {folder} on this Mac.")
    if not is_repository(folder):
        raise SourceError(
            f"{folder} isn't a Git repository, so there is no list of what Git ignores. "
            "Drag in the file itself, such as .env."
        )
    origin = origin_of(folder)
    if origin and not is_same_repository(origin, address):
        raise SourceError(
            f"{folder} isn't a copy of {address}: it comes from {origin}. If a file in it "
            "belongs to this project anyway, drag in that file."
        )
    return folder


def find_files(address: str, answer: str) -> list[Ignored]:
    """Files that you dragged in by themselves. Empty if it was anything else."""
    for paths in _readings(answer):
        if paths and all(path.is_file() for path in paths):
            return [_placed(path, address) for path in paths]
    return []


def find_folders(answer: str) -> list[Source]:
    """Folders to share as a whole."""
    for paths in _readings(answer):
        if paths and all(path.is_dir() for path in paths):
            places = dict.fromkeys(str(path.resolve()) for path in paths)
            return [Source(place=one, shared_files=[EVERYTHING]) for one in places]
    raise SourceError(f"Not all of this is a folder on this Mac: {answer}")


def _readings(answer: str) -> Iterator[list[Path]]:
    """One path with spaces in it, or several paths."""
    for parts in ([answer], _parts(answer)):
        yield [Path(part).expanduser().absolute() for part in parts]


def _placed(file: Path, address: str) -> Ignored:
    """At the same place as in its repository. A file from elsewhere goes to the top."""
    folder = file.parent.resolve()
    top, origin = _top_of(folder), origin_of(folder)
    if top is None or (origin and not is_same_repository(origin, address)):
        return _measured(folder, [PurePosixPath(file.name)])
    way = git("rev-parse", "--show-prefix", folder=folder).rstrip("\n")
    return _measured(top, [PurePosixPath(way, file.name)])


def origin_of(folder: Path) -> str:
    """The address that a repository on this Mac comes from. Empty if none is known."""
    if _top_of(folder) is None:
        return ""
    return without_sign_in(setting("remote.origin.url", folder))


def address_of(source: Source) -> str:
    """Where the code is kept for everyone who works on it. Empty if none is known."""
    if is_address(source.place):
        return source.place
    return origin_of(Path(source.place))


def own_author(source: Source) -> Author | None:
    """Who commits in a folder on this Mac, if it isn't set up like all others."""
    if is_address(source.place) or _top_of(Path(source.place)) is None:
        return None
    author = author_in(Path(source.place))
    is_complete = bool(author.name and author.email)
    return author if is_complete and author != usual_author() else None


def is_same_repository(origin: str, address: str) -> bool:
    return is_address(origin) and _repository_at(origin) == _repository_at(address)


def tracked_at(address: str, account: GitHubAccount | None) -> frozenset[str]:
    """The names of the files that Git keeps there, without fetching their contents."""
    only_names = ("--depth=1", "--filter=blob:none", "--no-checkout")
    with TemporaryDirectory() as place:
        opened = sign_in(address, account)
        git("clone", "--quiet", *only_names, "--", address, place, sign_in=opened)
        names = git("ls-tree", "-r", "-z", "--name-only", "HEAD", folder=Path(place))
    return frozenset(names.split("\0"))


def _repository_at(address: str) -> str:
    """Such as "me/app". The same one can have several addresses, with other hosts."""
    way = re.sub(r"^(\w+://[^/]+/|[^:/]+:)", "", address)
    return way.strip("/").removesuffix(".git").lower()


def ignored_files(folder: Path) -> list[Ignored]:
    """What Git ignores. Only you know which of it can't be made again."""
    if not is_repository(folder):
        return []
    ignored = ("--others", "--ignored", "--exclude-standard", "--directory")
    same_name: defaultdict[str, list[PurePosixPath]] = defaultdict(list)
    for path in _outermost(listed(*ignored, folder=folder)):
        if path.name != CLUTTER and path.suffix != STAND_IN:
            same_name[path.name].append(path)
    found = [_measured(folder, paths) for paths in same_name.values()]
    return sorted(found, key=lambda one: one.name)


def _outermost(names: list[str]) -> list[PurePosixPath]:
    """Git can list a folder and also what is in it."""
    paths = {PurePosixPath(name) for name in names}
    return sorted(path for path in paths if not paths.intersection(path.parents))


def ignored_inside(folder: Path, ignored: list[Ignored], name: str) -> Ignored | None:
    """A part of an ignored folder, for when the whole is too much."""
    is_inside = any(is_part_of(name, one.ways) for one in ignored)
    if not is_plain(name) or not is_inside or not (folder / name).exists():
        return None
    return _measured(folder, [PurePosixPath(name)])


def _measured(folder: Path, same_name: list[PurePosixPath]) -> Ignored:
    first = same_name[0]
    name = str(first) if len(same_name) == 1 else first.name
    size = sum(_size(folder / path) for path in same_name)
    return Ignored(name, folder, tuple(map(str, same_name)), size)


def _size(path: Path) -> int:
    if path.is_symlink() or not path.is_dir():
        return path.lstat().st_size
    return sum(one.lstat().st_size for one in path.rglob("*") if not one.is_dir())
