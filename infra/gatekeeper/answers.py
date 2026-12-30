"""The pushes that you said yes to. Each yes is for one push, and doesn't last long."""

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from time import time
from typing import Final

from gatekeeper.rules import Question
from gatekeeper.settings import Settings

LASTS_SECONDS: Final = 15 * 60


class Answers:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def say_yes(self, question: Question) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        self._forget_old_ones()
        self._note_of(question).touch()

    def is_yes(self, question: Question) -> bool:
        note = self._note_of(question)
        return note.exists() and not _is_old(note)

    def forget(self, question: Question) -> None:
        self._note_of(question).unlink(missing_ok=True)

    def _note_of(self, question: Question) -> Path:
        """Anything else about the push makes another name, so its yes isn't found."""
        text = json.dumps(asdict(question), sort_keys=True)
        return self._folder / hashlib.sha256(text.encode()).hexdigest()

    def _forget_old_ones(self) -> None:
        for note in self._folder.iterdir():
            if _is_old(note):
                note.unlink(missing_ok=True)


def answers_about(settings: Settings, repository: str) -> Answers:
    return Answers(settings.state / "answers" / repository)


def _is_old(note: Path) -> bool:
    return time() - note.stat().st_mtime > LASTS_SECONDS
