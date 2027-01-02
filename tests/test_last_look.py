"""Offline tests of looking for what exists only on a server, before it is deleted."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen
from lib import servers
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.devices import DeviceError
from lib.file_sync import Result
from lib.server_config import Source
from steps import last_look
from steps.context import AsleepError, Context
from steps.last_look import take_a_last_look

SHARING = {"p1": [Source(place="/app", private_files=[".env"])]}

type SyncEndsWith = Callable[[Result], None]


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def context(tmp_path: Path, screen: FakeScreen) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1.model_copy(update={"sources": SHARING}))
    return Context(screen, files)


@pytest.fixture(autouse=True)
def all_is_saved(monkeypatch: pytest.MonkeyPatch) -> SyncEndsWith:
    """The server is awake. Returns how to let the sync end in another way."""

    def ends_with(result: Result) -> None:
        monkeypatch.setattr(last_look, "sync_now", lambda *_all: [result])

    monkeypatch.setattr(Context, "require_awake", lambda _self: None)
    monkeypatch.setattr(last_look, "find_unsaved_work", lambda *_all: [])
    ends_with(Result(name="app", text="1 files are the same on both sides"))
    return ends_with


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The server sleeps, and stays offline. Says whether AWS was asked to start it."""

    def asleep(_self: Context) -> None:
        raise AsleepError("dev1 is asleep.")

    started: list[object] = []
    monkeypatch.setattr(Context, "require_awake", asleep)
    monkeypatch.setattr(Context, "aws", lambda _self: "aws")
    monkeypatch.setattr(servers, "start", lambda aws, _server: started.append(aws))
    return started


def test_nothing_unsaved_is_said_too(context: Context, screen: FakeScreen) -> None:
    take_a_last_look(context)
    assert screen.shown == [
        "done: Nothing in p1 exists only on dev1",
        "Files that Git ignores are not in this list, unless they are shared.",
        "done: The shared files of app are all here",
    ]


def test_unsaved_work_is_listed(
    context: Context, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = ["app: 2 changed files", "3 conversations with Claude"]
    monkeypatch.setattr(last_look, "find_unsaved_work", lambda *_all: found)
    take_a_last_look(context)
    assert screen.shown[0] == (
        "missing: Only on dev1, in p1:\n"
        "     app: 2 changed files\n"
        "     3 conversations with Claude"
    )


def test_not_being_able_to_look_never_reads_as_nothing(
    context: Context, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_all: object) -> list[str]:
        raise DeviceError("The connection broke.")

    monkeypatch.setattr(last_look, "find_unsaved_work", fail)
    take_a_last_look(context)
    assert screen.shown[0] == (
        "missing: p1 may have work that exists only there: The connection broke."
    )


@pytest.mark.parametrize("says_yes", [True, False])
def test_a_sleeping_server_starts_only_after_a_yes(
    context: Context, screen: FakeScreen, started: list[object], says_yes: bool
) -> None:
    screen.says_yes = says_yes
    take_a_last_look(context)
    assert "AWS charges for it" in screen.questions[0]
    assert started == (["aws"] if says_yes else [])
    assert "only there: dev1 is asleep." in screen.shown[0]
    assert "may be missing here: dev1 is asleep." in screen.shown[-1]


@pytest.mark.usefixtures("started")
def test_a_server_that_can_not_start_does_not_stop_the_removal(
    context: Context, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_all: object) -> None:
        raise InfraError("AWS refused.")

    monkeypatch.setattr(servers, "start", fail)
    take_a_last_look(context)
    assert screen.shown[0] == "missing: dev1 didn't start: AWS refused."


@pytest.mark.parametrize(
    "result",
    [
        Result(name="app", different=1, text="1 not yet"),
        Result(name="app", refused={"run.sh": "it is a program"}, text="run.sh"),
    ],
    ids=["different", "refused"],
)
def test_shared_files_that_did_not_arrive_are_named(
    context: Context, screen: FakeScreen, all_is_saved: SyncEndsWith, result: Result
) -> None:
    all_is_saved(result)
    take_a_last_look(context)
    assert screen.shown[-1] == (
        "missing: Not everything of app is here. What is only on the server will be "
        f"gone: {result.text}"
    )
