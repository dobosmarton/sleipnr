"""Git on this Mac, with your own sign-ins."""

import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lib.common import InfraError

ADDRESS: Final = re.compile(r"(https|ssh)://\S+|[\w.-]+@[\w.-]+:\S+")


class GitError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Author:
    """Who commits. What isn't set is empty."""

    name: str
    email: str


def is_address(place: str) -> bool:
    return ADDRESS.fullmatch(place) is not None


def git(
    *arguments: str | Path,
    folder: Path | None = None,
    sign_in: Mapping[str, str] | None = None,
) -> str:
    """github.sign_in makes the last one. Without it, git uses what is set on this Mac."""
    place = () if folder is None else ("-C", folder)
    done = subprocess.run(
        ["git", *place, *arguments],
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        check=False,
        # An address that needs a sign-in fails, instead of asking for a password here.
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(sign_in or {})},
    )
    if done.returncode != 0:
        raise GitError(done.stderr.strip())
    return done.stdout


def listed(*arguments: str, folder: Path) -> list[str]:
    """The files that "git ls-files" names. A name can hold anything but a zero byte."""
    return [
        name
        for name in git("ls-files", "-z", *arguments, folder=folder).split("\0")
        if name
    ]


def setting(name: str, folder: Path) -> str:
    """Empty if it isn't set."""
    return git("config", "--default", "", "--get", name, folder=folder).strip()


def author_in(folder: Path) -> Author:
    return Author(setting("user.name", folder), setting("user.email", folder))


def usual_author() -> Author:
    """What counts on this Mac where a folder has no settings of its own."""
    name, email = (
        git("config", "--global", "--default", "", "--get", key).strip()
        for key in ("user.name", "user.email")
    )
    return Author(name, email)
