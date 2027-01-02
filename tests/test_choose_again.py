"""Offline tests of the question what to change about the shared files."""

from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen, Repository
from lib.common import ConfigError
from lib.config_files import ConfigFiles
from lib.server_config import Source
from steps.choose_again import choose_again
from steps.context import Context

OTHER = Source(place="https://example.com/me/other")


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def app(tmp_path: Path) -> Source:
    app = Repository.create(tmp_path.resolve() / "app")
    app.write(".env", "12345")
    return Source(place=str(app.folder))


@pytest.fixture
def context(tmp_path: Path, screen: FakeScreen, app: Source) -> Context:
    files = ConfigFiles("dev1", tmp_path / "private")
    sources = {"sources": {"p1": [OTHER, app]}}
    files.save_server(DEV1.model_copy(update=sources))
    return Context(screen, files)


def test_only_this_code_changes(
    context: Context, screen: FakeScreen, app: Source
) -> None:
    screen.answers = ["2", ".env"]
    choose_again(context)
    assert (
        "1  files of other in p1: nothing\n  2  files of app in p1" in screen.shown[0]
    )
    assert "2  files of app in p1: .env" in screen.shown[-1]
    changed = app.model_copy(update={"private_files": [".env"]})
    assert context.server().sources["p1"] == [OTHER, changed]


def test_after_you_saw_which_keys_go_the_full_ones_may_go(
    context: Context, screen: FakeScreen
) -> None:
    memory = context.files.shared_folder / "p1/app/last-sync.json"
    memory.parent.mkdir(parents=True)
    memory.write_text('{"stand_ins": [".env"]}')
    screen.answers = ["2", ".env"]
    choose_again(context)
    assert '"stand_ins": []' in memory.read_text()


def test_a_folder_next_to_the_code_is_added(
    context: Context, screen: FakeScreen, app: Source, tmp_path: Path
) -> None:
    data = tmp_path.resolve() / "data"
    data.mkdir()
    screen.answers = ["3", str(data)]
    choose_again(context)
    assert "3  folders next to the code of p1: nothing" in screen.shown[0]
    assert "3  folders next to the code of p1: data" in screen.shown[-1]
    whole = Source(place=str(data), shared_files=["."])
    assert context.server().sources["p1"] == [OTHER, app, whole]
    assert whole not in [source for _, source in context.server().code]
    assert context.server().sharing("p1") == [whole]


def test_without_code_it_says_what_to_do(tmp_path: Path, screen: FakeScreen) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    with pytest.raises(ConfigError, match="sleipnr add"):
        choose_again(Context(screen, files))


def test_one_run_can_change_several_things(
    context: Context, screen: FakeScreen, tmp_path: Path
) -> None:
    data = tmp_path.resolve() / "data"
    data.mkdir()
    screen.answers = ["2", ".env", "3", str(data)]
    choose_again(context)
    shared = [source.shared.names for source in context.server().sharing("p1")]
    assert shared == [(".env",), (".",)]
