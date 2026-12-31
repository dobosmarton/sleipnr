"""The gatekeeper's own copy of a repository on GitHub.

The agent pushes to this copy. Git unpacks what arrives next to it, so that the rules can
look at the real contents before anything reaches GitHub.
"""

import fcntl
import os
import subprocess
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lib.git_sign_in import environment_for

from gatekeeper.messages import GateError, KeyRefusedError
from gatekeeper.rules import Change
from gatekeeper.settings import Settings, file_name

# Settings of the server and of the account don't count, and nothing asks for a password.
ALONE: Final = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0",
}
# Git's own words.
KEY_REFUSED: Final = "Authentication failed"
ALWAYS: Final = (
    # Git likes to clean up in the background, but everything here ends with the connection.
    *("-c", "maintenance.autoDetach=false"),
    # Others wait for the same copy, so give up if nothing at all arrives for two minutes.
    *("-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=120"),
)
# While Git checks a push, no branch of this copy may change. A program that Git starts for a
# repository on the same computer would take that for its own rule.
ONLY_ABOUT_THIS_COPY: Final = "GIT_QUARANTINE_PATH"
BRANCHES_AND_TAGS: Final = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")


@dataclass(frozen=True, slots=True)
class NewFile:
    """The contents of a file that GitHub doesn't have yet."""

    id: str
    size: int
    path: str


class Mirror:
    def __init__(self, folder: Path, address: str, sign_in: Mapping[str, str]) -> None:
        self.folder = folder
        self._address = address
        self._sign_in = sign_in

    def refresh(self) -> None:
        """Get what is on GitHub now, so that only what is really new gets checked."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._alone():
            if not (self.folder / "HEAD").exists():
                self._git("init", "--quiet", "--bare", ".")
            self._git("fetch", "--quiet", "--prune", self._address, *BRANCHES_AND_TAGS)
            self._follow_main_branch()

    def _follow_main_branch(self) -> None:
        """A new copy of the project starts there.

        To save a question on every connection, it only asks if the branch that was the main
        one so far doesn't exist.
        """
        if self._git("for-each-ref", self._git("symbolic-ref", "HEAD").strip()):
            return
        # Such as "ref: refs/heads/main", a tab and "HEAD". Nothing if GitHub has no commit.
        said = self._git("ls-remote", "--symref", self._address, "HEAD")
        if said.startswith("ref: "):
            branch, _, _ = said.removeprefix("ref: ").partition("\t")
            self._git("symbolic-ref", "HEAD", branch)

    def agrees_about(self, change: Change) -> bool:
        """Whether the branch is where the pushing side says it is.

        Git checks that too, but only after the rules, and they depend on it.
        """
        here = self._git("for-each-ref", "--format=%(objectname)", change.ref).strip()
        return here == ("" if change.is_new else change.old)

    def rewrites(self, change: Change) -> bool:
        """GitHub has commits on this branch that would be gone."""
        if change.is_new:
            return False
        lost = self._git("rev-list", "--max-count=1", change.old, f"^{change.new}")
        return bool(lost)

    def merges_many(self, change: Change) -> bool:
        """Whether one of the new commits brings together more than two others."""
        many = ("--min-parents=3", "--max-count=1")
        return bool(self._git("rev-list", *many, *_only_new(change)))

    def paths_in(self, change: Change) -> frozenset[str]:
        """Every file that one of the new commits adds, changes or deletes.

        Of a merge, only what it changes itself: the rest was checked, or is on GitHub. It
        takes two looks at a merge. The first finds what differs from both sides. The second
        finds where the merge took the wrong side, such as an old file in place of the newer
        one.
        """
        shown = ("--format=", "--name-only", "--no-renames")
        looks = (("--diff-merges=combined",), ("--diff-merges=remerge", "--merges"))
        names = [
            self._git("log", "-z", *shown, *look, *_only_new(change)) for look in looks
        ]
        return frozenset(name for name in "\0".join(names).split("\0") if name)

    def new_files(self, change: Change) -> list[NewFile]:
        objects = self._git("rev-list", "--objects", *_only_new(change))
        columns = "%(objecttype) %(objectname) %(objectsize) %(rest)"
        listed = self._git("cat-file", f"--batch-check={columns}", stdin=objects)
        # Not splitlines(), because names can contain other signs that it splits at.
        rows = (line.split(" ", 3) for line in listed.split("\n") if line)
        return [
            NewFile(name, int(size), path)
            for kind, name, size, path in rows
            if kind == "blob"
        ]

    def publish(self, changes: Sequence[Change]) -> None:
        """All of them or none. Without force, so GitHub refuses to lose a commit too."""
        targets = [f"{change.new}:{change.ref}" for change in changes]
        self._git("push", "--quiet", "--atomic", self._address, *targets)

    @contextmanager
    def _alone(self) -> Generator[None]:
        """Two connections at once would get in each other's way."""
        with (self.folder / "sleipnr.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _git(self, *arguments: str, stdin: str = "") -> str:
        environment = {**os.environ, **ALONE, **self._sign_in}
        environment.pop(ONLY_ABOUT_THIS_COPY, None)
        done = subprocess.run(
            ["git", *ALWAYS, *arguments],
            cwd=self.folder,
            env=environment,
            input=stdin,
            capture_output=True,
            text=True,
            errors="surrogateescape",
            check=False,
        )
        if done.returncode != 0:
            if KEY_REFUSED in done.stderr:
                raise KeyRefusedError
            raise GateError(done.stderr.strip())
        return done.stdout


def open_mirror(settings: Settings, repository: str) -> Mirror:
    address = f"{settings.github}/{repository}.git"
    key = settings.key_of(repository)
    folder = settings.state / f"{file_name(repository)}.git"
    sign_in = environment_for(repository, address, key) if key else {}
    return Mirror(folder, address, sign_in)


def _only_new(change: Change) -> tuple[str, ...]:
    return (change.new, "--not", "--all")
