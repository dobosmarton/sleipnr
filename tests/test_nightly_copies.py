"""Offline tests of the step for nightly copies: it asks once, and keeps to the answer."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import DEV1, FakeDisks, FakeScreen
from lib.config_files import ConfigFiles
from lib.disk_copies import KEEP
from lib.screen import StoppedError
from lib.step import NotYetError
from steps import nightly_copies
from steps.context import Context
from steps.nightly_copies import check_copies, set_up_copies


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> FakeDisks:
    aws = FakeDisks(datetime.now(UTC), stacks={"sleipnr-dev1"}, schedule_days=0)
    monkeypatch.setattr(Context, "admin", lambda _self: aws)
    monkeypatch.setattr(
        nightly_copies, "describe_copy_price", lambda *_all: "It costs $0.95."
    )
    return aws


@pytest.fixture
def context(tmp_path: Path, screen: FakeScreen) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    return Context(screen, files)


def answered(context: Context, wanted: bool) -> None:
    changed = context.server().model_copy(update={"nightly_copies": wanted})
    context.files.save_server(changed)


def test_a_yes_makes_the_schedule_and_is_remembered(
    context: Context, screen: FakeScreen, aws: FakeDisks
) -> None:
    with pytest.raises(NotYetError, match="Not asked yet"):
        check_copies(context)
    set_up_copies(context)
    assert "It costs $0.95." in screen.shown[0]
    assert context.server().nightly_copies is True
    assert "tonight" in check_copies(context)
    set_up_copies(context)
    assert len(screen.questions) == 1
    assert aws.done == ["deploy copies-dev1"]


def test_a_no_costs_nothing_and_is_not_asked_again(
    context: Context, screen: FakeScreen, aws: FakeDisks
) -> None:
    screen.says_yes = False
    set_up_copies(context)
    assert check_copies(context) == "none, as you chose"
    assert aws.done == []


def test_copies_that_aws_leaves_behind_are_deleted(
    context: Context, aws: FakeDisks
) -> None:
    aws.stacks.add("copies-dev1")
    answered(context, True)
    for days in range(KEEP):
        aws.add(f"night-{days}", days + 0.5)
    aws.add("by-hand", 9)
    with pytest.raises(NotYetError, match="more than 7 days ago"):
        check_copies(context)
    set_up_copies(context)
    assert aws.done == ["delete by-hand"]
    assert "7 of the disk" in check_copies(context)


@pytest.fixture
def to_be_stopped(context: Context, aws: FakeDisks) -> FakeDisks:
    """There is a schedule and one copy, and you no longer want them."""
    aws.stacks.add("copies-dev1")
    aws.add("night-1", 1)
    aws.add("night-of-another-client", 1, sleipnr="dev2")
    answered(context, False)
    return aws


def test_stopping_deletes_the_schedule_and_its_copies(
    context: Context, screen: FakeScreen, to_be_stopped: FakeDisks
) -> None:
    with pytest.raises(NotYetError, match="still copies"):
        check_copies(context)
    set_up_copies(context)
    question = "Stop the nightly copies, and delete the 1 that are there?"
    assert screen.questions == [question]
    assert to_be_stopped.done == ["delete copies-dev1", "delete night-1"]
    assert check_copies(context) == "none, as you chose"


def test_without_a_yes_nothing_is_stopped(
    context: Context, screen: FakeScreen, to_be_stopped: FakeDisks
) -> None:
    screen.says_yes = False
    with pytest.raises(StoppedError):
        set_up_copies(context)
    assert to_be_stopped.done == []


def test_copies_that_a_stopped_run_left_behind_are_noticed(
    context: Context, aws: FakeDisks
) -> None:
    """The schedule is gone already, but AWS still charges for the copies."""
    answered(context, False)
    aws.add("night-1", 1)
    with pytest.raises(NotYetError, match="still copies, and AWS charges"):
        check_copies(context)
    set_up_copies(context)
    assert aws.copies == {}
    assert check_copies(context) == "none, as you chose"
