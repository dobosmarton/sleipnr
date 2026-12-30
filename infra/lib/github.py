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

from pydantic import BaseModel, Field, SecretStr

from lib.common import InfraError, parse
from lib.git_sign_in import HOST, environment_for
from lib.server_config import GitHubAccount

ADDRESS: Final = re.compile(
    rf"(?:https://|(?:ssh://)?git@){re.escape(HOST)}[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?",
    re.IGNORECASE,
)
NOT_FOUND: Final = "(HTTP 404)"
# gh prefers these to every account that you signed in with.
TOKEN_FOR_GH: Final = "GH_TOKEN"
OTHER_TOKENS: Final = (TOKEN_FOR_GH, "GITHUB_TOKEN")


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
    # Only newer sign-ins have it. They last for hours, and gh renews them by itself.
    expires: str | None = Field(alias="tokenExpiresAt", default=None)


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
    working = [one for one in _known() if one.state == "success"]
    return [one.login for one in sorted(working, key=lambda one: not one.active)]


def _known() -> list[SignedIn]:
    try:
        answer = _gh("auth", "status", "--json", "hosts")
    except GitHubError as error:
        if "unknown flag" in str(error):
            raise GitHubError("gh is too old. Run brew upgrade gh first.") from error
        raise
    return parse(Status, answer).hosts.get(HOST, [])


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
    """What git needs to open this one address as this account. Without one, nothing."""
    repository = repository_at(address)
    if account is None or repository is None:
        return {}
    return environment_for(repository, address, _token_of(account.login))


def lasting_sign_in(login: str) -> SecretStr:
    """To give away. It can do everything that this account can."""
    token = _token_of(login)
    if any(one.login == login and one.expires for one in _known()):
        raise GitHubError(
            f"The sign-in of gh as {login} lasts only a few hours, and only gh on this "
            "Mac can renew it. Run gh auth login --no-expiring and sign in again."
        )
    return SecretStr(token)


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
