"""Offline tests of how the gatekeeper talks to GitHub's interface for programs."""

from pathlib import Path

import pytest
from fakes import Answer, FakeApi, open_api
from gatekeeper.github_api import GitHubApi
from gatekeeper.messages import GateError

APP = "/repos/me/app"


@pytest.fixture
def github(tmp_path: Path, api: FakeApi) -> GitHubApi:
    (tmp_path / "me@app").write_text("made-up\n")
    return open_api(tmp_path, api.address)


def test_it_asks_with_the_key_of_the_repository(
    tmp_path: Path, api: FakeApi, github: GitHubApi
) -> None:
    api.answers["GET", APP] = api.answers["GET", "/repos/me/open"] = {}
    github.get()
    open_api(tmp_path, api.address, "me/open").get()
    assert [one.key for one in api.asked] == ["Bearer made-up", None]


def test_the_key_stays_at_the_address_it_is_for(
    api: FakeApi, github: GitHubApi
) -> None:
    api.answers["GET", APP] = Answer("", 301, "/repos/me/renamed")
    api.answers["GET", "/repos/me/renamed"] = {}
    github.get()
    assert [one.key for one in api.asked] == ["Bearer made-up", None]


@pytest.mark.parametrize("amount", [0, 1, 100, 250])
def test_long_lists_come_completely(
    api: FakeApi, github: GitHubApi, amount: int
) -> None:
    api.answers["GET", f"{APP}/pulls"] = [{"number": one} for one in range(amount)]
    assert [one["number"] for one in github.get_all("/pulls")] == list(range(amount))


@pytest.mark.parametrize("detail", [{"message": "It exists."}, "It exists."])
def test_the_reason_of_github_gets_through(
    api: FakeApi, github: GitHubApi, detail: object
) -> None:
    said = {"message": "Validation Failed", "errors": [detail, {"code": "custom"}]}
    api.answers["POST", f"{APP}/pulls"] = Answer(said, 422)
    with pytest.raises(GateError, match=r"\(422\)\. Validation Failed It exists\.$"):
        github.send("POST", "/pulls", {})


@pytest.mark.parametrize(
    "answer", [Answer("<html>", 502), Answer("no JSON"), Answer(["a list"], 500)]
)
def test_no_proper_answer_is_an_error(
    api: FakeApi, github: GitHubApi, answer: Answer
) -> None:
    api.answers["GET", APP] = answer
    with pytest.raises(GateError, match="GitHub"):
        github.get()


def test_nobody_there_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(GateError, match="no proper answer"):
        open_api(tmp_path, "http://127.0.0.1:1").get()
