"""Offline tests of the step that gives projects their keys. The server is made up."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fakes import CLIENT, DEV1, FakeScreen, Repository
from gatekeeper.key_check import NO_KEY_YET
from lib.config_files import ConfigFiles
from lib.key_store import NewKey, SavedKey
from lib.server_config import GitHubAccount, Server, Source
from lib.step import NotYetError
from pydantic import SecretStr
from steps import github_keys
from steps.ask_for_key import Need
from steps.context import Context
from steps.github_keys import check_keys, give_keys

APP = Source(place="https://github.com/me/app")
DATA = Source(place="https://github.com/me/data")


def saved(
    repository: str, folder: str, login: str = CLIENT.login, problem: str = ""
) -> SavedKey:
    return SavedKey(
        project="p1",
        repository=repository,
        folder=folder,
        login=login,
        expires="2027-03-30",
        problem=problem,
    )


@dataclass
class FakeStore:
    """The server, and what you answer when you are asked for a key."""

    keys: list[SavedKey] = field(default_factory=list)
    answers: list[str | None] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    connected: list[str] = field(default_factory=list)

    def look(self, _server: Server, _confirm: object) -> list[SavedKey]:
        return list(self.keys)

    def ask(self, _screen: object, _server: str, need: Need) -> SecretStr | None:
        self.asked.append(need.repository)
        answer = self.answers.pop(0)
        return SecretStr(answer) if answer else None

    def save(
        self,
        _server: Server,
        _project: str,
        folders: Mapping[str, str],
        new: NewKey | None = None,
    ) -> None:
        before = {one.repository: one for one in self.keys}
        good = {new.repository} if new else set()
        self.keys = [
            saved(name, folder)
            if name in good
            else before.get(name, saved(name, folder, "", NO_KEY_YET))
            for name, folder in folders.items()
        ]

    def connect(self, _server: Server, _project: str, repository: str) -> None:
        self.connected.append(repository)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    fake = FakeStore()
    monkeypatch.setattr(Context, "require_awake", lambda _self: None)
    monkeypatch.setattr(github_keys, "look_at_keys", fake.look)
    monkeypatch.setattr(github_keys, "ask_for_key", fake.ask)
    monkeypatch.setattr(github_keys, "save_repositories", fake.save)
    monkeypatch.setattr(github_keys, "try_connection", fake.connect)
    return fake


type WithCode = Callable[..., Context]


@pytest.fixture
def with_code(tmp_path: Path) -> WithCode:
    """A server whose project p1 has this code and this account."""

    def build(*sources: Source, account: GitHubAccount | str = CLIENT) -> Context:
        files = ConfigFiles("dev1", tmp_path)
        changed = {"sources": {"p1": list(sources)}, "github": {"p1": account}}
        files.save_server(DEV1.model_copy(update=changed))
        return Context(FakeScreen(), files)

    return build


class TestLooking:
    def test_keys_that_work_are_listed(
        self, store: FakeStore, with_code: WithCode
    ) -> None:
        store.keys = [saved("me/app", "app")]
        assert check_keys(with_code(APP)) == (
            "p1 can work on me/app as ann-client, until 2027-03-30"
        )

    @pytest.mark.parametrize(
        ("keys", "problem"),
        [
            ([], NO_KEY_YET),
            ([saved("me/app", "app", "", "GitHub doesn't accept it")], "accept it"),
            ([saved("me/app", "app", "ann")], "it belongs to ann, not to ann-client"),
        ],
    )
    def test_every_key_with_a_problem_is_named(
        self,
        store: FakeStore,
        with_code: WithCode,
        keys: list[SavedKey],
        problem: str,
    ) -> None:
        store.keys = [*keys, saved("me/data", "data")]
        with pytest.raises(NotYetError) as caught:
            check_keys(with_code(APP, DATA))
        assert str(caught.value).startswith("The key for me/app in p1: ")
        assert str(caught.value).endswith(f"{problem}.")

    @pytest.mark.parametrize("folder", ["app", "old-name"])
    def test_a_server_with_an_older_list_is_not_done(
        self, store: FakeStore, with_code: WithCode, folder: str
    ) -> None:
        store.keys = [saved("me/app", folder), saved("me/gone", "gone")]
        with pytest.raises(NotYetError, match="newest choice"):
            check_keys(with_code(APP))

    @pytest.mark.usefixtures("store")
    @pytest.mark.parametrize(
        ("source", "account"),
        [
            (APP, "none"),
            (Source(place="https://example.com/me/app"), CLIENT),
            (APP.model_copy(update={"without_key": True}), CLIENT),
        ],
    )
    def test_not_every_project_needs_one(
        self, with_code: WithCode, source: Source, account: GitHubAccount | str
    ) -> None:
        assert check_keys(with_code(source, account=account)) == "no project needs one"


class TestDoing:
    def test_only_what_is_missing_is_asked_for(
        self, store: FakeStore, with_code: WithCode
    ) -> None:
        store.keys = [saved("me/app", "app")]
        store.answers = ["new"]
        context = with_code(APP, DATA)
        give_keys(context)
        assert store.asked == store.connected == ["me/data"]
        assert "me/app" in check_keys(context)

    def test_each_key_is_saved_before_the_next_question(
        self, store: FakeStore, with_code: WithCode
    ) -> None:
        store.answers = ["new"]
        with pytest.raises(IndexError):  # you stop at the second question
            give_keys(with_code(APP, DATA))
        assert store.asked == ["me/app", "me/data"]
        assert store.keys[0] == saved("me/app", "app")

    def test_a_no_is_remembered_and_the_others_go_on(
        self, store: FakeStore, with_code: WithCode
    ) -> None:
        store.answers = [None, "new"]
        context = with_code(APP, DATA)
        give_keys(context)
        assert [one.repository for one in store.keys] == ["me/data"]
        first, second = context.server().sources["p1"]
        assert (first.without_key, second.without_key) == (True, False)
        assert "me/data" in check_keys(context)

    def test_what_a_project_should_not_have_any_more_is_taken_away(
        self, store: FakeStore, with_code: WithCode
    ) -> None:
        store.keys = [saved("me/app", "app")]
        context = with_code()
        give_keys(context)
        assert store.asked == []
        assert store.keys == []
        assert check_keys(context) == "no project needs one"


def test_a_folder_on_this_mac_knows_its_repository(
    store: FakeStore, with_code: WithCode, tmp_path: Path
) -> None:
    app = Repository.create(tmp_path / "app")
    app.git("remote", "add", "origin", "git@github.com:me/app.git")
    store.keys = [saved("me/app", "app")]
    assert "me/app" in check_keys(with_code(Source(place=str(app.folder))))


def test_a_folder_that_was_deleted_here_keeps_its_key(
    store: FakeStore, with_code: WithCode, tmp_path: Path
) -> None:
    store.keys = [saved("me/app", "app")]
    context = with_code(Source(place=str(tmp_path / "app")))
    assert "me/app" in check_keys(context)
    give_keys(context)
    assert store.asked == []
    assert store.keys == [saved("me/app", "app")]
