"""Offline tests of the questions about folders that are shared as a whole."""

import shlex
from pathlib import Path

import pytest
from fakes import FakeScreen, Repository
from lib import suggestions
from lib.server_config import Source
from lib.shared_folder import MAX_FILE_BYTES
from steps.choose_folders import choose_folders

CODE = Source(place="https://example.com/me/app")


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path.resolve() / "my data"
    (folder / "notes").mkdir(parents=True)
    (folder / "list.yaml").write_text("12345")
    (folder / "notes/a.md").write_text("12345")
    (folder / ".env").write_text("key")
    return folder


def whole(folder: Path) -> Source:
    return Source(place=str(folder), shared_files=["."])


@pytest.mark.parametrize("written", ["{}", "'{}'"])
def test_you_see_what_is_shared_and_say_yes(
    screen: FakeScreen, data: Path, written: str
) -> None:
    screen.answers = [written.format(data)]
    assert choose_folders(screen, "p1", [CODE]) == [CODE, whole(data)]
    assert "~/work/my-data, 2 files, 10 bytes: .md, .yaml" in screen.shown[1]
    assert screen.questions[-1] == "Share this with p1?"


def test_enter_keeps_the_choice_and_none_ends_it(
    screen: FakeScreen, data: Path
) -> None:
    before = [CODE, whole(data)]
    assert choose_folders(screen, "p1", before) == before
    screen.answers = ["none"]
    assert choose_folders(screen, "p1", before) == [CODE]


def test_a_part_of_another_repository_can_be_shared(
    screen: FakeScreen, tmp_path: Path
) -> None:
    """Its history stays on this Mac, and the rest of it too."""
    private = Repository.create(tmp_path.resolve() / "private")
    private.write("lists/a.yaml", "")
    private.commit()
    folder = private.folder / "lists"
    screen.answers = [str(folder)]
    assert choose_folders(screen, "p1", []) == [whole(folder)]


def test_a_no_shares_nothing(screen: FakeScreen, data: Path) -> None:
    screen.says_yes = False
    screen.answers = [str(data), "none"]
    assert choose_folders(screen, "p1", [CODE]) == [CODE]


def test_two_folders_with_the_same_name_are_refused(
    screen: FakeScreen, data: Path, tmp_path: Path
) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "x/my data").mkdir(parents=True)
    screen.answers = [
        str(tmp_path / "app"),
        shlex.join([str(data), str(tmp_path / "x/my data")]),
        "none",
    ]
    assert choose_folders(screen, "p1", [CODE]) == [CODE]
    assert "only one folder called app" in screen.shown[1]
    assert "only one folder called my-data" in screen.shown[2]


def test_too_many_files_are_refused(
    screen: FakeScreen, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(suggestions, "MAX_FILES", 1)
    screen.answers = [str(data), "/not/there", "none"]
    assert choose_folders(screen, "p1", []) == []
    assert "can't be shared: too many files" in screen.shown[1]
    assert "Not all of this is a folder" in screen.shown[2]


def test_a_file_that_could_not_come_back_is_refused(
    screen: FakeScreen, data: Path
) -> None:
    with (data / "base.db").open("wb") as file:
        file.truncate(MAX_FILE_BYTES + 1)
    screen.answers = [str(data), "none"]
    assert choose_folders(screen, "p1", []) == []
    assert "has a file that is too large" in screen.shown[1]


@pytest.mark.parametrize(
    "wrong",
    [
        {"place": "https://example.com/me/app", "folder": "/app"},
        {"place": "/app", "private_files": [".env"]},
        {"place": "/app", "copied_files": ["base.db"]},
        {"place": "/app", "extra": "notes"},
    ],
)
def test_the_whole_is_only_for_a_folder_here_and_stands_alone(
    wrong: dict[str, object],
) -> None:
    names = [".", *([str(wrong.pop("extra"))] if "extra" in wrong else [])]
    with pytest.raises(ValueError, match="for a folder on this Mac"):
        Source.model_validate({**wrong, "shared_files": names})
