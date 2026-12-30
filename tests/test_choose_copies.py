"""Offline tests of the question which data only goes to the server."""

from pathlib import Path

import pytest
from fakes import FakeScreen, Repository
from lib.server_config import Source
from lib.shared_folder import MAX_FILE_BYTES
from steps.choose_files import choose_shared_files


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    app = Repository.create(tmp_path.resolve() / "app")
    app.write(".env", "12345")
    app.write("data/table", "")
    app.write("data/deep/part", "")
    return app


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def source(app: Repository) -> Source:
    return Source(place=str(app.folder))


def test_you_can_say_which(screen: FakeScreen, source: Source) -> None:
    screen.answers = ["marked", "data/deep"]
    chosen = choose_shared_files(screen, source, None)
    assert (chosen.copied_files, chosen.shared_files) == (["data/deep"], ["data"])
    assert not chosen.shared.may_come_back("data/deep/part")
    assert chosen.shared.may_come_back("data/table")


def test_enter_keeps_it_the_next_time(screen: FakeScreen, source: Source) -> None:
    screen.answers = ["data", "data"]
    chosen = choose_shared_files(screen, source, None)
    assert (chosen.copied_files, chosen.shared_files) == (["data"], [])
    assert choose_shared_files(screen, chosen, None) == chosen
    assert "✓    0 bytes  data/  only to the server" in screen.shown[-3]


def test_a_large_file_needs_no_question(
    screen: FakeScreen, app: Repository, source: Source
) -> None:
    with (app.folder / "data/table").open("wb") as file:
        file.truncate(MAX_FILE_BYTES + 1)
    screen.answers = [".env, data"]
    chosen = choose_shared_files(screen, source, None)
    assert (chosen.private_files, chosen.copied_files) == ([".env"], ["data"])
    assert "Only to the server: data." in screen.shown[1]
    assert len(screen.questions) == 1
    choose_shared_files(screen, chosen, None)
    assert "data/  only to the server, because it is large" in screen.shown[2]


def test_only_what_you_share_can_be_named(screen: FakeScreen, source: Source) -> None:
    screen.answers = ["data/deep", "data/table", "none"]
    chosen = choose_shared_files(screen, source, None)
    assert (chosen.copied_files, chosen.shared_files) == ([], ["data/deep"])
    assert screen.shown[-1] == "data/table isn't one of these files."


def test_its_name_must_stay_inside_the_project() -> None:
    with pytest.raises(ValueError, match="not a way to a file"):
        Source(place="/app", copied_files=["../base.db"])


def test_keys_alone_bring_no_question(screen: FakeScreen, source: Source) -> None:
    screen.answers = [".env"]
    choose_shared_files(screen, source, None)
    assert len(screen.questions) == 1
