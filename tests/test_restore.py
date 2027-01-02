"""Offline tests of ./sleipnr restore: what happens in which order, and what stops it."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import DEV1, FakeDisks, FakeScreen
from lib import common, servers
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.disk_copies import DiskCopyError
from lib.server_config import Source
from steps import cloud
from steps import restore as restore_step
from steps.context import Context
from steps.restore import restore

APP = Source(place="/app", private_files=[".env"])


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> FakeDisks:
    """The order of what is done includes the background program and the wait."""
    aws = FakeDisks(datetime(2026, 12, 31, tzinfo=UTC))
    aws.add("night-1", 1)
    aws.add("night-2", 2)

    def back(_server: object) -> None:
        aws.done.append("back")

    def stop(_files: ConfigFiles, project: str) -> None:
        aws.done.append(f"stop syncing {project}")

    monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0)
    monkeypatch.setattr(Context, "admin", lambda _self: aws)
    monkeypatch.setattr(cloud, "is_signed_in", lambda _aws: True)
    monkeypatch.setattr(servers, "wait_until_back", back)
    monkeypatch.setattr(restore_step, "stop_background", stop)
    return aws


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def context(tmp_path: Path, screen: FakeScreen) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1.model_copy(update={"sources": {"p1": [APP]}}))
    return Context(screen, files)


def test_the_disk_is_copied_and_the_sync_stopped_before_it_is_replaced(
    context: Context, screen: FakeScreen, aws: FakeDisks
) -> None:
    memory = context.files.shared_folder / "p1/app/last-sync.json"
    memory.parent.mkdir(parents=True)
    memory.write_text('{"folder_id": "1", "files": {".env": "2"}}')
    screen.answers = ["2", "dev1"]
    restore(context)
    assert aws.done == [
        "copy",
        "stop syncing p1",
        "start",
        "put back night-2",
        "back",
    ]
    assert '"files": {}' in memory.read_text()


def test_only_the_exact_name_starts_it(
    context: Context, screen: FakeScreen, aws: FakeDisks
) -> None:
    screen.answers = ["1", "yes"]
    with pytest.raises(InfraError, match="nothing was deleted or replaced"):
        restore(context)
    assert aws.done == []


def test_a_copy_that_is_not_finished_is_not_offered(
    context: Context, screen: FakeScreen, aws: FakeDisks
) -> None:
    aws.add("night-0", 0, "pending")
    screen.answers = ["1", "dev1"]
    restore(context)
    assert screen.options == [["1", "2"]]
    assert "put back night-1" in aws.done


def test_without_a_copy_nothing_happens(context: Context, aws: FakeDisks) -> None:
    aws.copies.clear()
    with pytest.raises(DiskCopyError, match="no copy of dev1's disk yet"):
        restore(context)
    assert aws.done == []
