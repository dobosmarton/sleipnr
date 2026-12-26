"""Offline tests of the function that runs in AWS Lambda, and of its template."""

import base64
import hashlib
import json
import sys
from dataclasses import dataclass, field
from types import ModuleType

import pytest
from fakes import INFRA

SECRET = "the-right-secret"


class FakeClientError(Exception):
    def __init__(self, code: str) -> None:
        self.response = {"Error": {"Code": code}}


@dataclass(slots=True)
class FakeEc2:
    before: str = "stopped"
    problem: str | None = None
    # How many tries fail before the server is really off.
    problem_lasts: int = 1000
    started: list[str] = field(default_factory=list)

    def client(self, _service: str) -> "FakeEc2":
        return self

    def start_instances(self, InstanceIds: list[str]) -> dict[str, object]:  # noqa: N803
        if self.problem and self.problem_lasts:
            self.problem_lasts -= 1
            raise FakeClientError(self.problem)
        self.started += InstanceIds
        return {"StartingInstances": [{"PreviousState": {"Name": self.before}}]}


@pytest.fixture
def ec2(monkeypatch: pytest.MonkeyPatch) -> FakeEc2:
    """AWS Lambda has these modules. Here they are replaced before the import."""
    ec2 = FakeEc2()
    boto3, botocore = ModuleType("boto3"), ModuleType("botocore")
    exceptions = ModuleType("botocore.exceptions")
    vars(boto3)["client"] = ec2.client
    vars(exceptions)["ClientError"] = FakeClientError
    modules = {
        "boto3": boto3,
        "botocore": botocore,
        "botocore.exceptions": exceptions,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "wake_function", raising=False)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setenv("SERVER_NAME", "dev1")
    monkeypatch.setenv("INSTANCE_ID", "i-1")
    monkeypatch.setenv("SECRET_HASH", hashlib.sha256(SECRET.encode()).hexdigest())
    return ec2


def call(event: dict[str, object]) -> tuple[object, str]:
    from wake_function import handler

    answer = handler(event, None)
    return answer["statusCode"], str(answer["body"])


def test_the_secret_starts_the_one_server(ec2: FakeEc2) -> None:
    status, text = call({"body": json.dumps({"secret": SECRET})})
    assert (status, ec2.started) == (200, ["i-1"])
    assert "waking up" in text


def test_an_encoded_body_works_too(ec2: FakeEc2) -> None:
    body = base64.b64encode(json.dumps({"secret": SECRET}).encode()).decode()
    assert call({"body": body, "isBase64Encoded": True})[0] == 200
    assert ec2.started


@pytest.mark.parametrize(
    "event",
    [
        {},
        {"body": ""},
        {"body": "not json"},
        {"body": "[]"},
        {"body": '"text"'},
        {"body": '{"secret": null}'},
        {"body": '{"secret": 1}'},
        {"body": '{"secret": ""}'},
        {"body": '{"secret": "wrong"}'},
        {"body": "%%%", "isBase64Encoded": True},
        {"rawQueryString": f"secret={SECRET}"},
    ],
    ids=str,
)
def test_everything_else_is_refused(ec2: FakeEc2, event: dict[str, object]) -> None:
    assert call(event) == (403, "Refused.")
    assert ec2.started == []


def test_the_hash_is_not_the_secret(ec2: FakeEc2) -> None:
    body = json.dumps({"secret": hashlib.sha256(SECRET.encode()).hexdigest()})
    assert call({"body": body})[0] == 403
    assert ec2.started == []


@pytest.mark.parametrize(
    ("code", "status", "text"),
    [
        ("IncorrectInstanceState", 502, "IncorrectInstanceState"),
        ("InsufficientInstanceCapacity", 502, "InsufficientInstanceCapacity"),
    ],
)
def test_a_failed_start_is_explained(
    ec2: FakeEc2, code: str, status: int, text: str
) -> None:
    ec2.problem = code
    answered, explanation = call({"body": json.dumps({"secret": SECRET})})
    assert answered == status
    assert text in explanation


def test_a_server_that_is_just_going_to_sleep_is_started_afterwards(
    ec2: FakeEc2,
) -> None:
    ec2.problem, ec2.problem_lasts = "IncorrectInstanceState", 6
    assert call({"body": json.dumps({"secret": SECRET})})[0] == 200
    assert ec2.started == ["i-1"]


def test_an_awake_server_is_left_alone(ec2: FakeEc2) -> None:
    ec2.before = "running"
    assert "already awake" in call({"body": json.dumps({"secret": SECRET})})[1]


@pytest.mark.parametrize(
    ("sent", "logged"),
    [
        ({"from": "iPhone"}, "iPhone called. dev1 was stopped."),
        ({"from": "Mac"}, "Mac called. dev1 was stopped."),
        ({}, "Something called. dev1 was stopped."),
        ({"from": "a\nfake line"}, "Something called. dev1 was stopped."),
        ({"from": ["iPhone"]}, "Something called. dev1 was stopped."),
    ],
    ids=str,
)
def test_the_log_says_who_called(
    ec2: FakeEc2,
    capsys: pytest.CaptureFixture[str],
    sent: dict[str, object],
    logged: str,
) -> None:
    assert ec2.started == []
    call({"body": json.dumps({"secret": SECRET, **sent})})
    assert capsys.readouterr().out == f"{logged}\n"


def test_the_function_fits_into_a_parameter() -> None:
    assert len((INFRA / "aws/wake_function.py").read_bytes()) <= 4096


def test_it_may_start_one_server_and_nothing_else() -> None:
    text = (INFRA / "aws/wake.yaml").read_text()
    actions = [line.strip() for line in text.splitlines() if "ec2:" in line]
    assert actions == [
        "Action: ec2:StartInstances",
        'Resource: !Sub "arn:${AWS::Partition}:ec2:${AWS::Region}:${AWS::AccountId}'
        ':instance/${InstanceId}"',
    ]
