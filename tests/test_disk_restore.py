"""Offline tests of putting a copy of the disk back. No real AWS is asked."""

from datetime import UTC, datetime

import pytest
from fakes import DEV1, FakeDisks
from lib import common, disk_copies
from lib.disk_restore import DiskRestoreError, put_back


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> FakeDisks:
    monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0)
    aws = FakeDisks(datetime(2026, 12, 31, tzinfo=UTC))
    aws.add("night-1", 1)
    return aws


def test_the_server_runs_before_its_disk_is_replaced(aws: FakeDisks) -> None:
    (copy,) = disk_copies.copies_of(aws, DEV1)
    put_back(aws, DEV1, copy)
    assert aws.done == ["start", "put back night-1"]


@pytest.mark.parametrize("state", ["failing", "failed", "failed-detached"])
def test_a_failure_is_an_error(aws: FakeDisks, state: str) -> None:
    aws.replacement_ends = state
    (copy,) = disk_copies.copies_of(aws, DEV1)
    with pytest.raises(DiskRestoreError, match=state):
        put_back(aws, DEV1, copy)
