"""Offline tests of the question for a key. A small site stands in for GitHub."""

from datetime import date
from functools import partial
from urllib.parse import parse_qs, urlsplit

import pytest
from fakes import CLIENT, Answer, FakeApi, FakeGitHub, FakeScreen, open_repository
from gatekeeper.key_check import GitHub, check_key, other_private_repositories
from steps import ask_for_key as asking
from steps.ask_for_key import NAME_LENGTH, Need, ask_for_key, page_for

KEY = "github_pat_made_up"
OTHER_KEY = "github_pat_another"
OWN = Need("p1", f"{CLIENT.login}/app", "app", CLIENT)
OF_A_COMPANY = Need("p1", "company/app", "app", CLIENT)


@pytest.fixture(autouse=True)
def github(api: FakeApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every key is good at first."""
    here = GitHub(api.address, api.address)
    monkeypatch.setattr(asking, "check_key", partial(check_key, github=here))
    count = partial(other_private_repositories, github=here)
    monkeypatch.setattr(asking, "other_private_repositories", count)
    for need in (OF_A_COMPANY, OWN):
        open_repository(api, need.repository, CLIENT.login)


def ask(screen: FakeScreen, need: Need = OWN) -> str | None:
    key = ask_for_key(screen, "dev1", need)
    return key.get_secret_value() if key else None


class TestPage:
    def filled_in(self, need: Need) -> dict[str, str]:
        query = urlsplit(page_for("dev1", need)).query
        return {name: value[0] for name, value in parse_qs(query).items()}

    def test_everything_but_the_repository_is_filled_in(self) -> None:
        assert self.filled_in(OWN) == {
            "name": f"Sleipnr p1 app {date.today()}",
            "description": "For ann-client/app, used by p1 on dev1",
            "target_name": "ann-client",
            "expires_in": "90",
            "contents": "write",
            "pull_requests": "write",
            "actions": "read",
        }

    def test_a_long_name_leaves_room_for_the_day(self) -> None:
        name = self.filled_in(Need("p1", f"me/{'long' * 20}", "app", CLIENT))["name"]
        assert len(name) == NAME_LENGTH
        assert name.endswith(f" {date.today()}")

    def test_you_are_told_what_to_do_there(self) -> None:
        screen = FakeScreen([KEY])
        ask(screen)
        (turn, page, *_) = screen.shown
        assert "signed in as ann-client" in turn
        assert "Only select repositories and app" in turn
        assert page == page_for("dev1", OWN)


class TestLimitedKey:
    def test_a_good_one_is_taken(self) -> None:
        screen = FakeScreen([KEY])
        assert ask(screen) == KEY
        assert len(screen.questions) == 1

    @pytest.mark.parametrize("answer", ["ghp_classic", "github_pat_", f"{KEY} x"])
    def test_anything_else_never_leaves_this_mac(
        self, api: FakeApi, answer: str
    ) -> None:
        screen = FakeScreen([answer, KEY])
        assert ask(screen) == KEY
        assert "not a limited key" in screen.shown[-1]
        assert {one.key for one in api.asked if one.path == "/user"} == {
            f"Bearer {KEY}"
        }

    def test_one_of_another_account_is_refused(self, api: FakeApi) -> None:
        answers = [Answer({"login": "ann"}), Answer({"login": "Ann-Client"})]
        api.answers["GET", "/user"] = lambda _sent: answers.pop(0)
        screen = FakeScreen([KEY, OTHER_KEY])
        assert ask(screen) == OTHER_KEY
        assert "it belongs to ann, not to ann-client" in screen.shown[-1]

    def test_github_in_trouble_is_no_reason_to_lose_the_key(self, api: FakeApi) -> None:
        answers = [Answer({}, 502), Answer({"login": CLIENT.login})]
        api.answers["GET", "/user"] = lambda _sent: answers.pop(0)
        screen = FakeScreen([KEY, KEY])
        assert ask(screen) == KEY
        assert "no proper answer: 502" in screen.shown[-1]

    @pytest.mark.parametrize(("need", "is_told"), [(OWN, False), (OF_A_COMPANY, True)])
    def test_a_company_may_have_to_approve_it(
        self, api: FakeApi, need: Need, is_told: bool
    ) -> None:
        api.answers["GET", f"/repos/{need.repository}"] = Answer({}, 404)
        screen = FakeScreen([KEY, "", "none"])
        assert ask(screen, need) is None
        (reason,) = [line for line in screen.shown if "was not saved" in line]
        assert f"it doesn't open {need.repository}" in reason
        assert ("approve the key first" in reason) == is_told

    @pytest.mark.parametrize("says_yes", [True, False])
    def test_one_that_opens_more_needs_your_yes(
        self, api: FakeApi, says_yes: bool
    ) -> None:
        opens = [OWN.repository, "ann-client/diary", "ann-client/letters"]
        api.answers["GET", "/user/repos"] = [{"full_name": one} for one in opens]
        screen = FakeScreen([KEY, "", "none"], says_yes=says_yes)
        assert ask(screen) == (KEY if says_yes else None)
        assert "2 other private repositories" in screen.questions[1]

    def test_no_key_is_ever_shown(self, api: FakeApi) -> None:
        api.answers["GET", "/user"] = Answer({}, 401)
        screen = FakeScreen(["wrong_secret", KEY, "", "none"])
        ask(screen)
        everything = "".join([*screen.shown, *screen.questions])
        assert KEY not in everything
        assert "wrong_secret" not in everything


class TestWithoutLimitedKey:
    def test_you_can_try_again(self) -> None:
        assert ask(FakeScreen(["", "key", KEY])) == KEY

    def test_the_sign_in_of_gh_is_for_the_account_of_the_project(
        self, gh: FakeGitHub
    ) -> None:
        gh.sign_in(CLIENT.login)
        gh.sign_in("ann")
        assert ask(FakeScreen(["", "gh"])) == "token-of-ann-client"

    @pytest.mark.parametrize("is_signed_in", [True, False])
    def test_one_that_would_not_last_is_explained(
        self, gh: FakeGitHub, is_signed_in: bool
    ) -> None:
        if is_signed_in:
            gh.sign_in(CLIENT.login, lasts=False)
        screen = FakeScreen(["", "gh", "", "none"])
        assert ask(screen) is None
        assert any("gh auth login" in line for line in screen.shown)

    def test_a_sign_in_that_does_not_help_is_refused(
        self, gh: FakeGitHub, api: FakeApi
    ) -> None:
        gh.sign_in(CLIENT.login)
        api.answers["GET", f"/{OWN.repository}.git/info/refs"] = Answer("", 403)
        screen = FakeScreen(["", "gh", "", "none"])
        assert ask(screen) is None
        assert any("it may not change ann-client/app" in one for one in screen.shown)
