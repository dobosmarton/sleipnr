"""Offline tests of what an agent may push."""

import pytest
from gatekeeper.rules import (
    MOST_FILES_SHOWN,
    Change,
    question_about,
    refused_by_contents,
    refused_by_name,
    refused_to_open,
    refused_to_write,
)

NOTHING = "0" * 40
OLD, NEW = "a" * 40, "b" * 40
OWN = "refs/heads/agent/fix"


def test_the_agents_own_branch_is_fine() -> None:
    assert refused_by_name(Change(NOTHING, NEW, OWN)) is None
    assert refused_by_name(Change(OLD, NEW, OWN)) is None


@pytest.mark.parametrize(
    "ref",
    [
        "refs/heads/main",
        "refs/heads/agentx/fix",
        "refs/heads/Agent/fix",
        "refs/heads/x/agent/fix",
        "refs/tags/agent/fix",
        "refs/pull/1/head",
        "agent/fix",
    ],
)
def test_everything_else_is_not(ref: str) -> None:
    assert refused_by_name(Change(OLD, NEW, ref))


def test_a_name_can_not_hide_anything() -> None:
    for name in ("a\u202eb", "a\u00a0b", "a\udcffb"):
        reason = refused_by_name(Change(NOTHING, NEW, f"{OWN}{name}"))
        assert reason
        assert reason.isprintable()


def test_nothing_gets_deleted() -> None:
    assert refused_by_name(Change(OLD, NOTHING, OWN))


def test_only_the_workflows_themselves_are_out_of_bounds() -> None:
    change = Change(OLD, NEW, OWN)
    near = ["docs/.github/workflows/a.yml", ".github/dependabot.yml"]
    assert refused_by_contents(change, near, rewrites=False, merges_many=False) is None
    for inside in (".github/workflows/a.yml", ".github/workflows", ".github"):
        assert refused_by_contents(change, [inside], rewrites=False, merges_many=False)


def test_pull_requests_come_from_the_agents_own_branches() -> None:
    assert refused_to_open("agent/fix") is None
    assert refused_to_open("main")
    assert refused_to_open("someone:agent/fix")


def test_the_agent_writes_only_in_its_own_pull_requests() -> None:
    assert refused_to_write("agent/fix", is_from_here=True) is None
    assert refused_to_write("agent/fix", is_from_here=False)
    assert refused_to_write("fix", is_from_here=True)


def test_you_get_asked_about_new_branches_and_private_files() -> None:
    assert question_about(Change(NOTHING, NEW, OWN), [])
    assert question_about(Change(OLD, NEW, OWN), [".env"])
    assert question_about(Change(OLD, NEW, OWN), []) is None


def test_a_name_can_not_change_how_the_question_looks() -> None:
    asked = question_about(Change(OLD, NEW, OWN), ["a\n\x1b[2Jharmless"])
    assert asked
    assert asked.private_files == ("'a\\n\\x1b[2Jharmless'",)


def test_a_long_list_says_how_many_are_left_out() -> None:
    names = [f"{number:03}" for number in range(MOST_FILES_SHOWN + 5)]
    asked = question_about(Change(OLD, NEW, OWN), names)
    assert asked
    assert len(asked.private_files) == MOST_FILES_SHOWN + 1
    assert asked.private_files[-1] == "and 5 more"
