"""Offline tests of what GitHub says about a key. A small site stands in for GitHub."""

import json
import subprocess
from base64 import b64encode
from pathlib import Path

import pytest
from fakes import (
    INFRA,
    Answer,
    FakeApi,
    GatePrograms,
    gate_settings,
    open_repository,
)
from gatekeeper.key_check import (
    GitHub,
    KeyCheck,
    check_key,
    lines_for_wizard,
    other_private_repositories,
)
from gatekeeper.messages import GateError
from lib.common import parse
from lib.key_store import SavedKey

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
    with pytest.raises(GateError, match="no proper answer"):
        check_key(KEY, "me/app", github)


def test_nobody_there_says_nothing_about_the_key() -> None:
    nowhere = GitHub("http://127.0.0.1:1", "http://127.0.0.1:1")
    with pytest.raises(GateError, match="no proper answer"):
        check_key(KEY, "me/app", nowhere)


@pytest.mark.parametrize(
    ("opens", "others"), [([], 0), (["Me/App"], 0), (["me/app", "me/data", "x/y"], 2)]
)
def test_private_repositories_that_the_key_is_not_for_are_counted(
    api: FakeApi, github: GitHub, opens: list[str], others: int
) -> None:
    api.answers["GET", "/user/repos"] = [{"full_name": one} for one in opens]
    assert other_private_repositories(KEY, "me/app", github) == others


class TestSavedKeys:
    @pytest.fixture
    def lines(self, tmp_path: Path, api: FakeApi) -> list[str]:
        """What the server prints: me/app has a key there, and me/data has none."""
        open_repository(api, "me/app")
        (tmp_path / "me@app").write_text(f"{KEY}\n")
        settings = gate_settings(
            tmp_path, api.address, {"me/app": "app", "me/data": "data"}
        )
        return list(lines_for_wizard("p1", settings))

    def test_every_repository_has_a_line(self, lines: list[str]) -> None:
        good = {"login": "me", "expires": "2027-03-30", "problem": ""}
        none = {"login": "", "expires": "", "problem": "there is none yet"}
        assert [json.loads(line) for line in lines] == [
            {"project": "p1", "repository": "me/app", "folder": "app", **good},
            {"project": "p1", "repository": "me/data", "folder": "data", **none},
        ]

    def test_the_key_itself_is_never_printed(self, lines: list[str]) -> None:
        assert KEY not in "".join(lines)


class TestAsAProgram:
    """The way look_at_keys.sh starts it on the server."""

    @staticmethod
    def run(
        programs: GatePrograms, root: Path, api: str
    ) -> subprocess.CompletedProcess[str]:
        listed = root / "repositories.json"
        listed.write_text(json.dumps({"me/app": "app"}))
        (root / "me@app").write_text(f"{KEY}\n")
        settings = {
            **{name: str(root) for name in ("state", "keys", "work", "shared_list")},
            **{"github": api, "api": api, "repositories": str(listed)},
        }
        (root / "settings.json").write_text(json.dumps(settings))
        return subprocess.run(
            [*programs.saved_keys, "p1", str(root / "settings.json")],
            capture_output=True,
            text=True,
            check=False,
            env={"PYTHONPATH": str(INFRA)},
        )

    def test_the_wizard_understands_what_it_prints(
        self, tmp_path: Path, api: FakeApi, programs: GatePrograms
    ) -> None:
        open_repository(api, "me/app")
        done = self.run(programs, tmp_path, api.address)
        found = parse(SavedKey, done.stdout)
        assert (found.project, found.repository, found.login) == ("p1", "me/app", "me")

    def test_a_reason_is_all_that_it_says_if_it_cannot_look(
        self, tmp_path: Path, programs: GatePrograms
    ) -> None:
        done = self.run(programs, tmp_path, "http://127.0.0.1:1")
        assert done.returncode == 1
        assert done.stderr.startswith("GitHub gives no proper answer: ")
        assert done.stderr.count("\n") == 1
