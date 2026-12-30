"""Offline tests of the question which GitHub account a project uses."""

from pathlib import Path

import pytest
from fakes import CLIENT, DEV1, FakeGitHub, FakeScreen, Repository
from lib.config_files import ConfigFiles
from lib.server_config import NO_ACCOUNT, GitHubAccount, Source
from lib.sources import SourceError
from lib.step import NotYetError
from steps import mac
from steps.choose_account import choose_account
from steps.code import ask_for_code
from steps.context import Context

APP = Source(place="https://github.com/client/app")
MINE = Source(place="https://github.com/me/mine")


@pytest.fixture
def github(gh: FakeGitHub) -> FakeGitHub:
    """Signed in for a client and for yourself. gh uses your own account now."""
    gh.sign_in("ann-client")
    gh.sign_in("me")
    gh.add("client/app", ann_client=True)
    gh.add("me/mine", me=True)
    return gh


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


def login_of(choice: object) -> str:
    assert isinstance(choice, GitHubAccount)
    return choice.login


@pytest.mark.usefixtures("github")
class TestOneAccountFits:
    def test_it_is_taken_although_gh_uses_another_one(self, screen: FakeScreen) -> None:
        assert login_of(choose_account(screen, "p1", [APP])) == "ann-client"
        assert screen.questions == ["Which email address do commits in p1 carry?"]

    def test_you_can_give_the_address_that_the_client_wants(
        self, screen: FakeScreen
    ) -> None:
        screen.answers = ["ann@client.example"]
        chosen = choose_account(screen, "p1", [APP])
        assert isinstance(chosen, GitHubAccount)
        assert chosen.email == "ann@client.example"

    def test_a_folder_that_commits_as_somebody_else_keeps_that(
        self, screen: FakeScreen, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
        app = Repository.create(tmp_path / "app")
        app.git("remote", "add", "origin", APP.place)
        chosen = choose_account(screen, "p1", [Source(place=str(app.folder))])
        assert isinstance(chosen, GitHubAccount)
        assert (chosen.name, chosen.email) == ("Ann", "ann@example.com")


class TestMoreThanOneFits:
    def test_you_choose_among_those_that_may_change_it(
        self, github: FakeGitHub, screen: FakeScreen
    ) -> None:
        github.sign_in("ann-reads")
        github.add("client/both", ann_client=True, me=True, ann_reads=False)
        both = Source(place="https://github.com/client/both")
        screen.answers = ["ann-client"]
        assert login_of(choose_account(screen, "p1", [both])) == "ann-client"
        assert screen.options[0] == ["ann-client", "me"]

    def test_nobody_is_suggested_for_code_that_you_can_only_read(
        self, github: FakeGitHub, screen: FakeScreen
    ) -> None:
        github.add("other/public", ann_client=False, me=False)
        public = Source(place="https://github.com/other/public")
        assert choose_account(screen, "p1", [public]) == NO_ACCOUNT


class TestNoAccountFits:
    @pytest.mark.usefixtures("github")
    def test_code_of_two_clients_does_not_go_together(self, screen: FakeScreen) -> None:
        with pytest.raises(SourceError, match="as another project"):
            choose_account(screen, "p1", [MINE, APP])

    @pytest.mark.usefixtures("github")
    def test_the_account_of_a_project_stays_and_has_to_fit(
        self, screen: FakeScreen
    ) -> None:
        assert choose_account(screen, "p1", [APP], CLIENT.model_copy()) == CLIENT
        assert screen.questions == []
        with pytest.raises(SourceError, match="can't open me/mine"):
            choose_account(screen, "p1", [APP, MINE], CLIENT)

    @pytest.mark.usefixtures("github")
    def test_git_still_tries_what_no_account_can_open(self, screen: FakeScreen) -> None:
        unknown = Source(place="git@github.com:else/app.git")
        assert choose_account(screen, "p1", [unknown]) == NO_ACCOUNT

    @pytest.mark.usefixtures("gh")
    def test_without_a_sign_in_you_are_told(self, screen: FakeScreen) -> None:
        assert choose_account(screen, "p1", [APP]) == NO_ACCOUNT
        assert "isn't signed in to GitHub" in screen.shown[0]

    def test_code_from_elsewhere_needs_none(self, screen: FakeScreen) -> None:
        elsewhere = Source(place="https://example.com/me/app")
        assert choose_account(screen, "p1", [elsewhere]) is None


@pytest.mark.usefixtures("github")
def test_a_private_address_is_opened_with_the_account_of_the_client(
    screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[object] = []
    monkeypatch.setattr("steps.code.check_address", lambda *all_: opened.extend(all_))
    screen.answers = [APP.place, "ann@client.example", "none", "none"]
    code = ask_for_code(screen, "p1")
    assert login_of(code.account) == "ann-client"
    assert opened == [APP.place, code.account]


@pytest.mark.usefixtures("github")
def test_a_server_from_before_is_asked_once(tmp_path: Path, screen: FakeScreen) -> None:
    context = Context(screen, ConfigFiles("dev1", tmp_path))
    context.files.save_server(DEV1.model_copy(update={"sources": {"p1": [APP]}}))
    with pytest.raises(NotYetError, match="which GitHub account p1 uses"):
        mac.check_answers(context)
    mac.ask_what_is_missing(context)
    assert mac.check_answers(context) == "p1 on dev1, t4g.large"
    account = context.server().account_of("p1")
    assert account is not None and account.login == "ann-client"


@pytest.mark.usefixtures("gh")
def test_the_answer_that_there_is_none_is_kept(
    tmp_path: Path, screen: FakeScreen
) -> None:
    context = Context(screen, ConfigFiles("dev1", tmp_path))
    context.files.save_server(DEV1.model_copy(update={"sources": {"p1": [APP]}}))
    mac.ask_what_is_missing(context)
    assert context.server().github == {"p1": NO_ACCOUNT}
    assert mac.check_answers(context) == "p1 on dev1, t4g.large"
