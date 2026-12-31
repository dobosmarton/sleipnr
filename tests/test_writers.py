"""Tests of how this Mac notices that a program is still writing a copy."""

import os
from pathlib import Path
from time import time

import pytest
from fakes import only_on_a_mac
from lib import writers
from lib.writers import IDLE_SECONDS, QUIET_SECONDS, still_written

pytestmark = only_on_a_mac

QUIET = QUIET_SECONDS + 10
IDLE = IDLE_SECONDS + 10


@pytest.fixture
def base(tmp_path: Path) -> Path:
    """A database that nobody has written to for a while."""
    path = tmp_path / "base.db"
    path.write_text("")
    age(path, QUIET)
    return path


def age(path: Path, seconds: float) -> None:
    moment = time() - seconds
    os.utime(path, (moment, moment))


def is_written(path: Path) -> bool:
    return still_written(path.parent, [path.name]) == (path.name,)


def test_a_closed_file_is_finished(base: Path) -> None:
    assert not is_written(base)


def test_a_program_that_has_it_open_is_not_finished(base: Path) -> None:
    with base.open("ab"):
        assert is_written(base)


def test_reading_does_not_count(base: Path) -> None:
    with base.open("rb"):
        assert not is_written(base)


def test_a_short_pause_does_not_count_as_finished(base: Path) -> None:
    age(base, QUIET_SECONDS - 10)
    assert is_written(base)


def test_a_program_that_never_closes_it_does_not_block_it(base: Path) -> None:
    age(base, IDLE)
    with base.open("ab"):
        assert not is_written(base)


@pytest.mark.parametrize("notes", ["base.db.wal", "base.db-wal", "base.db-journal"])
def test_the_notes_of_a_database_count_too(base: Path, notes: str) -> None:
    """The file itself can stay the same for a long time."""
    age(base, IDLE)
    path = base.with_name(notes)
    path.write_text("")
    age(path, QUIET)
    with path.open("ab"):
        assert is_written(base)
    assert not is_written(base)


def test_its_neighbours_do_not_count(base: Path) -> None:
    (base.parent / "base.dbs").write_text("new")
    (base.parent / "another").write_text("new")
    assert not is_written(base)


def test_a_folder_waits_for_every_file_in_it(tmp_path: Path) -> None:
    one, two = tmp_path / "data/one", tmp_path / "data/deep/two"
    two.parent.mkdir(parents=True)
    for path in (one, two):
        path.write_text("")
        age(path, QUIET)
    assert not is_written(tmp_path / "data")
    with two.open("ab"):
        assert is_written(tmp_path / "data")


def test_each_copy_waits_only_for_itself(base: Path) -> None:
    new = base.with_name("new.db")
    new.write_text("")
    assert still_written(base.parent, [base.name, new.name]) == (new.name,)
    with base.open("ab"):
        both = still_written(base.parent, [base.name, new.name])
    assert both == (base.name, new.name)


def test_a_time_in_the_future_does_not_block_it(base: Path) -> None:
    age(base, -IDLE)
    assert not is_written(base)


def test_what_is_gone_is_finished(tmp_path: Path) -> None:
    assert still_written(tmp_path, ["none", "no folder/none"]) == ()


def test_if_macos_does_not_tell_it_waits_longer(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(writers, "LSOF", "/not/there")
    assert is_written(base)
    age(base, IDLE)
    assert not is_written(base)
