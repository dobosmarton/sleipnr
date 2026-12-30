"""Asks GitHub about one repository, and writes there.

Only the gatekeeper's own code decides what is asked. Nothing that a project sends becomes
part of an address without a check.
"""

import json
from collections.abc import Iterator, Mapping
from http import HTTPStatus
from http.client import HTTPException
from typing import Final, Literal
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from lib.json_shapes import as_object, as_objects, look_up

from gatekeeper.messages import GateError, KeyRefusedError
from gatekeeper.settings import Settings

TIMEOUT_SECONDS: Final = 10
PAGE: Final = 100
HEADERS: Final = {
    "Accept": "application/vnd.github+json",
    "Content-Type": "application/json",
    "X-GitHub-Api-Version": "2026-03-10",
}

type Method = Literal["GET", "POST", "PATCH"]


class GitHubApi:
    def __init__(self, settings: Settings, repository: str) -> None:
        self.repository = repository
        self._address = f"{settings.api}/repos/{repository}"
        self._key = settings.key_of(repository)

    def get(self, path: str = "") -> dict[str, object]:
        return as_object(self._ask("GET", path))

    def get_page(self, path: str, number: int = 1) -> list[dict[str, object]]:
        return as_objects(self._ask("GET", f"{path}?per_page={PAGE}&page={number}"))

    def get_all(self, path: str) -> list[dict[str, object]]:
        return [one for page in self._pages(path) for one in page]

    def send(
        self, method: Method, path: str, content: Mapping[str, object]
    ) -> dict[str, object]:
        return as_object(self._ask(method, path, json.dumps(content).encode()))

    def _pages(self, path: str) -> Iterator[list[dict[str, object]]]:
        number = 1
        while page := self.get_page(path, number):
            yield page
            if len(page) < PAGE:
                return
            number += 1

    def _ask(self, method: Method, path: str, content: bytes | None = None) -> object:
        request = Request(self._address + path, content, HEADERS, method=method)
        if self._key:
            # The key doesn't follow if GitHub sends us to another address.
            request.add_unredirected_header("Authorization", f"Bearer {self._key}")
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
                found: object = json.load(answer)
        except HTTPError as error:
            with error:
                if error.code == HTTPStatus.UNAUTHORIZED:
                    raise KeyRefusedError from error
                raise GateError(_reason_in(error)) from error
        except (OSError, HTTPException, ValueError) as error:
            raise GateError(f"GitHub gives no proper answer: {error}") from error
        return found


def _reason_in(error: HTTPError) -> str:
    """GitHub explains most errors, such as that a pull request exists already."""
    try:
        said: object = json.load(error)
    except (OSError, HTTPException, ValueError):
        said = None
    details = look_up(said, "errors")
    more = details if isinstance(details, list) else []
    reasons = [
        one if isinstance(one, str) else look_up(one, "message")
        for one in (said, *more)
    ]
    text = " ".join(str(reason) for reason in reasons if reason)
    return f"GitHub says no ({error.code}). {text}".strip()
