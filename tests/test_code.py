"""Offline tests of the questions about your code, and of the step that brings it."""

from pathlib import Path

import pytest
from fakes import CLIENT, DEV1, FakeScreen, Repository
from lib.config_files import ConfigFiles
from lib.facts import Facts, author_fingerprint
from lib.server_config import GitHubAccount, Server, Source
from lib.step import NotYetError
from steps import code
from steps.code import (
    EMPTY,
    Code,
    add_project,
    ask_for_code,
    bring_code,
    check_code,
)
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
        assert ask_for_code(screen, "p1") == EMPTY
        assert len(screen.questions) == 1

    def test_a_wrong_place_is_explained_and_asked_for_again(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        screen.answers = ["/not/there", str(app.folder)]
        code = ask_for_code(screen, "p1")
        assert code == Code((Source(place=str(app.folder)),))
        assert any("no folder" in line for line in screen.shown)

    def test_the_same_folder_twice_is_refused(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        screen.answers = [str(app.folder), str(app.folder)]
        assert len(ask_for_code(screen, "p1").sources) == 1
        assert "p1 already has app." in screen.shown

    def test_you_also_choose_which_ignored_files_it_shares(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        app.write(".env", "12345")
        screen.answers = [str(app.folder), ".env"]
        (source,) = ask_for_code(screen, "p1").sources
        assert source.private_files == [".env"]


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

    def test_code_that_is_there_gets_the_author_of_the_config(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = Source(place="https://example.com/a")
        server = with_code(source).model_copy(update={"github": {"p1": CLIENT}})
        context.files.save_server(server)
        there = {"code p1/a", "author p1/a 0000"}

        def set_author(
            _server: Server, project: str, _source: Source, account: GitHubAccount
        ) -> None:
            there.remove("author p1/a 0000")
            there.add(f"author {project}/a {author_fingerprint(account)}")

        monkeypatch.setattr(Context, "facts", lambda _self: Facts(frozenset(there)))
        monkeypatch.setattr(code, "set_author", set_author)
        with pytest.raises(NotYetError, match=r"old name or email: a in p1\.$"):
            check_code(context)
        bring_code(context)
        assert check_code(context) == "a in p1"
