"""Git on this Mac, with your own sign-ins."""

import os
import subprocess
from pathlib import Path

from lib.common import InfraError


class GitError(InfraError):
    pass


def git(*arguments: str | Path, folder: Path | None = None) -> str:
    place = () if folder is None else ("-C", folder)
    done = subprocess.run(
        ["git", *place, *arguments],
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        check=False,
        # An address that needs a sign-in fails, instead of asking for a password here.
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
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
