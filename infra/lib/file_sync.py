"""Keeps the shared files of a project the same on this Mac and on the server.

The program that does it is cmd/sleipnr, and its code is in internal/mac. Here is how the
wizard uses it.
"""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from lib import mac_program
from lib.common import parse
from lib.config_files import ConfigFiles
from lib.server_config import Source
from lib.sources import folder_name

# Outdated is also a program that doesn't run.
type State = Literal["absent", "outdated", "running"]


class Result(BaseModel):
    """How the two sides of one project folder are. Its name is the one on the server."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    # Files that are not the same yet, for example because somebody is just writing them.
    different: int = 0
    # What isn't synced, each with the reason. Most of it stays on the server.
    refused: dict[str, str] = {}
    # All of this for a person.
    text: str


class Report(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # What you should know, such as a file that changed on both sides.
    news: list[str]
    folders: list[Result]


def sync_now(
    files: ConfigFiles, project: str, tell: Callable[[str], None]
) -> list[Result]:
    return _ask("once", files, project, tell)


def compare_now(files: ConfigFiles, project: str) -> list[Result]:
    """Only look, and change nothing."""
    return _ask("compare", files, project, lambda _news: None)


def background(files: ConfigFiles, project: str) -> State:
    """How the program is that syncs this project in the background."""
    words = ("files", "background", str(files.server_path), project)
    return mac_program.ask(mac_program.Answer[State], *words)


def start_background(files: ConfigFiles, project: str) -> None:
    """With the newest code. An older one ends."""
    mac_program.do("files", "start", str(files.server_path), project)


def stop_background(files: ConfigFiles, project: str) -> None:
    """There may be none."""
    mac_program.do("files", "stop", str(files.server_path), project)


def start_over(files: ConfigFiles, project: str) -> None:
    """Before the server gets an older disk. Stop the background program first."""
    mac_program.do("files", "start-over", str(files.server_path), project)


def allow_full_keys(files: ConfigFiles, project: str, source: Source) -> None:
    """After you saw which keys are sent, and said yes."""
    words = (str(files.server_path), project, folder_name(source))
    mac_program.do("files", "allow-full-keys", *words)


def _ask(
    command: str, files: ConfigFiles, project: str, tell: Callable[[str], None]
) -> list[Result]:
    words = ("files", command, "-json", str(files.server_path), project)
    done = mac_program.run(*words)
    if not done.stdout:
        mac_program.check(done)
    report = parse(Report, done.stdout)
    for news in report.news:
        tell(news)
    # Other folders may have worked, so their news come first.
    mac_program.check(done)
    return report.folders
