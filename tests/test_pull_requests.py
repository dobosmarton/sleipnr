"""Offline tests of what an agent can do with pull requests."""

from dataclasses import replace
from pathlib import Path

import pytest
from fakes import Answer, FakeApi, open_api
from gatekeeper.messages import GateError
from gatekeeper.pull_requests import (
    OPENED,
    OPENED_WITHOUT_DRAFT,
    Proposal,
    PullRequests,
)
from lib.json_shapes import ShapeError, look_up

APP = "/repos/me/app"
ADDRESS = "https://github.com/me/app/pull/7"
DRAFT = Proposal("agent/fix", "Fix", "Why", is_draft=True)
READY = replace(DRAFT, is_draft=False)


def on_github(branch: str = "agent/fix", home: str | None = "me/app") -> object:
    """As GitHub describes one, with a few of the many facts that nobody needs here."""
    return {
        "number": 7,
        "title": "Fix",
        "body": "Why",
        "state": "open",
        "merged": False,
        "mergeable": True,
        "draft": False,
        "html_url": ADDRESS,
        "user": {"login": "me", "id": 1},
        "head": {
            "ref": branch,
            "sha": "abc",
            "repo": {"full_name": home} if home else None,
        },
        "base": {"ref": "main", "sha": "def"},
        "node_id": "x",
    }


@pytest.fixture
def pulls(tmp_path: Path, api: FakeApi) -> PullRequests:
    api.answers["GET", APP] = {"default_branch": "develop"}
    api.answers["GET", f"{APP}/pulls/7"] = on_github()
    return PullRequests(open_api(tmp_path, api.address))


def test_the_list_says_what_each_one_is(api: FakeApi, pulls: PullRequests) -> None:
    api.answers["GET", f"{APP}/pulls"] = [on_github()]
    assert pulls.list_open() == {
        "pull_requests": [
            {
                "number": 7,
                "title": "Fix",
                "author": "me",
                "branch": "agent/fix",
                "into": "main",
                "is_draft": False,
                "address": ADDRESS,
            }
        ]
    }


def test_reading_one_shows_what_others_said(api: FakeApi, pulls: PullRequests) -> None:
    ann = {"user": {"login": "ann"}}
    run = {"name": "Tests", "status": "completed", "conclusion": "failure"}
    waiting = {"name": "Build", "status": "queued", "conclusion": None}
    api.answers["GET", f"{APP}/actions/runs"] = {"workflow_runs": [run, waiting]}
    api.answers["GET", f"{APP}/pulls/7/reviews"] = [
        {**ann, "state": "CHANGES_REQUESTED", "body": "Almost"}
    ]
    api.answers["GET", f"{APP}/issues/7/comments"] = [
        {**ann, "created_at": "2026-12-30", "body": "Hi"}
    ]
    api.answers["GET", f"{APP}/pulls/7/comments"] = [
        {**ann, "path": "a.txt", "line": 3, "body": "Typo"}
    ]
    found = pulls.read(7)
    assert (found["text"], found["state"]) == ("Why", "open")
    assert found["tests"] == [
        {"name": "Tests", "result": "failure", "address": None},
        {"name": "Build", "result": "queued", "address": None},
    ]
    assert found["reviews"] == [
        {"author": "ann", "state": "CHANGES_REQUESTED", "text": "Almost"}
    ]
    assert found["comments"] == [
        {"author": "ann", "created_at": "2026-12-30", "text": "Hi"}
    ]
    assert found["comments_on_lines"] == [
        {"author": "ann", "path": "a.txt", "line": 3, "text": "Typo"}
    ]


def test_reading_works_without_the_right_to_see_tests(
    api: FakeApi, pulls: PullRequests
) -> None:
    api.answers["GET", f"{APP}/actions/runs"] = Answer({"message": "No right"}, 403)
    for path in ("pulls/7/reviews", "issues/7/comments", "pulls/7/comments"):
        api.answers["GET", f"{APP}/{path}"] = []
    assert "(403). No right" in str(pulls.read(7)["tests"])


@pytest.mark.parametrize("proposal", [DRAFT, READY])
def test_a_new_one_goes_into_the_main_branch(
    api: FakeApi, pulls: PullRequests, proposal: Proposal
) -> None:
    api.answers["POST", f"{APP}/pulls"] = on_github()
    opened = pulls.open(proposal)
    assert (opened["address"], opened["next"]) == (ADDRESS, OPENED)
    (written,) = api.written()
    assert written.content == {
        "head": "agent/fix",
        "base": "develop",
        "title": "Fix",
        "body": "Why",
        "draft": proposal.is_draft,
    }


def refuse_drafts(sent: object) -> object:
    """As GitHub does it in a private repository on its free plan."""
    if look_up(sent, "draft"):
        said = "Draft pull requests are not supported in this repository."
        return Answer({"message": said}, 422)
    return on_github()


def test_it_opens_a_normal_one_where_github_has_no_drafts(
    api: FakeApi, pulls: PullRequests
) -> None:
    api.answers["POST", f"{APP}/pulls"] = refuse_drafts
    opened = pulls.open(DRAFT)
    assert (opened["address"], opened["next"]) == (ADDRESS, OPENED_WITHOUT_DRAFT)
    assert [look_up(one.content, "draft") for one in api.written()] == [True, False]


def test_it_never_tries_twice_after_another_reason(
    api: FakeApi, pulls: PullRequests
) -> None:
    said = {"message": "A pull request already exists."}
    api.answers["POST", f"{APP}/pulls"] = Answer(said, 422)
    with pytest.raises(GateError, match="already exists"):
        pulls.open(DRAFT)
    assert len(api.written()) == 1


def test_nothing_is_asked_for_a_branch_of_someone_else(
    api: FakeApi, pulls: PullRequests
) -> None:
    with pytest.raises(GateError, match="is not yours"):
        pulls.open(replace(DRAFT, branch="main"))
    assert api.asked == []


def test_the_agent_writes_in_its_own(api: FakeApi, pulls: PullRequests) -> None:
    api.answers["PATCH", f"{APP}/pulls/7"] = on_github()
    api.answers["POST", f"{APP}/issues/7/comments"] = {"html_url": f"{ADDRESS}#1"}
    pulls.change(7, {"title": "Better", "text": "New"})
    assert pulls.comment(7, "Done") == {"address": f"{ADDRESS}#1"}
    assert [(one.path, one.content) for one in api.written()] == [
        (f"{APP}/pulls/7", {"title": "Better", "body": "New"}),
        (f"{APP}/issues/7/comments", {"body": "Done"}),
    ]


@pytest.mark.parametrize(
    ("branch", "home"),
    [("fix", "me/app"), ("agent/fix", "stranger/app"), ("agent/fix", None)],
    ids=["a person's branch", "same name in a copy", "the copy is gone"],
)
def test_the_agent_never_writes_in_those_of_others(
    api: FakeApi, pulls: PullRequests, branch: str, home: str | None
) -> None:
    api.answers["GET", f"{APP}/pulls/7"] = on_github(branch, home)
    with pytest.raises(GateError, match="is not yours"):
        pulls.change(7, {"title": "Better"})
    with pytest.raises(GateError, match="is not yours"):
        pulls.comment(7, "Done")
    assert api.written() == []


def test_github_may_write_the_name_of_the_repository_differently(
    api: FakeApi, pulls: PullRequests
) -> None:
    api.answers["GET", f"{APP}/pulls/7"] = on_github(home="Me/App")
    api.answers["POST", f"{APP}/issues/7/comments"] = {"html_url": ADDRESS}
    assert pulls.comment(7, "Done")


def test_nothing_is_written_if_github_leaves_something_out(
    api: FakeApi, pulls: PullRequests
) -> None:
    api.answers["GET", APP] = {}
    api.answers["GET", f"{APP}/pulls/7"] = {"number": 7}
    with pytest.raises(ShapeError):
        pulls.open(DRAFT)
    with pytest.raises(ShapeError):
        pulls.comment(7, "Done")
    assert api.written() == []
