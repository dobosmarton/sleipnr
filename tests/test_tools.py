"""Offline tests of the tools that an agent gets."""

from gatekeeper.messages import Wish
from gatekeeper.tools import TOOLS
from lib.json_shapes import look_up


def test_only_a_person_merges_closes_or_approves() -> None:
    assert {str(tool["name"]) for tool in TOOLS} == {
        "confirm_push",
        "list_pull_requests",
        "read_pull_request",
        "open_pull_request",
        "change_pull_request",
        "comment_on_pull_request",
    }


def test_only_your_yes_to_a_push_is_asked_for_every_time() -> None:
    """Without this mark, the agent could answer for you."""
    marked = [tool["name"] for tool in TOOLS if "_meta" in tool]
    assert marked == [Wish.CONFIRM_PUSH]
    assert look_up(TOOLS[0], "_meta", "anthropic/requiresUserInteraction") is True


def test_what_has_to_be_given() -> None:
    needed = {tool["name"]: look_up(tool, "inputSchema", "required") for tool in TOOLS}
    assert needed["change_pull_request"] == ["repository", "number"]
    assert needed["open_pull_request"] == ["repository", "branch", "title", "text"]
