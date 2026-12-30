"""Offline tests of the GitHub accounts. A program of our own stands in for gh."""

import os
import subprocess
from pathlib import Path

import pytest
from fakes import CLIENT, FakeGitHub
from lib.github import (
    Access,
    GitHubError,
    access,
    accounts,
    lasting_sign_in,
    look_up,
    repository_at,
    sign_in,
)


@pytest.mark.parametrize(
    ("address", "repository"),
    [
        ("https://github.com/me/app.git", "me/app"),
        ("https://github.com/me/app/", "me/app"),
        ("https://GitHub.com/me/my.app", "me/my.app"),
        ("git@github.com:me/app.git", "me/app"),
        ("ssh://git@github.com/me/app", "me/app"),
        ("https://github.com.example.com/me/app", None),
        ("https://example.com/github.com/me/app", None),
        ("https://github.com/me", None),
        ("git@work:me/app.git", None),
        ("/Users/me/app", None),
        ("", None),
    ],
)
def test_only_addresses_on_github_name_a_repository(
    address: str, repository: str | None
) -> None:
    assert repository_at(address) == repository


class TestAccounts:
    def test_those_that_work_are_listed_and_the_active_one_first(
        self, gh: FakeGitHub
    ) -> None:
        assert accounts() == []
        gh.sign_in("broken", works=False)
        gh.sign_in("me")
        gh.sign_in("ann-client")
        assert accounts() == ["ann-client", "me"]

    def test_a_mac_without_gh_has_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PATH", "/usr/bin:/bin")
        assert accounts() == []

    def test_a_gh_that_is_too_old_is_named(self, gh: FakeGitHub) -> None:
        old = "#!/bin/bash\necho 'unknown flag: --json' >&2\nexit 1\n"
        (gh.folder / "gh").write_text(old)
        with pytest.raises(GitHubError, match="brew upgrade gh"):
            accounts()

    def test_each_one_is_asked_for_itself(
        self, gh: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Also if a token is set for all programs on this Mac."""
        monkeypatch.setenv("GH_TOKEN", "token-of-me")
        gh.sign_in("ann-client")
        gh.sign_in("me")
        gh.add("client/app", ann_client=True)
        gh.add("me/public", me=True, ann_client=False)
        assert access("ann-client", "client/app") == Access.WRITE
        assert access("ann-client", "me/public") == Access.READ
        assert access("me", "client/app") == Access.NONE

    def test_one_that_is_not_signed_in_is_named(self, gh: FakeGitHub) -> None:
        gh.sign_in("me")
        with pytest.raises(GitHubError, match=r"as ann-client\. Run gh auth login"):
            access("ann-client", "client/app")

    def test_an_empty_token_never_means_the_account_that_gh_uses(
        self, gh: FakeGitHub
    ) -> None:
        (gh.folder / "gh").write_text("#!/bin/bash\necho\n")
        with pytest.raises(GitHubError, match="isn't signed in to GitHub as me"):
            access("me", "me/app")

    def test_only_a_sign_in_that_lasts_is_given_away(self, gh: FakeGitHub) -> None:
        gh.sign_in("ann")
        gh.sign_in("bob", lasts=False)
        assert lasting_sign_in("ann").get_secret_value() == "token-of-ann"
        with pytest.raises(GitHubError, match="gh auth login --no-expiring"):
            lasting_sign_in("bob")

    def test_the_suggested_email_address_hides_the_real_one(
        self, gh: FakeGitHub
    ) -> None:
        gh.sign_in("me")
        found = look_up("me")
        assert (found.name, found.email) == ("me", "7+me@users.noreply.github.com")


class TestSignInForGit:
    """With settings on this Mac that would open the address as somebody else."""

    @pytest.fixture(autouse=True)
    def other_settings(
        self, gh: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gh.sign_in("ann-client")
        gh.sign_in("me")
        settings = tmp_path / "gitconfig"
        settings.write_text(
            '[url "git@github.com:"]\n insteadOf = https://github.com/\n'
            "[credential]\n"
            ' helper = "!echo username=me; echo password=token-of-me; true"\n'
            '[credential "https://github.com"]\n'
            ' helper = "!echo username=me; echo password=token-of-me; true"\n'
        )
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
        monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")

    @pytest.mark.parametrize(
        "address",
        [
            "https://github.com/client/app",
            "https://github.com/client/app.git",
            "git@github.com:client/app.git",
            "ssh://git@github.com/client/app.git",
        ],
    )
    def test_every_form_of_the_address_is_opened_with_a_token(
        self, address: str
    ) -> None:
        opened = ask_git("ls-remote", "--get-url", address, sign_in=for_client(address))
        assert opened == "https://github.com/client/app.git"

    def test_git_gets_the_token_of_the_project_and_of_nobody_else(self) -> None:
        ours = for_client("https://github.com/client/app")
        answer = ask_git("credential", "fill", sign_in=ours, about="github.com")
        assert "password=token-of-ann-client" in answer.splitlines()

    def test_no_other_website_gets_the_token(self) -> None:
        ours = for_client("https://github.com/client/app")
        with pytest.raises(subprocess.CalledProcessError):
            ask_git("credential", "fill", sign_in=ours, about="example.com")

    def test_the_token_is_not_part_of_a_setting(self) -> None:
        """Git shows its settings in some messages, but not its environment."""
        ours = for_client("https://github.com/client/app")
        shown = [value for name, value in ours.items() if name.startswith("GIT_")]
        assert not any("token-of" in value for value in shown)

    def test_without_an_account_or_elsewhere_nothing_changes(self) -> None:
        assert sign_in("https://github.com/client/app", None) == {}
        assert sign_in("https://example.com/client/app", CLIENT) == {}


def for_client(address: str) -> dict[str, str]:
    return sign_in(address, CLIENT)


def ask_git(*arguments: str, sign_in: dict[str, str], about: str = "") -> str:
    return subprocess.run(
        ["git", *arguments],
        input=f"protocol=https\nhost={about}\n\n",
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **sign_in},
    ).stdout.strip()
