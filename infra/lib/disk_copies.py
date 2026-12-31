"""The copies of one server's disk in AWS, and the schedule that makes one every night.

AWS calls a copy a snapshot. It holds everything on the server, also its keys, so nothing
here reads one.
"""

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from functools import partial
from typing import Final

from pydantic import BaseModel, Field

from lib.aws import RunAws, Template, existing_stack
from lib.common import InfraError, parse, wait_for
from lib.server_config import Server

KEEP: Final = 7
# One day more than AWS keeps them, because it doesn't make them at the same minute.
OVERDUE_AFTER: Final = timedelta(days=KEEP + 1)
LATE_AFTER: Final = timedelta(days=2)
GB: Final = 1024**3
# AWS puts this on the copies that a schedule makes.
MARK_OF_A_SCHEDULE: Final = "aws:dlm:lifecycle-policy-id"
COPYING_MINUTES: Final = 60


class DiskCopyError(InfraError):
    pass


class Tag(BaseModel):
    key: str = Field(alias="Key")


class DiskCopy(BaseModel):
    id: str = Field(alias="SnapshotId")
    made: datetime = Field(alias="StartTime")
    state: str = Field(alias="State")
    # Of the used space, as if it were the only copy. A later one takes up less.
    size: int = Field(alias="FullSnapshotSizeInBytes", default=0)
    tags: list[Tag] = Field(alias="Tags", default=[])

    @property
    def is_complete(self) -> bool:
        return self.state == "completed"

    @property
    def is_from_the_schedule(self) -> bool:
        return any(tag.key == MARK_OF_A_SCHEDULE for tag in self.tags)

    def __str__(self) -> str:
        note = "" if self.is_from_the_schedule else ", from just before a restore"
        return f"{moment(self.made)}, {self.size / GB:.0f} GB{note}"


class DiskCopies(BaseModel):
    copies: list[DiskCopy] = Field(alias="Snapshots")


class Schedule(BaseModel):
    state: str = Field(alias="State")
    message: str = Field(alias="StatusMessage", default="")
    since: datetime = Field(alias="DateCreated")


class FoundSchedule(BaseModel):
    schedule: Schedule = Field(alias="Policy")


def moment(when: datetime) -> str:
    """In the time of this Mac."""
    return f"{when.astimezone():%A %d %B, %H:%M}"


# --- The schedule ---


def stack_name(server: Server) -> str:
    return f"copies-{server.name}"


def template(server: Server) -> Template:
    return Template(
        stack=stack_name(server),
        file="disk_copies.yaml",
        values={"Name": server.name, "Keep": str(KEEP)},
        server=server.name,
        makes_roles=True,
    )


def read_schedule(aws: RunAws, server: Server) -> Schedule:
    schedule = existing_stack(aws, stack_name(server)).output("ScheduleId")
    asked = aws(["dlm", "get-lifecycle-policy", "--policy-id", schedule])
    return parse(FoundSchedule, asked).schedule


def describe(schedule: Schedule, copies: Sequence[DiskCopy], now: datetime) -> str:
    """An error if AWS has stopped making them, or never began."""
    if schedule.state != "ENABLED":
        reason = schedule.message or schedule.state
        raise DiskCopyError(f"AWS doesn't copy the disk any more: {reason}")
    complete = [copy for copy in copies if copy.is_complete]
    last = max((copy.made for copy in complete), default=None)
    if now - (last or schedule.since) > LATE_AFTER:
        found = f"The last one is from {moment(last)}." if last else "There is none."
        raise DiskCopyError(
            f"AWS should copy the disk every night, but didn't. {found}"
        )
    if last is None:
        return "AWS makes the first copy of the disk tonight"
    return f"{len(complete)} of the disk, the last one from {moment(last)}"


# --- The copies ---


def copies_with_its_name(aws: RunAws, server: Server) -> list[DiskCopy]:
    """Also those of an earlier server that had the same name."""
    return _find(aws, {"sleipnr": server.name})


def copies_of(aws: RunAws, server: Server) -> list[DiskCopy]:
    return _find(aws, _tags(aws, server))


def _tags(aws: RunAws, server: Server) -> dict[str, str]:
    """The same ones as in disk_copies.yaml."""
    instance = existing_stack(aws, server.stack).output("InstanceId")
    return {"Name": server.name, "sleipnr": server.name, "instance-id": instance}


def _find(aws: RunAws, tags: dict[str, str]) -> list[DiskCopy]:
    """The newest first, and only of your own account: anyone can share one with you."""
    filters = [{"Name": f"tag:{key}", "Values": [tag]} for key, tag in tags.items()]
    asked = ["ec2", "describe-snapshots", "--owner-ids", "self"]
    found = aws([*asked, "--filters", json.dumps(filters)])
    copies = parse(DiskCopies, found).copies
    return sorted(copies, key=lambda copy: copy.made, reverse=True)


def overdue(copies: Sequence[DiskCopy], now: datetime) -> list[DiskCopy]:
    """What AWS doesn't delete itself: copies from before a restore, and of an old disk.

    The newest ones stay, however old they are. They could be the only ones.
    """
    newest_first = sorted(copies, key=lambda copy: copy.made, reverse=True)
    return [copy for copy in newest_first[KEEP:] if now - copy.made > OVERDUE_AFTER]


def make_copy(aws: RunAws, server: Server) -> DiskCopy:
    """Of the disk as it is now. The schedule doesn't know it, so overdue() finds it."""
    started = _start_copy(aws, _tags(aws, server))
    is_finished = partial(_finished, aws, started.id)
    return wait_for("AWS to copy the disk as it is now", is_finished, COPYING_MINUTES)


def _start_copy(aws: RunAws, tags: dict[str, str]) -> DiskCopy:
    rows = [{"Key": key, "Value": value} for key, value in tags.items()]
    marked = json.dumps([{"ResourceType": "snapshot", "Tags": rows}])
    source = f"InstanceId={tags['instance-id']}"
    asked = ["ec2", "create-snapshots", "--instance-specification", source]
    (copy,) = parse(DiskCopies, aws([*asked, "--tag-specifications", marked])).copies
    return copy


def _finished(aws: RunAws, copy_id: str) -> DiskCopy | None:
    asked = ["ec2", "describe-snapshots", "--snapshot-ids", copy_id]
    (copy,) = parse(DiskCopies, aws(asked)).copies
    if copy.state == "error":
        raise DiskCopyError("AWS could not copy the disk. Nothing was changed.")
    return copy if copy.is_complete else None


def delete_copies(aws: RunAws, copies: Sequence[DiskCopy]) -> None:
    for copy in copies:
        aws(["ec2", "delete-snapshot", "--snapshot-id", copy.id])
