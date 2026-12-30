"""The question which GitHub account a project uses. You can have one for each client."""

from collections.abc import Mapping, Sequence
from typing import Final

from lib.github import Access, access, accounts, look_up, repository_at
from lib.progress import working
from lib.screen import Screen
from lib.server_config import (
    NO_ACCOUNT,
    AccountChoice,
    GitHubAccount,
    Server,
    Source,
)
from lib.sources import SourceError, address_of, own_author

EMAIL: Final = r"[^\s@]+@[^\s@]+"

# What each account may do in each repository.
type Rights = Mapping[str, Mapping[str, Access]]


def repositories_of(sources: Sequence[Source]) -> list[str]:
    """Those on GitHub, each once."""
    found = (repository_at(address_of(source)) for source in sources)
    return list(dict.fromkeys(one for one in found if one))


def projects_without_choice(server: Server) -> list[str]:
    """They have code on GitHub, and you were not asked yet."""
    return [
        project
        for project in server.projects
        if project not in server.github
        and repositories_of(server.sources.get(project, []))
    ]


def choose_account(
    screen: Screen,
    project: str,
    sources: Sequence[Source],
    before: AccountChoice | None = None,
) -> AccountChoice | None:
    """Ask only if more than one could be right. An account that is set stays.

    None if there is nothing to ask, because no code of the project is on GitHub.
    """
    repositories = repositories_of(sources)
    if not repositories:
        return before
    if isinstance(before, GitHubAccount):
        _check_fits(project, before.login, repositories)
        return before
    rights = _look_at(repositories)
    if not rights:
        screen.say(
            f"This Mac isn't signed in to GitHub, so {project} has no account there. "
            "Private code needs one. infra/README.md says how to add it later."
        )
        return NO_ACCOUNT
    login = _pick(screen, project, repositories, rights)
    if login is None:
        return NO_ACCOUNT
    return _with_author(screen, project, look_up(login), sources[-1])


def _check_fits(project: str, login: str, repositories: Sequence[str]) -> None:
    with working(f"Looking what {login} can open on GitHub"):
        closed = [one for one in repositories if access(login, one) == Access.NONE]
    if closed:
        raise SourceError(
            f"{project} uses the GitHub account {login}, which can't open "
            f"{', '.join(closed)}. A project has only one account, so add this code as "
            "another project."
        )


def _look_at(repositories: Sequence[str]) -> Rights:
    """Empty if this Mac isn't signed in to GitHub."""
    with working("Looking which of your GitHub accounts can open it"):
        return {
            login: {one: access(login, one) for one in repositories}
            for login in accounts()
        }


def _pick(
    screen: Screen, project: str, repositories: Sequence[str], rights: Rights
) -> str | None:
    """The one that can change the most. None if the project gets no account."""
    able = [login for login, may in rights.items() if min(may.values()) > Access.NONE]
    if not able:
        _check_not_mixed(repositories, rights)
        return None
    writable = {
        login: list(rights[login].values()).count(Access.WRITE) for login in able
    }
    most = max(writable.values())
    best = [login for login in able if writable[login] == most]
    question = f"Which GitHub account is for {project}?"
    if most == 0:
        screen.say("Your GitHub accounts can read this code, but not change it.")
        answer = screen.choose(question, [*best, NO_ACCOUNT], NO_ACCOUNT)
        return None if answer == NO_ACCOUNT else answer
    if len(best) == 1:
        return best[0]
    screen.say("More than one of your GitHub accounts can change this code.")
    return screen.choose(question, best, best[0])


def _check_not_mixed(repositories: Sequence[str], rights: Rights) -> None:
    """The last one is new. If no account opens it, git tries your other sign-ins."""
    if any(may[repositories[-1]] > Access.NONE for may in rights.values()):
        raise SourceError(
            f"None of your GitHub accounts can open all of these: "
            f"{', '.join(repositories)}. A project has only one account, so add this "
            "code as another project."
        )


def _with_author(
    screen: Screen, project: str, account: GitHubAccount, source: Source
) -> GitHubAccount:
    hint = (
        f"The suggestion is GitHub's own address for {account.login}. It hides yours."
    )
    if author := own_author(source):
        changed = {"name": author.name, "email": author.email}
        account = account.model_copy(update=changed)
        hint = "The suggestion is what the folder on this Mac uses."
    screen.say(
        f"{project} uses your GitHub account {account.login}. Its commits carry the name "
        f"{account.name} and an email address. Everyone who can see the code can see "
        f"both. {hint}"
    )
    question = f"Which email address do commits in {project} carry?"
    email = screen.ask(question, EMAIL, account.email)
    return account.model_copy(update={"email": email})
