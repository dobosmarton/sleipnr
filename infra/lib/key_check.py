"""What GitHub says about a key before the wizard saves it.

It only asks, and changes nothing there. The program on the server asks the same about the
saved ones: see internal/github/key_check.go.
"""

from base64 import b64encode
from dataclasses import dataclass
from http import HTTPStatus
from http.client import HTTPException
from typing import Final
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError

from lib.common import InfraError
from lib.git_sign_in import HOST

TIMEOUT_SECONDS: Final = 10
PAGE: Final = 100
HEADERS: Final = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2026-03-10",
}
# Such as "2027-03-30 09:12:11 UTC".
EXPIRES: Final = "GitHub-Authentication-Token-Expiration"
DATE_LENGTH: Final = len("2027-03-30")
# GitHub also says "not found" about a private repository that the key doesn't open.
SAYS_NO: Final = frozenset(
    {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}
)


class NoProperAnswerError(InfraError):
    """It says nothing about the key."""

    def __init__(self, reason: object) -> None:
        super().__init__(f"GitHub gives no proper answer: {reason}")


@dataclass(frozen=True, slots=True)
class GitHub:
    """Where to ask. Tests put something else here."""

    web: str = f"https://{HOST}"
    api: str = f"https://api.{HOST}"


ON_GITHUB: Final = GitHub()


@dataclass(frozen=True, slots=True)
class KeyCheck:
    # Whose key it is. Empty if GitHub doesn't accept it.
    login: str = ""
    # The day on which it stops working. Empty if there is none.
    expires: str = ""
    # Why a project couldn't work with it. Empty if it could.
    problem: str = ""


@dataclass(frozen=True, slots=True)
class Answer:
    status: int
    expires: str = ""
    text: bytes = b""


class KeyOwner(BaseModel):
    model_config = ConfigDict(frozen=True)

    login: str = Field(min_length=1)


class OpenedRepository(BaseModel):
    model_config = ConfigDict(frozen=True)

    full_name: str


class OpenedRepositories(RootModel[tuple[OpenedRepository, ...]]):
    model_config = ConfigDict(frozen=True)


def check_key(key: str, repository: str, github: GitHub = ON_GITHUB) -> KeyCheck:
    """Whether it is good enough for one repository."""
    answer = _ask(f"{github.api}/user", _for_programs(key))
    if answer.status == HTTPStatus.UNAUTHORIZED:
        return KeyCheck(problem="GitHub doesn't accept it")
    login = _content(KeyOwner, answer).login
    expires = answer.expires[:DATE_LENGTH]
    return KeyCheck(login, expires, _problem(key, repository, github))


def _problem(key: str, repository: str, github: GitHub) -> str:
    if not _opens(f"{github.api}/repos/{repository}", _for_programs(key)):
        return f"it doesn't open {repository}"
    # The first question of every push. Everyone may read a public repository, so only
    # this shows whether the key may change it.
    push = f"{github.web}/{repository}.git/info/refs?service=git-receive-pack"
    if not _opens(push, _for_git(key)):
        return f"it may not change {repository}"
    return ""


def other_private_repositories(
    key: str, repository: str, github: GitHub = ON_GITHUB
) -> int:
    """How many the key opens that it isn't for. More than a page counts as a page."""
    address = f"{github.api}/user/repos?visibility=private&per_page={PAGE}"
    found = _content(OpenedRepositories, _ask(address, _for_programs(key)))
    names = {one.full_name.lower() for one in found.root}
    return len(names - {repository.lower()})


def _for_programs(key: str) -> str:
    return f"Bearer {key}"


def _for_git(key: str) -> str:
    return f"Basic {b64encode(f'x-access-token:{key}'.encode()).decode()}"


def _opens(address: str, sign_in: str) -> bool:
    answer = _ask(address, sign_in)
    if answer.status not in {HTTPStatus.OK, *SAYS_NO}:
        raise NoProperAnswerError(answer.status)
    return answer.status == HTTPStatus.OK


def _content[T: BaseModel](model: type[T], answer: Answer) -> T:
    try:
        return model.model_validate_json(answer.text)
    except ValidationError as error:
        raise NoProperAnswerError(answer.status) from error


def _ask(address: str, sign_in: str) -> Answer:
    request = Request(address, headers=HEADERS)
    # The key doesn't follow if GitHub sends us to another address.
    request.add_unredirected_header("Authorization", sign_in)
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
            expires = answer.headers.get(EXPIRES, "")
            return Answer(answer.status, expires, answer.read())
    except HTTPError as error:
        with error:
            return Answer(error.code)
    except (OSError, HTTPException) as error:
        raise NoProperAnswerError(error) from error
