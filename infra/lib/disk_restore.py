"""Putting a copy of its disk back into a server, which keeps its name and addresses."""

from functools import partial
from typing import Final

from pydantic import BaseModel, Field

from lib.aws import RunAws, existing_stack
from lib.common import InfraError, parse, wait_until
from lib.disk_copies import DiskCopy
from lib.server_config import Server

FAILED: Final = ("failing", "failed", "failing-detached", "failed-detached")
REPLACING_MINUTES: Final = 30


class DiskRestoreError(InfraError):
    pass


class Replacement(BaseModel):
    id: str = Field(alias="ReplaceRootVolumeTaskId")
    state: str = Field(alias="TaskState")


class StartedReplacement(BaseModel):
    replacement: Replacement = Field(alias="ReplaceRootVolumeTask")


class Replacements(BaseModel):
    replacements: list[Replacement] = Field(alias="ReplaceRootVolumeTasks")


def put_back(aws: RunAws, server: Server, copy: DiskCopy) -> None:
    """Delete the disk it has now, and start it again with this one."""
    instance = existing_stack(aws, server.stack).output("InstanceId")
    _let_it_run(aws, instance)
    task = _start_replacing(aws, instance, copy)
    is_done = partial(_is_done, aws, task)
    wait_until("AWS to put the copy back", is_done, REPLACING_MINUTES)


def _let_it_run(aws: RunAws, instance: str) -> None:
    """AWS can only replace the disk of a server that runs, even if it doesn't work."""
    aws(["ec2", "start-instances", "--instance-ids", instance])
    aws(["ec2", "wait", "instance-running", "--instance-ids", instance])


def _start_replacing(aws: RunAws, instance: str, copy: DiskCopy) -> str:
    command = ("ec2", "create-replace-root-volume-task", "--instance-id", instance)
    asked = aws([*command, "--snapshot-id", copy.id, "--delete-replaced-root-volume"])
    return parse(StartedReplacement, asked).replacement.id


def _is_done(aws: RunAws, task: str) -> bool:
    named = ("--replace-root-volume-task-ids", task)
    asked = aws(["ec2", "describe-replace-root-volume-tasks", *named])
    (found,) = parse(Replacements, asked).replacements
    if found.state in FAILED:
        raise DiskRestoreError(f"AWS could not put the copy back: {found.state}.")
    return found.state == "succeeded"
