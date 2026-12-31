"""The config file of one client's server, shared by all commands."""

from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lib.common import ProjectName
from lib.git import is_address
from lib.shared_folder import EVERYTHING, Shared, is_hidden, is_plain

# You were asked, and the project uses no account.
NO_ACCOUNT: Final = "none"


class GitHubAccount(BaseModel):
    """Who a project is on GitHub. Its commits carry this name and email address."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    login: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=1)
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+$")


type AccountChoice = GitHubAccount | Literal["none"]


def as_account(choice: AccountChoice | None) -> GitHubAccount | None:
    return choice if isinstance(choice, GitHubAccount) else None


class Source(BaseModel):
    """Code that a project starts with. sources.py finds it, parcel.py packs it.

    Or a folder on this Mac that the project shares as a whole. shared_files is ["."] then.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    # A folder on this Mac, or a Git address.
    place: str = Field(min_length=1)
    # The folder on this Mac that has the files below. Only if place is an address.
    folder: str | None = None
    # Files and folders that Git ignores, and that the project gets anyway. What changes
    # on the server stays there, so this is for keys.
    private_files: list[str] = []
    # The same, for data that programs on this Mac keep up to date. What an agent changes
    # stays on the server until the next version from here replaces it.
    copied_files: list[str] = []
    # The same, but changes on the server come back.
    shared_files: list[str] = []
    # You were asked, and the server gets no key to work with this repository on GitHub.
    without_key: bool = False

    @model_validator(mode="after")
    def _names_are_safe(self) -> Self:
        if self.is_whole:
            if self.shared.names != (EVERYTHING,) or is_address(self.place):
                raise ValueError('"." is for a folder on this Mac, without other names')
            return self
        for name in self.shared.names:
            if not is_plain(name):
                raise ValueError(f"{name} is not a way to a file in the project")
        for name in self.shared_files:
            if is_hidden(name):
                raise ValueError(f"{name} is hidden, so it belongs in private_files")
        if self.shared.names and self.folder_here is None:
            raise ValueError("these files need a folder on this Mac")
        return self

    @property
    def is_whole(self) -> bool:
        return EVERYTHING in self.shared_files

    @property
    def folder_here(self) -> Path | None:
        """An address alone has no folder on this Mac."""
        if self.folder:
            return Path(self.folder)
        return None if is_address(self.place) else Path(self.place)

    @property
    def shared(self) -> Shared:
        copies = tuple(self.copied_files)
        to_server = (*self.private_files, *copies)
        return Shared(to_server, tuple(self.shared_files), copies)


# One word, or several in a row. Without a letter or digit, every message would have it.
type BannedWord = Annotated[str, Field(pattern=r"[\p{L}\p{N}]")]


class Server(BaseModel):
    """One server. Changing its image or disk size later would replace it."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{0,30}$")
    profile: str = Field(min_length=1)
    region: str = Field(pattern=r"^[a-z]{2}-[a-z]+-[0-9]$")
    # Empty until the server is created. The wizard then looks up the newest Ubuntu.
    image: str | None = Field(default=None, pattern=r"^ami-[0-9a-f]{17}$")
    instance_type: str = Field(pattern=r"^t4g\.[a-z0-9]+$")
    disk_gib: int = Field(ge=20)
    projects: list[ProjectName] = Field(min_length=1)
    # What setup brings to ~/work of a project, as long as it isn't there.
    sources: dict[ProjectName, list[Source]] = {}
    # One for each project, because clients can know you under different accounts.
    github: dict[ProjectName, AccountChoice] = {}
    # Words that commit messages may not have. The gatekeeper refuses a push with one.
    banned_words: dict[ProjectName, list[BannedWord]] = {}
    # Whether AWS copies the disk every night. Empty until you were asked.
    nightly_copies: bool | None = None
    # Your full sign-in, for what creates a role: the access, wake and copies stacks. Also
    # for the copies themselves, because no other role may delete or put back one.
    admin_profile: str = Field(min_length=1)

    @property
    def stack(self) -> str:
        return f"sleipnr-{self.name}"

    @property
    def code(self) -> list[tuple[ProjectName, Source]]:
        """All code that setup brings, each with its project."""
        return [
            (project, source)
            for project in self.projects
            for source in self.sources.get(project, [])
            if not source.is_whole
        ]

    def account_of(self, project: str) -> GitHubAccount | None:
        return as_account(self.github.get(project))

    def sharing(self, project: str) -> list[Source]:
        """What a project keeps in sync: files of its code, and whole folders."""
        return [one for one in self.sources.get(project, []) if one.shared.names]

    @property
    def sharing_projects(self) -> list[ProjectName]:
        return [project for project in self.projects if self.sharing(project)]

    @property
    def next_project(self) -> ProjectName:
        return f"p{max(int(name[1:]) for name in self.projects) + 1}"
