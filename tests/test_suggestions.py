"""Offline tests of which ignored files are suggested, and which are taken for keys."""

from pathlib import Path

import pytest
from fakes import Repository
from lib import suggestions
from lib.sources import Ignored, ignored_files
from lib.suggestions import is_key, is_too_large_to_return, suggested, why_not


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    app = Repository.create(tmp_path.resolve() / "app")
    app.write(".gitignore", "*\n!.gitignore\n!.worktreeinclude\n!kept.txt\n")
    return app


def names(app: Repository) -> set[str]:
    return {one.name for one in suggested(app.folder, ignored_files(app.folder))}


def only(app: Repository, name: str) -> Ignored:
    (found,) = [one for one in ignored_files(app.folder) if one.name == name]
    return found


def test_small_files_and_folders_that_no_tool_made_are_suggested(
    app: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(suggestions, "SMALL_BYTES", 100)
    app.write(".gitignore", ".env\nlist.yaml\nnotes\ntable.csv\n.tool\ncache\nmade\n")
    for name in (".env", "list.yaml", "notes/a.md"):
        app.write(name, "small")
    app.write("table.csv", "x" * 101)
    app.write(".tool/settings", "")
    app.write("cache/CACHEDIR.TAG", "")
    app.write("one/made/a", "")
    app.write("two/made/b", "")
    app.write("one/kept.txt", "")
    app.write("two/kept.txt", "")
    app.commit()
    assert names(app) == {".env", "list.yaml", "notes"}


def test_the_project_can_say_it_itself(app: Repository) -> None:
    app.write(".env", "")
    app.write("list.yaml", "")
    app.write("notes/a.md", "")
    app.write("notes/b.txt", "")
    app.write("data/a", "")
    app.write(".worktreeinclude", ".env\ndata/\nnotes/*.md\n")
    assert names(app) == {".env", "data"}


@pytest.mark.parametrize(
    ("file", "name"),
    [
        (".env", ".env"),
        ("api_key.txt", "api_key.txt"),
        ("my-secrets/a", "my-secrets"),
        ("config/server.pem", "config"),
        ("config/Tokens.json", "config"),
    ],
)
def test_what_looks_like_a_key_goes_only_one_way(
    app: Repository, file: str, name: str
) -> None:
    app.write(file, "")
    assert is_key(only(app, name))


@pytest.mark.parametrize("file", ["keyboard.txt", "monkey.md", "tokenizer.json"])
def test_a_similar_word_is_no_key(app: Repository, file: str) -> None:
    app.write(file, "")
    assert not is_key(only(app, file))


def test_what_can_not_be_shared_has_a_reason(
    app: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write("many/a", "")
    app.write("many/b", "")
    app.write("large", "123456")
    (app.folder / "link").symlink_to("large")
    monkeypatch.setattr(suggestions, "MAX_FILES", 1)
    monkeypatch.setattr(suggestions, "MAX_ONE_WAY_BYTES", 5)
    assert why_not(only(app, "many")) == "too many files"
    assert why_not(only(app, "large")) == "has a file that is too large"
    assert why_not(only(app, "link")) == "a link"
    assert names(app) == set()


def test_a_folder_with_a_large_file_can_only_go_to_the_server(
    app: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write("data/small", "12345")
    app.write("more/large", "123456")
    monkeypatch.setattr(suggestions, "MAX_FILE_BYTES", 5)
    assert not is_too_large_to_return(only(app, "data"))
    assert is_too_large_to_return(only(app, "more"))
    assert why_not(only(app, "more")) is None
