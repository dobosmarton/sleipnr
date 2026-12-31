"""Offline tests of the copies of a server's disk. No real AWS is asked."""

from datetime import UTC, datetime, timedelta

import pytest
from fakes import DEV1, INFRA, FakeDisks
from lib import common, disk_copies
from lib.disk_copies import KEEP, DiskCopyError

NOW = datetime(2026, 12, 31, 12, tzinfo=UTC)
TEMPLATE = (INFRA / "aws/disk_copies.yaml").read_text()


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> FakeDisks:
    monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0)
    return FakeDisks(NOW)


def described(aws: FakeDisks) -> str:
    schedule = disk_copies.read_schedule(aws, DEV1)
    return disk_copies.describe(schedule, disk_copies.copies_of(aws, DEV1), NOW)


class TestTheSchedule:
    def test_code_and_template_use_the_same_tags(self) -> None:
        assert "Key: sleipnr, Value: !Ref Name" in TEMPLATE
        assert "Key: instance-id, Value: $(instance-id)" in TEMPLATE

    def test_nobody_may_read_or_share_a_copy(self) -> None:
        access = (INFRA / "aws/access.yaml").read_text()
        for right in (
            "ebs:",
            "ModifySnapshotAttribute",
            "CopySnapshot",
            "CreateVolume",
        ):
            assert right not in TEMPLATE + access

    def test_the_last_copy_is_named(self, aws: FakeDisks) -> None:
        aws.add("night-1", 1.4)
        aws.add("night-2", 0.4)
        last = disk_copies.moment(NOW - timedelta(days=0.4))
        assert described(aws) == f"2 of the disk, the last one from {last}"

    def test_a_new_schedule_has_time_for_its_first_copy(self, aws: FakeDisks) -> None:
        aws.schedule_days = 1.5
        assert "first copy of the disk tonight" in described(aws)

    def test_a_night_without_a_copy_is_noticed(self, aws: FakeDisks) -> None:
        aws.add("night-1", 2.1)
        with pytest.raises(DiskCopyError, match="The last one is from"):
            described(aws)

    @pytest.mark.parametrize("state", ["pending", "error"])
    def test_a_copy_that_is_not_finished_does_not_count(
        self, aws: FakeDisks, state: str
    ) -> None:
        aws.add("night-1", 2.1)
        aws.add("night-2", 0.5, state)
        with pytest.raises(DiskCopyError, match="The last one is from"):
            described(aws)

    def test_a_schedule_that_never_worked_is_noticed(self, aws: FakeDisks) -> None:
        with pytest.raises(DiskCopyError, match="There is none"):
            described(aws)

    def test_a_schedule_that_stopped_says_why(self, aws: FakeDisks) -> None:
        aws.add("night-1", 0.1)
        aws.schedule = {"State": "ERROR", "StatusMessage": "The role is gone"}
        with pytest.raises(DiskCopyError, match="any more: The role is gone"):
            described(aws)


class TestTheCopies:
    def test_only_those_of_this_server_can_be_put_back(self, aws: FakeDisks) -> None:
        aws.add("night-1", 1)
        aws.add("night-of-an-earlier-server", 20, instance_id="i-0")
        aws.add("night-of-another-client", 1, sleipnr="dev2")
        assert [copy.id for copy in disk_copies.copies_of(aws, DEV1)] == ["night-1"]
        with_its_name = disk_copies.copies_with_its_name(aws, DEV1)
        assert [copy.id for copy in with_its_name] == [
            "night-1",
            "night-of-an-earlier-server",
        ]

    def test_the_newest_comes_first(self, aws: FakeDisks) -> None:
        for days in (3, 1, 2):
            aws.add(f"night-{days}", days)
        found = [copy.id for copy in disk_copies.copies_of(aws, DEV1)]
        assert found == ["night-1", "night-2", "night-3"]

    def test_one_from_before_a_restore_says_so(self, aws: FakeDisks) -> None:
        aws.add("night-1", 1)
        aws.add("by-hand", 2)
        nightly, by_hand = map(str, disk_copies.copies_of(aws, DEV1))
        assert nightly.endswith("12 GB")
        assert by_hand.endswith("12 GB, from just before a restore")

    def test_what_aws_does_not_delete_itself_is_overdue(self, aws: FakeDisks) -> None:
        for days in range(KEEP):
            aws.add(f"night-{days}", days + 0.5)
        aws.add("by-hand", 7.9)
        assert disk_copies.overdue(disk_copies.copies_of(aws, DEV1), NOW) == []
        aws.add("by-hand", 8.1)
        (old,) = disk_copies.overdue(disk_copies.copies_of(aws, DEV1), NOW)
        assert old.id == "by-hand"

    def test_the_only_copies_are_never_overdue(self, aws: FakeDisks) -> None:
        for days in range(KEEP):
            aws.add(f"night-{days}", days + 100)
        assert disk_copies.overdue(disk_copies.copies_of(aws, DEV1), NOW) == []

    def test_one_made_now_can_be_found_like_the_others(self, aws: FakeDisks) -> None:
        made = disk_copies.make_copy(aws, DEV1)
        assert disk_copies.copies_of(aws, DEV1) == [made]

    def test_one_that_fails_stops_everything(self, aws: FakeDisks) -> None:
        aws.new_copy = "error"
        with pytest.raises(DiskCopyError, match="Nothing was changed"):
            disk_copies.make_copy(aws, DEV1)
