"""What an agent may push, and where it may write.

Nothing here talks to Git or GitHub, so every rule is easy to test.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

BRANCHES: Final = "refs/heads/"
OF_THE_AGENT: Final = "agent/"
# GitHub runs what is in here, with rights that the agent doesn't have.
WORKFLOWS: Final = ".github/workflows"
# You have to be able to read the question on a phone.
MOST_FILES_SHOWN: Final = 20


@dataclass(frozen=True, slots=True)
class Change:
    """One line of a push. An ID of only zeros means that there is nothing."""

    old: str
    new: str
    ref: str

    @property
    def is_new(self) -> bool:
        return not self.old.strip("0")

    @property
    def is_deletion(self) -> bool:
        return not self.new.strip("0")

    @property
    def branch(self) -> str:
        return self.ref.removeprefix(BRANCHES)


@dataclass(frozen=True, slots=True)
class Question:
    """What you say yes to. The gatekeeper lets through exactly this and nothing else."""

    branch: str
    commit: str
    private_files: tuple[str, ...] = ()


def refused_by_name(change: Change) -> str | None:
    """The reason, if this can't be pushed whatever is in it."""
    if not change.ref.isprintable():
        return (
            "The name of this branch has characters that can't be shown: "
            f"{change.ref!a}. Use another one."
        )
    if not change.ref.startswith(BRANCHES + OF_THE_AGENT):
        return (
            f"{change.ref} is not yours. Push to a branch that starts with "
            f"{OF_THE_AGENT}, and open a pull request."
        )
    if change.is_deletion:
        return f"{change.branch} stays. Only a person deletes branches."
    return None


def refused_by_contents(
    change: Change, paths: Iterable[str], *, rewrites: bool, merges_many: bool
) -> str | None:
    """The reason, if this can't be pushed because of what is in it."""
    if rewrites:
        return (
            f"{change.branch} has other commits on GitHub, and they stay. Merge them, or "
            "push to a new branch."
        )
    if merges_many:
        # Git can't say what such a merge changes itself.
        return (
            f"{change.branch} has a merge of more than two branches. Merge them one at a "
            "time."
        )
    if workflows := sorted(filter(_is_run_by_github, paths)):
        return f"Only a person changes what GitHub runs: {', '.join(workflows)}."
    return None


def _is_run_by_github(path: str) -> bool:
    """Also a link that stands in for one of the two folders."""
    return path in (".github", WORKFLOWS) or path.startswith(f"{WORKFLOWS}/")


def refused_to_open(branch: str) -> str | None:
    """The reason, if the agent can't open a pull request from this branch."""
    if not branch.startswith(OF_THE_AGENT):
        return f"{branch} is not yours. Your branches start with {OF_THE_AGENT}."
    return None


def refused_to_write(branch: str, *, is_from_here: bool) -> str | None:
    """The reason, if the agent can't write in the pull request from this branch.

    What it writes appears under your name. Someone else can use the same name for a branch
    in a copy of the repository, so that doesn't count.
    """
    if not is_from_here or not branch.startswith(OF_THE_AGENT):
        return (
            "This pull request is not yours. You can only write in those from this "
            f"repository's branches that start with {OF_THE_AGENT}."
        )
    return None


def question_about(change: Change, private_files: Iterable[str]) -> Question | None:
    """Only for a public repository: what was there once stays known to everyone."""
    found = sorted(private_files)
    if change.is_new or found:
        return Question(change.branch, change.new, _shown(found))
    return None


def _shown(files: Sequence[str]) -> tuple[str, ...]:
    names = [file if file.isprintable() else ascii(file) for file in files]
    more = len(names) - MOST_FILES_SHOWN
    if more > 0:
        return (*names[:MOST_FILES_SHOWN], f"and {more} more")
    return tuple(names)
