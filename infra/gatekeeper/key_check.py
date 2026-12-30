"""What GitHub says about a key. It only asks, and changes nothing there.

The wizard uses this on the Mac before it saves a key, and on the server to see whether the
saved ones still work.
"""

import json
import sys
from base64 import b64encode
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from typing import Final
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from lib.json_shapes import ShapeError, as_object, as_objects, text_in

from gatekeeper.github_api import HEADERS, PAGE, TIMEOUT_SECONDS
from gatekeeper.messages import GateError
from gatekeeper.settings import Settings, read_settings

# Such as "2027-03-30 09:12:11 UTC".
EXPIRES: Final = "GitHub-Authentication-Token-Expiration"
DATE_LENGTH: Final = len("2027-03-30")
# GitHub also says "not found" about a private repository that the key doesn't open.
SAYS_NO: Final = frozenset(
    {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}
)
NO_KEY_YET: Final = "there is none yet"


@dataclass(frozen=True, slots=True)
class GitHub:
    """Where to ask. Tests put something else here."""

    web: str = "https://github.com"
    api: str = "https://api.github.com"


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


def check_key(key: str, repository: str, github: GitHub = ON_GITHUB) -> KeyCheck:
    """Whether it is good enough for one repository."""
    user = _ask(f"{github.api}/user", _for_programs(key))
    if user.status == HTTPStatus.UNAUTHORIZED:
        return KeyCheck(problem="GitHub doesn't accept it")
    login = text_in(as_object(_content(user)), "login")
    expires = user.expires[:DATE_LENGTH]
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
    found = as_objects(_content(_ask(address, _for_programs(key))))
    names = {text_in(one, "full_name").lower() for one in found}
    return len(names - {repository.lower()})


def lines_for_wizard(project: str, settings: Settings) -> Iterator[str]:
    """One for each repository of the project. The keys themselves are not part of it."""
    for repository, folder in settings.repositories.items():
        about = {"project": project, "repository": repository, "folder": folder}
        yield json.dumps({**about, **asdict(_check_saved_key(repository, settings))})


def _check_saved_key(repository: str, settings: Settings) -> KeyCheck:
    key = settings.key_of(repository)
    if not key:
        return KeyCheck(problem=NO_KEY_YET)
    return check_key(key, repository, GitHub(settings.github, settings.api))


def _for_programs(key: str) -> str:
    return f"Bearer {key}"


def _for_git(key: str) -> str:
    return f"Basic {b64encode(f'x-access-token:{key}'.encode()).decode()}"


def _opens(address: str, sign_in: str) -> bool:
    answer = _ask(address, sign_in)
    if answer.status not in {HTTPStatus.OK, *SAYS_NO}:
        raise _no_proper_answer(answer.status)
    return answer.status == HTTPStatus.OK


def _content(answer: Answer) -> object:
    try:
        content: object = json.loads(answer.text)
    except ValueError as error:
        raise _no_proper_answer(answer.status) from error
    return content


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
        raise _no_proper_answer(error) from error


def _no_proper_answer(reason: object) -> GateError:
    return GateError(f"GitHub gives no proper answer: {reason}")


def main() -> int:
    project, settings = sys.argv[1:]
    try:
        for line in lines_for_wizard(project, read_settings(Path(settings))):
            print(line)
    except (GateError, ShapeError) as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
