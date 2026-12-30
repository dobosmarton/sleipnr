"""Offline tests of how typed names lead to files that Git ignores."""

from pathlib import Path

import pytest
from fakes import Repository
from lib.named_files import find_all_named
from lib.shared_folder import MAX_ONE_WAY_BYTES
from lib.sources import Ignored, SourceError, ignored_files


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    app = Repository.create(tmp_path.resolve() / "app")
    app.write(".env", "12345")
    app.write("data/deep/part", "")
    return app


def found(app: Repository, answer: str) -> list[Ignored]:
    return find_all_named(app.folder, ignored_files(app.folder), answer)


@pytest.mark.parametrize(
    ("answer", "names"),
    [
        (".env", [".env"]),
        ("data/ , .env,", ["data", ".env"]),
        ("data/deep", ["data/deep"]),
        (".env, .env", [".env"]),
    ],
)
def test_names_lead_to_files(app: Repository, answer: str, names: list[str]) -> None:
    assert [one.name for one in found(app, answer)] == names


@pytest.mark.parametrize("wrong", ["other", "data/no", "../app/.env", ".env, other"])
def test_what_git_does_not_ignore_is_refused(app: Repository, wrong: str) -> None:
    with pytest.raises(SourceError, match="isn't one of these files"):
        found(app, wrong)


def test_what_can_not_be_shared_is_refused(app: Repository) -> None:
    with (app.folder / "data/deep/part").open("wb") as file:
        file.truncate(MAX_ONE_WAY_BYTES + 1)
    with pytest.raises(SourceError, match="data can't be shared: has a file that is"):
        found(app, ".env, data")
