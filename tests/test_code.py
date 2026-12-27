"""Offline tests of the questions about your code, and of the step that brings it."""

from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen, Repository
from lib.config_files import ConfigFiles
from lib.facts import Facts
from lib.server_config import Server, Source
from lib.step import NotYetError
from steps import code
from steps.code import add_project, ask_for_code, bring_code, check_code
from steps.context import Context


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    return Repository.create(tmp_path.resolve() / "app")


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def context(tmp_path: Path, screen: FakeScreen) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    return Context(screen, files)


class TestQuestions:
    def test_pressing_enter_starts_empty(self, screen: FakeScreen) -> None:
        assert ask_for_code(screen, "p1") == []
        assert len(screen.questions) == 1

    def test_a_wrong_place_is_explained_and_asked_for_again(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        screen.answers = ["/not/there", str(app.folder)]
        assert ask_for_code(screen, "p1") == [Source(place=str(app.folder))]
        assert any("no folder" in line for line in screen.shown)

    def test_the_same_folder_twice_is_refused(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        screen.answers = [str(app.folder), str(app.folder)]
        assert len(ask_for_code(screen, "p1")) == 1
        assert "p1 already has app." in screen.shown

    @pytest.mark.parametrize(
        ("answer", "comes"),
        [
            ("none", []),
            ("all", [".env", "data"]),
            (".env", [".env"]),
            ("data/ , .env", ["data", ".env"]),
        ],
    )
    def test_ignored_files_come_only_if_you_name_them(
        self, screen: FakeScreen, app: Repository, answer: str, comes: list[str]
    ) -> None:
        app.write(".env", "12345")
        app.write("data/table", "")
        screen.answers = [str(app.folder), answer]
        (source,) = ask_for_code(screen, "p1")
        assert source.private_files == comes
        assert any("5 bytes  .env" in line for line in screen.shown)

    def test_a_name_that_is_not_in_the_list_is_no_answer(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        app.write(".env", "")
        screen.answers = [str(app.folder), "xenv"]
        with pytest.raises(AssertionError):
            ask_for_code(screen, "p1")


class TestAdding:
    def test_a_new_project_gets_the_next_name(
        self, context: Context, screen: FakeScreen, app: Repository
    ) -> None:
        screen.answers = ["p2", str(app.folder)]
        add_project(context)
        assert context.server().projects == ["p1", "p2"]
        assert context.server().sources["p2"] == [Source(place=str(app.folder))]

    def test_a_project_keeps_what_it_has(
        self, context: Context, screen: FakeScreen, app: Repository
    ) -> None:
        first = Source(place="https://example.com/me/first")
        context.files.save_server(with_code(first))
        screen.answers = ["p1", str(app.folder)]
        add_project(context)
        assert context.server().projects == ["p1"]
        assert context.server().sources["p1"] == [first, Source(place=str(app.folder))]


def with_code(*sources: Source) -> Server:
    return DEV1.model_copy(update={"sources": {"p1": list(sources)}})


class TestStep:
    def test_without_code_there_is_nothing_to_look_at(self, context: Context) -> None:
        assert check_code(context) == "the projects start empty"

    def test_only_what_is_missing_is_brought(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        one, two = (Source(place=f"https://example.com/{name}") for name in "ab")
        context.files.save_server(with_code(one, two))
        there = {"code p1/a"}
        brought: list[Source] = []

        def deliver(_server: Server, project: str, source: Source) -> None:
            brought.append(source)
            there.add(f"code {project}/b")

        monkeypatch.setattr(Context, "facts", lambda _self: Facts(frozenset(there)))
        monkeypatch.setattr(code, "deliver", deliver)
        with pytest.raises(NotYetError, match=r"b in p1\.$"):
            check_code(context)
        bring_code(context)
        assert brought == [two]
        assert check_code(context) == "a in p1, b in p1"
