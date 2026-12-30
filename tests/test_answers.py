"""Offline tests of how long a yes lasts, and for what."""

import os
from pathlib import Path
from time import time

import pytest
from gatekeeper.answers import LASTS_SECONDS, Answers
from gatekeeper.rules import Question

ASKED = Question("agent/fix", "a" * 40, (".env",))


def test_without_a_yes_it_is_a_no(tmp_path: Path) -> None:
    assert not Answers(tmp_path / "answers").is_yes(ASKED)


@pytest.mark.parametrize(
    "other",
    [
        Question("agent/other", ASKED.commit, ASKED.private_files),
        Question(ASKED.branch, "b" * 40, ASKED.private_files),
        Question(ASKED.branch, ASKED.commit, ()),
        Question(ASKED.branch, ASKED.commit, (".env", "notes")),
    ],
)
def test_a_yes_is_for_exactly_one_question(tmp_path: Path, other: Question) -> None:
    answers = Answers(tmp_path / "answers")
    answers.say_yes(ASKED)
    assert answers.is_yes(ASKED)
    assert not answers.is_yes(other)


def test_a_yes_works_once(tmp_path: Path) -> None:
    answers = Answers(tmp_path / "answers")
    answers.say_yes(ASKED)
    answers.forget(ASKED)
    assert not answers.is_yes(ASKED)


def test_an_old_yes_counts_no_more_and_gets_cleaned_up(tmp_path: Path) -> None:
    answers = Answers(tmp_path)
    answers.say_yes(ASKED)
    (note,) = tmp_path.iterdir()
    long_ago = time() - LASTS_SECONDS - 1
    os.utime(note, (long_ago, long_ago))
    assert not answers.is_yes(ASKED)
    answers.say_yes(Question("agent/other", "b" * 40))
    assert not note.exists()
