"""Offline tests of what counts as code that can come to a project."""

from pathlib import Path

import pytest
from fakes import Repository
from lib import sources
from lib.git import GitError
from lib.server_config import Source
from lib.sources import (
    SourceError,
    find_source,
    folder_name,
    ignored_files,
    tracked_at,
)


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    return Repository.create(tmp_path.resolve() / "My App")


class TestFolder:
    def test_one_that_was_dragged_into_the_window_is_found(
        self, app: Repository
    ) -> None:
        dragged = str(app.folder).replace(" ", "\\ ") + " "
        assert find_source(dragged) == Source(place=str(app.folder))

    def test_one_without_git_is_fine(self, tmp_path: Path) -> None:
        (tmp_path / "notes").mkdir()
        assert find_source(str(tmp_path / "notes")).place.endswith("/notes")

    def test_what_is_not_there_is_refused(self) -> None:
        with pytest.raises(SourceError, match="no folder"):
            find_source("/not/there")

    def test_a_part_of_a_repository_is_refused(self, app: Repository) -> None:
        app.write("ui/page.txt", "")
        with pytest.raises(SourceError, match="part of"):
            find_source(f"'{app.folder}/ui'")

    def test_a_folder_of_repositories_is_refused(self, app: Repository) -> None:
        with pytest.raises(SourceError, match="My App"):
            find_source(str(app.folder.parent))

    def test_a_history_that_is_not_complete_is_refused(
        self, app: Repository, tmp_path: Path
    ) -> None:
        app.git("commit", "--quiet", "--allow-empty", "--message", "Two")
        short = tmp_path / "short"
        app.git("clone", "--quiet", "--depth=1", f"file://{app.folder}", str(short))
        with pytest.raises(SourceError, match="unshallow"):
            find_source(str(short))

    def test_no_branch_is_refused(self, app: Repository) -> None:
        app.git("switch", "--quiet", "--detach")
        with pytest.raises(SourceError, match="no branch"):
            find_source(f"'{app.folder}'")

    def test_no_commits_are_refused(self, app: Repository, tmp_path: Path) -> None:
        app.git("init", "--quiet", str(tmp_path / "new"))
        with pytest.raises(SourceError, match="no commits"):
            find_source(str(tmp_path / "new"))


class TestAddress:
    @pytest.mark.parametrize(
        ("typed", "saved"),
        [
            ("https://example.com/me/app.git", "https://example.com/me/app.git"),
            ("https://me:secret@example.com/app", "https://example.com/app"),
            ("https://secret@example.com/app", "https://example.com/app"),
            ("git@example.com:me/app.git", "git@example.com:me/app.git"),
        ],
    )
    def test_it_is_saved_without_a_sign_in(
        self, monkeypatch: pytest.MonkeyPatch, typed: str, saved: str
    ) -> None:
        monkeypatch.setattr(sources, "git", lambda *_all: "a branch")
        assert find_source(typed) == Source(place=saved)

    def test_one_that_git_cannot_open_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(*_arguments: str) -> str:
            raise GitError("not found")

        monkeypatch.setattr(sources, "git", refuse)
        with pytest.raises(SourceError, match=r"private[\s\S]*not found"):
            find_source("https://example.com/me/app")


@pytest.mark.parametrize(
    ("place", "name"),
    [
        ("https://example.com/me/app.git", "app"),
        ("git@example.com:app.git", "app"),
        ("/Users/me/My App", "My-App"),
        ("/Users/me/.config", "config"),
    ],
)
def test_the_folder_on_the_server_has_a_simple_name(place: str, name: str) -> None:
    assert folder_name(Source(place=place)) == name


def test_a_place_without_a_name_is_refused() -> None:
    with pytest.raises(SourceError, match="no name"):
        folder_name(Source(place="/"))


def test_ignored_files_are_measured_and_grouped_if_they_share_a_name(
    app: Repository,
) -> None:
    app.write(".env", "12345")
    app.write("build/a", "123")
    app.write("ui/page.txt", "")
    app.write("ui/build/deep/b", "4567")
    app.write("ui/data/.DS_Store", "")
    found = {one.name: (len(one.paths), one.size) for one in ignored_files(app.folder)}
    assert found == {".env": (1, 5), "build": (2, 7), "ui/data": (1, 0)}


def test_the_names_that_git_keeps_are_read_without_a_copy(tmp_path: Path) -> None:
    app = Repository.create(tmp_path / "app")
    app.write("web/new file", "")
    app.write(".env", "")
    app.commit()
    tracked = tracked_at(str(app.folder))
    assert {"kept.txt", "web/new file"} <= tracked
    assert ".env" not in tracked
