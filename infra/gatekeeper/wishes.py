"""Carries out what an agent asks for with one of its tools."""

from typing import assert_never

from lib.json_shapes import ShapeError, as_texts, number_in, text_in, yes_or_no_in

from gatekeeper.answers import answers_about
from gatekeeper.github_api import GitHubApi
from gatekeeper.messages import Wish
from gatekeeper.pull_requests import GITHUB_NAMES, Proposal, PullRequests
from gatekeeper.rules import Question
from gatekeeper.settings import Settings


def carry_out(
    wish: Wish, details: dict[str, object], settings: Settings, repository: str
) -> dict[str, object]:
    """The details come from the project, so each one is checked before it is used."""
    pull_requests = PullRequests(GitHubApi(settings, repository))
    match wish:
        case Wish.CONFIRM_PUSH:
            answers_about(settings, repository).say_yes(_question_in(details))
            return {}
        case Wish.LIST_PULL_REQUESTS:
            return pull_requests.list_open()
        case Wish.READ_PULL_REQUEST:
            return pull_requests.read(number_in(details, "number"))
        case Wish.OPEN_PULL_REQUEST:
            return pull_requests.open(_proposal_in(details))
        case Wish.CHANGE_PULL_REQUEST:
            return pull_requests.change(
                number_in(details, "number"), _texts_in(details)
            )
        case Wish.COMMENT_ON_PULL_REQUEST:
            number, text = number_in(details, "number"), text_in(details, "text")
            return pull_requests.comment(number, text)
    assert_never(wish)


def _question_in(details: dict[str, object]) -> Question:
    return Question(
        branch=text_in(details, "branch"),
        commit=text_in(details, "commit"),
        private_files=as_texts(details.get("private_files")),
    )


def _proposal_in(details: dict[str, object]) -> Proposal:
    return Proposal(
        branch=text_in(details, "branch"),
        title=text_in(details, "title"),
        text=text_in(details, "text"),
        is_draft=yes_or_no_in(details, "draft", default=True),
    )


def _texts_in(details: dict[str, object]) -> dict[str, str]:
    found = {name: text_in(details, name) for name in GITHUB_NAMES if name in details}
    if not found:
        raise ShapeError("Give a new title, a new text, or both.")
    return found
