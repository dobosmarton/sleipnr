"""What an agent can do with pull requests: read all, and write in its own.

There is no way to merge, close or approve one here. Those stay with a person.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Final

from lib.json_shapes import as_object, as_objects, look_up, text_in

from gatekeeper.github_api import PAGE, GitHubApi
from gatekeeper.messages import GateError
from gatekeeper.rules import refused_to_open, refused_to_write

# The texts that can change: their names here, and the ones that GitHub has for them.
GITHUB_NAMES: Final = {"title": "title", "text": "body"}
# GitHub's own words. On its free plan, private repositories have no drafts.
NO_DRAFTS: Final = "Draft pull requests are not supported"
OPENED: Final = "Show the person you work for its address, as a link."
OPENED_WITHOUT_DRAFT: Final = (
    f"{OPENED} Also say that GitHub has no drafts in this repository, so it is open for "
    "review already."
)


@dataclass(frozen=True, slots=True)
class Proposal:
    """A pull request that isn't opened yet."""

    branch: str
    title: str
    text: str
    is_draft: bool


class PullRequests:
    def __init__(self, api: GitHubApi) -> None:
        self._api = api

    def list_open(self) -> dict[str, object]:
        """The newest ones. GitHub gives a page at a time, and one is enough here."""
        return {
            "pull_requests": [_summary(one) for one in self._api.get_page("/pulls")]
        }

    def read(self, number: int) -> dict[str, object]:
        found = self._api.get(f"/pulls/{number}")
        return {
            **_summary(found),
            "text": found.get("body"),
            "state": "merged" if found.get("merged") else found.get("state"),
            "can_be_merged": found.get("mergeable"),
            "tests": self._tests_of(look_up(found, "head", "sha")),
            "reviews": self._said(f"/pulls/{number}/reviews", "state"),
            "comments": self._said(f"/issues/{number}/comments", "created_at"),
            "comments_on_lines": self._said(
                f"/pulls/{number}/comments", "path", "line"
            ),
        }

    def open(self, proposal: Proposal) -> dict[str, object]:
        """Into the main branch of the repository, whatever its name is."""
        _stop_for(refused_to_open(proposal.branch))
        into = text_in(self._api.get(), "default_branch")
        try:
            opened, advice = self._send(proposal, into), OPENED
        except GateError as problem:
            if not proposal.is_draft or NO_DRAFTS not in str(problem):
                raise
            opened = self._send(replace(proposal, is_draft=False), into)
            advice = OPENED_WITHOUT_DRAFT
        return {**_summary(opened), "next": advice}

    def change(self, number: int, texts: Mapping[str, str]) -> dict[str, object]:
        """texts has a new title, a new text, or both."""
        self._stop_for_others(number)
        content = {GITHUB_NAMES[name]: text for name, text in texts.items()}
        return _summary(self._api.send("PATCH", f"/pulls/{number}", content))

    def comment(self, number: int, text: str) -> dict[str, object]:
        self._stop_for_others(number)
        path = f"/issues/{number}/comments"  # GitHub keeps these with the issues
        return {"address": self._api.send("POST", path, {"body": text}).get("html_url")}

    def _send(self, proposal: Proposal, into: str) -> dict[str, object]:
        content = {
            "head": proposal.branch,
            "base": into,
            "title": proposal.title,
            "body": proposal.text,
            "draft": proposal.is_draft,
        }
        return self._api.send("POST", "/pulls", content)

    def _stop_for_others(self, number: int) -> None:
        head = as_object(self._api.get(f"/pulls/{number}").get("head"))
        home = str(look_up(head, "repo", "full_name"))
        is_from_here = home.casefold() == self._api.repository.casefold()
        _stop_for(refused_to_write(text_in(head, "ref"), is_from_here=is_from_here))

    def _tests_of(self, commit: object) -> object:
        """A limited key may lack this right, and the rest is still useful without it."""
        try:
            runs = self._api.get(f"/actions/runs?per_page={PAGE}&head_sha={commit}")
        except GateError as problem:
            return f"They can't be read. {problem}"
        return [
            {
                "name": one.get("name"),
                "result": one.get("conclusion") or one.get("status"),
                "address": one.get("html_url"),
            }
            for one in as_objects(runs.get("workflow_runs"))
        ]

    def _said(self, path: str, *details: str) -> list[dict[str, object]]:
        return [
            {
                "author": look_up(one, "user", "login"),
                **{name: one.get(name) for name in details},
                "text": one.get("body"),
            }
            for one in self._api.get_all(path)
        ]


def _summary(found: Mapping[str, object]) -> dict[str, object]:
    return {
        "number": found.get("number"),
        "title": found.get("title"),
        "author": look_up(found, "user", "login"),
        "branch": look_up(found, "head", "ref"),
        "into": look_up(found, "base", "ref"),
        "is_draft": found.get("draft"),
        "address": found.get("html_url"),
    }


def _stop_for(reason: str | None) -> None:
    if reason:
        raise GateError(reason)
