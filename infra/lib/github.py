"""The GitHub accounts that this Mac is signed in to, through GitHub's own command, gh.

You can have one for each client, and gh uses only one of them at a time. So everything
here says which account it is for, and it doesn't matter which one gh would use.
"""

import os
import re
import shutil
import subprocess
from enum import IntEnum
from typing import Final

from pydantic import BaseModel

from lib.common import InfraError, parse
from lib.server_config import GitHubAccount

HOST: Final = "github.com"
ADDRESS: Final = re.compile(
    rf"(?:https://|(?:ssh://)?git@){re.escape(HOST)}[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?",
    re.IGNORECASE,
)
NOT_FOUND: Final = "(HTTP 404)"
# gh prefers these to every account that you signed in with.
TOKEN_FOR_GH: Final = "GH_TOKEN"
OTHER_TOKENS: Final = (TOKEN_FOR_GH, "GITHUB_TOKEN")
# Git asks this program for the sign-in. The token itself isn't in the command.
TOKEN_FOR_GIT: Final = "SLEIPNR_GITHUB_TOKEN"
ANSWER_GIT: Final = (
    f'!f() {{ echo username=x-access-token; echo "password=${TOKEN_FOR_GIT}"; }}; f'
)


class GitHubError(InfraError):
    pass


class Access(IntEnum):
    NONE = 0
    READ = 1
    WRITE = 2


class SignedIn(BaseModel):
    login: str
    active: bool
    state: str


class Status(BaseModel):
    hosts: dict[str, list[SignedIn]]


class Permissions(BaseModel):
    push: bool = False


class Repository(BaseModel):
    permissions: Permissions = Permissions()


class User(BaseModel):
    id: int
    login: str
    name: str | None = None


def repository_at(address: str) -> str | None:
    """Such as "me/app". None if the address isn't on GitHub."""
    found = ADDRESS.fullmatch(address)
    return found[1] if found else None


def accounts() -> list[str]:
    """Those whose sign-in works, and first the one that gh uses now."""
    if shutil.which("gh") is None:
        return []
    try:
        answer = _gh("auth", "status", "--json", "hosts")
    except GitHubError as error:
        if "unknown flag" in str(error):
            raise GitHubError("gh is too old. Run brew upgrade gh first.") from error
        raise
    known = parse(Status, answer).hosts.get(HOST, [])
    working = [one for one in known if one.state == "success"]
    return [one.login for one in sorted(working, key=lambda one: not one.active)]


def access(login: str, repository: str) -> Access:
    try:
        answer = _gh("api", f"repos/{repository}", token=_token_of(login))
    except GitHubError as error:
        # GitHub says the same about a private repository and about one that isn't there.
        if NOT_FOUND in str(error):
            return Access.NONE
        raise
    can_push = parse(Repository, answer).permissions.push
    return Access.WRITE if can_push else Access.READ


def look_up(login: str) -> GitHubAccount:
    """With the email address that GitHub offers to those who keep theirs private."""
    user = parse(User, _gh("api", "user", token=_token_of(login)))
    return GitHubAccount(
        login=user.login,
        name=user.name or user.login,
        email=f"{user.id}+{user.login}@users.noreply.github.com",
    )


def sign_in(address: str, account: GitHubAccount | None) -> dict[str, str]:
    """What git needs to open this one address as this account. Without one, nothing.

    It goes through the environment, so git saves none of it, and it counts more than what
    is set on this Mac: another account, an SSH key, or a rule that changes addresses.
    """
    repository = repository_at(address)
    if account is None or repository is None:
        return {}
    settings = {
        f"url.https://{HOST}/{repository}.git.insteadOf": address,
        # Empty means: forget every program that was set to answer before.
        "credential.helper": "",
        f"credential.https://{HOST}.helper": ANSWER_GIT,
    }
    environment = {
        TOKEN_FOR_GIT: _token_of(account.login),
        "GIT_CONFIG_COUNT": str(len(settings)),
    }
    for number, (key, value) in enumerate(settings.items()):
        environment[f"GIT_CONFIG_KEY_{number}"] = key
        environment[f"GIT_CONFIG_VALUE_{number}"] = value
    return environment


def _token_of(login: str) -> str:
    """Never empty, because gh would then go on as the account that it uses now."""
    problem = f"This Mac isn't signed in to GitHub as {login}. Run gh auth login first."
    try:
        token = _gh("auth", "token", "--hostname", HOST, "--user", login).strip()
    except (GitHubError, FileNotFoundError) as error:
        raise GitHubError(problem) from error
    if not token:
        raise GitHubError(problem)
    return token


def _gh(*arguments: str, token: str | None = None) -> str:
    environment = {
        name: value for name, value in os.environ.items() if name not in OTHER_TOKENS
    }
    if token is not None:
        environment[TOKEN_FOR_GH] = token
    done = subprocess.run(
        ["gh", *arguments], capture_output=True, text=True, check=False, env=environment
    )
    if done.returncode != 0:
        raise GitHubError(done.stderr.strip())
    return done.stdout
