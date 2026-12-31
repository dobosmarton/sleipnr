"""Offline tests of what GitHub says about a key. A small site stands in for GitHub."""

from base64 import b64encode

import pytest
from fakes import Answer, FakeApi, open_repository
from lib.key_check import (
    GitHub,
    KeyCheck,
    NoProperAnswerError,
    check_key,
    other_private_repositories,
)

KEY = "github_pat_made_up"
PUSH = "/me/app.git/info/refs"


@pytest.fixture
def github(api: FakeApi) -> GitHub:
    """It knows the key, which opens one repository."""
    open_repository(api, "me/app")
    return GitHub(api.address, api.address)


def test_a_good_key_has_an_owner_and_a_last_day(github: GitHub) -> None:
    assert check_key(KEY, "me/app", github) == KeyCheck("me", "2027-03-30")


def test_git_and_the_interface_for_programs_get_the_key_in_their_own_way(
    api: FakeApi, github: GitHub
) -> None:
    check_key(KEY, "me/app", github)
    for_git = b64encode(f"x-access-token:{KEY}".encode()).decode()
    assert {one.path: one.key for one in api.asked} == {
        "/user": f"Bearer {KEY}",
        "/repos/me/app": f"Bearer {KEY}",
        PUSH: f"Basic {for_git}",
    }


def test_the_key_stays_at_the_address_it_is_for(api: FakeApi, github: GitHub) -> None:
    api.answers["GET", "/repos/me/app"] = Answer("", 301, "/repos/me/renamed")
    check_key(KEY, "me/app", github)
    assert {one.key for one in api.asked if one.path == "/repos/me/renamed"} == {None}


def test_nothing_is_changed_there(api: FakeApi, github: GitHub) -> None:
    check_key(KEY, "me/app", github)
    other_private_repositories(KEY, "me/app", github)
    assert api.written() == []


@pytest.mark.parametrize(
    ("path", "code", "problem"),
    [
        ("/user", 401, "GitHub doesn't accept it"),
        ("/repos/me/app", 404, "it doesn't open me/app"),
        ("/repos/me/app", 403, "it doesn't open me/app"),
        (PUSH, 403, "it may not change me/app"),
    ],
)
def test_the_problem_is_named(
    api: FakeApi, github: GitHub, path: str, code: int, problem: str
) -> None:
    api.answers["GET", path] = Answer({"message": "no"}, code)
    assert check_key(KEY, "me/app", github).problem == problem


@pytest.mark.parametrize("path", ["/user", "/repos/me/app", PUSH])
@pytest.mark.parametrize("answer", [Answer("<html>", 502), Answer({}, 429)])
def test_github_in_trouble_says_nothing_about_the_key(
    api: FakeApi, github: GitHub, path: str, answer: Answer
) -> None:
    api.answers["GET", path] = answer
    with pytest.raises(NoProperAnswerError, match="no proper answer"):
        check_key(KEY, "me/app", github)


def test_nobody_there_says_nothing_about_the_key() -> None:
    nowhere = GitHub("http://127.0.0.1:1", "http://127.0.0.1:1")
    with pytest.raises(NoProperAnswerError, match="no proper answer"):
        check_key(KEY, "me/app", nowhere)


@pytest.mark.parametrize(
    ("opens", "others"), [([], 0), (["Me/App"], 0), (["me/app", "me/data", "x/y"], 2)]
)
def test_private_repositories_that_the_key_is_not_for_are_counted(
    api: FakeApi, github: GitHub, opens: list[str], others: int
) -> None:
    api.answers["GET", "/user/repos"] = [{"full_name": one} for one in opens]
    assert other_private_repositories(KEY, "me/app", github) == others


@pytest.mark.parametrize("said", [{}, {"login": ""}, {"login": 7}, [], "<html>"])
def test_an_owner_that_is_missing_is_no_proper_answer(
    api: FakeApi, github: GitHub, said: object
) -> None:
    """Otherwise the key of anybody could pass as yours."""
    api.answers["GET", "/user"] = said
    with pytest.raises(NoProperAnswerError):
        check_key(KEY, "me/app", github)
