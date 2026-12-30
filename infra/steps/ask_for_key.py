"""The question for a key with which a project can work on one repository on GitHub."""

import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Final
from urllib.parse import urlencode

from gatekeeper.key_check import check_key, other_private_repositories
from gatekeeper.messages import GateError
from lib.common import InfraError
from lib.git_sign_in import HOST
from lib.github import lasting_sign_in
from lib.json_shapes import ShapeError
from lib.progress import working
from lib.screen import Screen
from lib.server_config import GitHubAccount
from pydantic import SecretStr

KEYS: Final = f"https://{HOST}/settings/personal-access-tokens"
LIMITED_KEY: Final = re.compile(r"github_pat_[A-Za-z0-9_]+")
# What the gatekeeper does for the agent, and nothing more.
RIGHTS: Final = {"contents": "write", "pull_requests": "write", "actions": "read"}
WORKS_FOR_DAYS: Final = 90
# GitHub takes no longer name. The day keeps a new key apart from the one it replaces.
NAME_LENGTH: Final = 40
DAY_LENGTH: Final = len(" 2027-03-30")

LIMITED: Final = "key"
FULL: Final = "gh"
NONE: Final = "none"


class KeyProblemError(InfraError):
    """You get to know why, and are asked again."""


@dataclass(frozen=True, slots=True)
class Need:
    """A project works on this repository, so its gatekeeper needs a key for it."""

    project: str
    repository: str
    # In ~/work of the project.
    folder: str
    account: GitHubAccount

    @property
    def owner(self) -> str:
        return self.repository.split("/")[0]

    @property
    def name(self) -> str:
        return self.repository.split("/")[1]

    def wrong_owner(self, login: str) -> str:
        """GitHub doesn't mind whose key it is, but we do. Empty if all is well."""
        if not login or login.lower() == self.account.login.lower():
            return ""
        return f"it belongs to {login}, not to {self.account.login}"


def ask_for_key(screen: Screen, server: str, need: Need) -> SecretStr | None:
    """None if the project goes on without one."""
    screen.your_turn(_what_to_do(need))
    screen.open_page(page_for(server, need))
    while True:
        try:
            answer = screen.ask_secret(
                f"Paste the key for {need.repository} and press Enter. Nothing appears "
                "while you paste"
            )
            if answer:
                return _limited_key(screen, need, answer)
            other = _choose_other_way(screen, need)
            if other == NONE:
                return None
            if other == FULL:
                return _full_sign_in(need)
        except InfraError as problem:
            screen.say(str(problem))


def _what_to_do(need: Need) -> str:
    return (
        f"{need.project} needs a key to push branches to {need.repository} and to open "
        "pull requests. The agent never sees it. On the page that opens:\n"
        f"  1. Check that you are signed in as {need.account.login}.\n"
        f"  2. Under Repository access, choose Only select repositories and {need.name}. "
        "The rest is filled in.\n"
        "  3. Click Generate token, and copy the key.\n"
        "  4. Come back and paste it here, in this window and nowhere else.\n"
        f"If the page doesn't offer {need.owner} as the resource owner, come back and "
        "press Enter without a key."
    )


def page_for(server: str, need: Need) -> str:
    """GitHub's form for a new key. Only the repository can't be filled in from here."""
    name = f"Sleipnr {need.project} {need.name}"[: NAME_LENGTH - DAY_LENGTH]
    wanted = {
        "name": f"{name} {date.today()}",
        "description": f"For {need.repository}, used by {need.project} on {server}",
        "target_name": need.owner,
        "expires_in": WORKS_FOR_DAYS,
        **RIGHTS,
    }
    return f"{KEYS}/new?{urlencode(wanted)}"


def _limited_key(screen: Screen, need: Need, answer: str) -> SecretStr:
    if not LIMITED_KEY.fullmatch(answer):
        raise KeyProblemError(
            "That is not a limited key. It starts with github_pat_. Nothing was saved."
        )
    if problem := _problem_on_github(need, answer):
        raise KeyProblemError(
            f"The key was not saved, because {problem}. {_way_out(need)}"
        )
    with _asking_github():
        others = other_private_repositories(answer, need.repository)
    if others and not screen.confirm(
        f"This key also opens {others} other private repositories, and it should open "
        f"only {need.repository}. Use it anyway?"
    ):
        raise KeyProblemError(f"The key was not saved. {_way_out(need)}")
    return SecretStr(answer)


def _problem_on_github(need: Need, key: str) -> str:
    with _asking_github():
        found = check_key(key, need.repository)
    return need.wrong_owner(found.login) or found.problem


@contextmanager
def _asking_github() -> Generator[None]:
    try:
        with working("Asking GitHub what the key opens"):
            yield
    except (GateError, ShapeError) as error:
        raise InfraError(str(error)) from error


def _way_out(need: Need) -> str:
    change = (
        f"On {KEYS} you can change what it opens and then paste it here again, or make "
        "a new one."
    )
    if need.owner.lower() == need.account.login.lower():
        return change
    return (
        f"{change} If {need.owner} is an organization, somebody there may have to "
        "approve the key first. Then keep it in your password manager, press Enter "
        f"without a key, and choose {NONE} for now."
    )


def _choose_other_way(screen: Screen, need: Need) -> str:
    login = need.account.login
    screen.say(
        f"  {LIMITED}   try again with a limited key\n"
        f"  {FULL}    the sign-in that gh on this Mac has as {login}. The gatekeeper "
        f"keeps it as well, but it opens everything that {login} can reach. So take it "
        f"only if GitHub offers no limited key for {need.repository}\n"
        f"  {NONE}  no key. The agent can't push to {need.repository}, and can't fetch "
        "from it if it is private"
    )
    question = f"What does {need.project} get for {need.repository}?"
    return screen.choose(question, [LIMITED, FULL, NONE], LIMITED)


def _full_sign_in(need: Need) -> SecretStr:
    key = lasting_sign_in(need.account.login)
    if problem := _problem_on_github(need, key.get_secret_value()):
        raise KeyProblemError(f"The sign-in of gh doesn't help, because {problem}.")
    return key
