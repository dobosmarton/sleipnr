"""Decides about one push. Git runs this before it accepts anything, as its own hook.

What it prints goes to the agent, and its yes means that GitHub has the commits already.
"""

import json
import os
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Final

from lib.shared_folder import Shared
from lib.shared_list import read_list

from gatekeeper.answers import LASTS_SECONDS, answers_about
from gatekeeper.github_api import GitHubApi
from gatekeeper.messages import GateError, Wish
from gatekeeper.mirror import open_mirror
from gatekeeper.private_files import copies_among, private_among
from gatekeeper.rules import (
    Change,
    Question,
    question_about,
    refused_by_contents,
    refused_by_name,
)
from gatekeeper.settings import Settings, read_settings
from gatekeeper.visibility import is_public

# gate.py tells the hook with these what it is about.
SETTINGS: Final = "SLEIPNR_GATE_SETTINGS"
REPOSITORY: Final = "SLEIPNR_GATE_REPOSITORY"


class Push:
    def __init__(
        self, settings: Settings, repository: str, changes: Sequence[Change]
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._changes = changes
        self._mirror = open_mirror(settings, repository)
        self._answers = answers_about(settings, repository)

    def let_through(self) -> None:
        """Raises an error with the reason if anything stands against it."""
        # Of a wrong branch or a deletion, there is nothing to look at.
        _stop_for(map(refused_by_name, self._changes))
        _stop_for(map(self._refused_by_contents, self._changes))
        questions = self._questions()
        if open_ones := [one for one in questions if not self._answers.is_yes(one)]:
            raise GateError(_how_to_ask(self._repository, open_ones))
        self._mirror.publish(self._changes)
        for question in questions:
            self._answers.forget(question)

    def _refused_by_contents(self, change: Change) -> str | None:
        if not self._mirror.agrees_about(change):
            return f"{change.branch} changed on GitHub in the meantime. Push again."
        return refused_by_contents(
            change,
            self._mirror.paths_in(change),
            rewrites=self._mirror.rewrites(change),
            merges_many=self._mirror.merges_many(change),
        )

    def _questions(self) -> list[Question]:
        if not is_public(GitHubApi(self._settings, self._repository)):
            return []
        asked = (
            question_about(change, self._private_files_in(change))
            for change in self._changes
        )
        return [question for question in asked if question]

    def _private_files_in(self, change: Change) -> set[str]:
        shared = read_list(self._settings.shared_list)
        folder = self._settings.repositories[self._repository]
        here = shared.get(folder, Shared())
        named = private_among(self._mirror.paths_in(change), here)
        new = self._mirror.new_files(change)
        return named | copies_among(new, self._settings.work, shared)


def _stop_for(reasons: Iterable[str | None]) -> None:
    if found := [reason for reason in reasons if reason]:
        raise GateError("\n".join(found))


def _how_to_ask(repository: str, questions: Sequence[Question]) -> str:
    calls = [json.dumps({"repository": repository, **asdict(one)}) for one in questions]
    return "\n".join(
        [
            "Nothing was pushed yet. Everyone can read this repository, so the person you "
            f"work for has to say yes first. Call the tool {Wish.CONFIRM_PUSH} with "
            f"exactly this, then push again within {LASTS_SECONDS // 60} minutes:",
            *calls,
        ]
    )


def _read_change(line: str) -> Change:
    # Not a plain split(), because a name can contain other kinds of spaces.
    old, new, ref = line.removesuffix("\n").split(" ", 2)
    return Change(old, new, ref)


def main() -> int:
    try:
        changes = [_read_change(line) for line in sys.stdin]
        settings = read_settings(Path(os.environ[SETTINGS]))
        Push(settings, os.environ[REPOSITORY], changes).let_through()
    except (GateError, OSError, ValueError) as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0
