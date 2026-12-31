"""Talking to AWS: the aws command, and CloudFormation stacks made from a template."""

import json
import os
import re
import subprocess
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, Field

from lib.common import FOR_AWS, InfraError, parse, wait_for
from lib.progress import working

NO_CHANGES: Final = re.compile(r"didn't contain changes|No updates are to be performed")
# All that the aws command says when AWS began to work on a stack and then failed.
NO_REASON: Final = re.compile(r"Waiter \w+ failed|Failed to create/update the stack")
# A stack that could not be created. AWS has already deleted what was in it.
NEVER_CREATED: Final = "ROLLBACK_COMPLETE"
# The reason in the first event of each try to change a stack.
START_OF_A_TRY: Final = "User Initiated"
ACCOUNT_NUMBER: Final = re.compile(r"(?<!\d)\d{12}(?!\d)")


class AwsError(InfraError):
    pass


type RunAws = Callable[[Sequence[str]], str]


@dataclass(frozen=True, slots=True)
class Aws:
    """The aws command, signed in with one server's profile."""

    profile: str
    region: str

    def __call__(self, arguments: Sequence[str]) -> str:
        where = ("--profile", self.profile, "--region", self.region, "--output", "json")
        done = subprocess.run(
            ["aws", *arguments, *where],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "AWS_PAGER": ""},
        )
        if done.returncode:
            raise AwsError(ACCOUNT_NUMBER.sub("<account>", done.stderr.strip()))
        return done.stdout


class Identity(BaseModel):
    account: str = Field(alias="Account")


class Output(BaseModel):
    key: str = Field(alias="OutputKey")
    value: str = Field(alias="OutputValue")


class Parameter(BaseModel):
    key: str = Field(alias="ParameterKey")
    value: str = Field(alias="ParameterValue")


class Stack(BaseModel):
    status: str = Field(alias="StackStatus")
    parameters: list[Parameter] = Field(alias="Parameters", default=[])
    outputs: list[Output] = Field(alias="Outputs", default=[])

    def output(self, key: str) -> str:
        for output in self.outputs:
            if output.key == key:
                return output.value
        raise AwsError(f"The stack has no output named {key}.")


class Stacks(BaseModel):
    stacks: list[Stack] = Field(alias="Stacks")


class StackEvent(BaseModel):
    status: str = Field(alias="ResourceStatus")
    reason: str | None = Field(alias="ResourceStatusReason", default=None)


class StackEvents(BaseModel):
    newest_first: list[StackEvent] = Field(alias="StackEvents")


class DeployedTemplate(BaseModel):
    text: str = Field(alias="TemplateBody")


class ResourceChange(BaseModel):
    action: str = Field(alias="Action")
    name: str = Field(alias="LogicalResourceId")
    kind: str = Field(alias="ResourceType")
    replacement: str | None = Field(alias="Replacement", default=None)

    def __str__(self) -> str:
        warning = {
            "True": "  REPLACES IT: its data is lost",
            "Conditional": "  may replace it: check before you apply",
        }
        note = warning.get(self.replacement or "", "")
        return f"{self.action:8}{self.name} ({self.kind}){note}"


class Change(BaseModel):
    resource: ResourceChange = Field(alias="ResourceChange")


class Draft(BaseModel):
    """What AWS calls a change set."""

    status: str = Field(alias="Status")
    reason: str | None = Field(alias="StatusReason", default=None)
    changes: list[Change] = Field(alias="Changes", default=[])


@dataclass(frozen=True, slots=True)
class Template:
    """A stack as the code wants it."""

    stack: str
    file: str
    values: Mapping[str, str]
    server: str
    # The role CloudFormation works with. Without one it uses your own sign-in.
    role: str | None = None
    makes_roles: bool = False

    @property
    def role_option(self) -> list[str]:
        return ["--role-arn", self.role] if self.role else []

    @property
    def options(self) -> list[str]:
        allowed = ("--capabilities", "CAPABILITY_NAMED_IAM") if self.makes_roles else ()
        return [*self.role_option, *allowed]


def role_arn(aws: RunAws, name: str) -> str:
    identity = parse(Identity, aws(["sts", "get-caller-identity"]))
    return f"arn:aws:iam::{identity.account}:role/{name}"


def find_stack(aws: RunAws, name: str) -> Stack | None:
    try:
        text = aws(["cloudformation", "describe-stacks", "--stack-name", name])
    except AwsError as error:
        if "does not exist" in str(error):
            return None
        raise
    stack = parse(Stacks, text).stacks[0]
    # An interrupted plan leaves a stack behind that holds nothing but a draft.
    return None if stack.status == "REVIEW_IN_PROGRESS" else stack


def has_stack(aws: RunAws, name: str) -> bool:
    return find_stack(aws, name) is not None


def existing_stack(aws: RunAws, name: str) -> Stack:
    stack = find_stack(aws, name)
    if stack is None:
        raise AwsError(f"AWS has no stack called {name} yet. Run server.py apply.")
    return stack


def matches_code(aws: RunAws, template: Template) -> bool:
    """Compare what AWS has with the code. Unlike a plan, this makes no draft."""
    stack = find_stack(aws, template.stack)
    if stack is None or not stack.status.endswith("_COMPLETE"):
        return False
    named = ("--stack-name", template.stack)
    deployed = parse(DeployedTemplate, aws(["cloudformation", "get-template", *named]))
    # AWS drops the line break at the end of a value, such as the code of a function.
    values = {parameter.key: parameter.value.strip() for parameter in stack.parameters}
    wanted_values = {key: value.strip() for key, value in template.values.items()}
    wanted = (FOR_AWS / template.file).read_text()
    # AWS also lists what has a default in the template. The text comparison covers that.
    has_values = wanted_values.items() <= values.items()
    return deployed.text.strip() == wanted.strip() and has_values


def create_draft(aws: RunAws, template: Template, kind: str, draft: str) -> None:
    values = [
        {"ParameterKey": key, "ParameterValue": value}
        for key, value in template.values.items()
    ]
    aws(
        [
            *("cloudformation", "create-change-set", "--stack-name", template.stack),
            *("--change-set-name", draft, "--change-set-type", kind),
            *("--template-body", f"file://{FOR_AWS / template.file}"),
            *template.options,
            *("--tags", f"Key=sleipnr,Value={template.server}"),
            *("--parameters", json.dumps(values)),
        ]
    )


def read_draft(aws: RunAws, named: Sequence[str]) -> Draft | None:
    """None while AWS is still working on it."""
    draft = parse(Draft, aws(["cloudformation", "describe-change-set", *named]))
    return draft if draft.status in ("CREATE_COMPLETE", "FAILED") else None


def plan_template(aws: RunAws, template: Template) -> list[ResourceChange]:
    """Let AWS work out the changes in a draft, and delete that draft again."""
    is_new = not has_stack(aws, template.stack)
    stack = ("--stack-name", template.stack)
    name = f"sleipnr-plan-{time.time_ns()}"
    named = (*stack, "--change-set-name", name)
    create_draft(aws, template, "CREATE" if is_new else "UPDATE", name)
    try:
        draft = wait_for("AWS to compare", lambda: read_draft(aws, named))
    finally:
        aws(["cloudformation", "delete-change-set", *named])
        if is_new:
            # The draft made an empty stack, which would be in the way later.
            aws(["cloudformation", "delete-stack", *stack, *template.role_option])
    if draft.status == "FAILED" and not NO_CHANGES.search(draft.reason or ""):
        raise AwsError(f"AWS could not plan the change: {draft.reason}")
    return [change.resource for change in draft.changes]


def describe(changes: Sequence[ResourceChange]) -> str:
    return "\n".join(map(str, changes)) or "AWS already matches the code."


def why_it_failed(aws: RunAws, name: str) -> str:
    """The reasons of the last try, each of them once."""
    named = ("--stack-name", name)
    events = aws(["cloudformation", "describe-stack-events", *named])
    reasons: dict[str, None] = {}
    for event in parse(StackEvents, events).newest_first:
        if event.reason == START_OF_A_TRY:
            break
        if event.status.endswith("_FAILED") and event.reason:
            reasons[event.reason] = None
    return "\n".join(reasons)


@contextmanager
def with_reasons(aws: RunAws, name: str) -> Generator[None]:
    try:
        yield
    except AwsError as error:
        if not NO_REASON.search(str(error)):
            raise
        raise AwsError(f"{name}: {why_it_failed(aws, name) or error}") from error


def deploy_template(aws: RunAws, template: Template) -> None:
    """Create the stack, or update it if something changed."""
    stack = find_stack(aws, template.stack)
    if stack and stack.status == NEVER_CREATED:
        delete_stack(aws, template.stack, template.role)
    elif stack and not plan_template(aws, template):
        return
    values = [f"{key}={value}" for key, value in template.values.items()]
    overrides = ("--parameter-overrides", *values) if values else ()
    deploy = [
        *("cloudformation", "deploy", "--stack-name", template.stack),
        *("--template-file", str(FOR_AWS / template.file)),
        *template.options,
        *("--tags", f"sleipnr={template.server}"),
        *overrides,
    ]
    setting_up = working(f"AWS is setting up {template.stack}")
    with with_reasons(aws, template.stack), setting_up:
        aws(deploy)


def delete_stack(aws: RunAws, name: str, role: str | None = None) -> None:
    named = ("--stack-name", name)
    as_role = ("--role-arn", role) if role else ()
    with with_reasons(aws, name), working(f"AWS is deleting {name}"):
        aws(["cloudformation", "delete-stack", *named, *as_role])
        aws(["cloudformation", "wait", "stack-delete-complete", *named])
