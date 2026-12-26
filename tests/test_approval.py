"""Offline tests of which device may join the tailnet. No test reaches Tailscale."""

import json
from dataclasses import dataclass, field

import pytest
from lib.approval import ApprovalError, Approver, Expected, newcomer
from lib.tailscale_api import ListedDevice, Request, Response, TailnetApi
from pydantic import SecretStr

SERVER = Expected("dev1", tags=("tag:server",))
PROJECT = Expected("dev1-p1", owner="you@example.com")


def listed(
    name: str,
    tags: list[str] | None = None,
    owner: str = "you@example.com",
    approved: bool = False,
    number: str = "new",
) -> ListedDevice:
    return ListedDevice(
        nodeId=number,
        name=f"{name}.example.ts.net",
        user=owner,
        authorized=approved,
        tags=tags or [],
    )


@pytest.mark.parametrize(
    ("device", "expected"),
    [
        (listed("dev1", ["tag:server"]), SERVER),
        (listed("dev1-p1"), PROJECT),
    ],
    ids=["server", "project"],
)
def test_the_expected_device_is_found(device: ListedDevice, expected: Expected) -> None:
    assert newcomer([device], frozenset(), expected) == device


@pytest.mark.parametrize(
    ("device", "expected"),
    [
        (listed("dev1"), SERVER),
        (listed("dev1", ["tag:server", "tag:other"]), SERVER),
        (listed("dev1-1", ["tag:server"]), SERVER),
        (listed("dev1-p1", ["tag:server"]), PROJECT),
        (listed("dev1-p1", owner="someone@example.com"), PROJECT),
        (listed("dev1-p2"), PROJECT),
    ],
    ids=[
        "server without a tag",
        "server with another tag",
        "server with another name",
        "project with a tag",
        "project of someone else",
        "another project",
    ],
)
def test_any_other_new_device_is_an_error(
    device: ListedDevice, expected: Expected
) -> None:
    with pytest.raises(ApprovalError, match="Nothing was approved"):
        newcomer([device], frozenset(), expected)


def test_the_right_device_is_not_approved_next_to_a_wrong_one() -> None:
    devices = [listed("dev1", ["tag:server"]), listed("stranger", number="other")]
    with pytest.raises(ApprovalError):
        newcomer(devices, frozenset(), SERVER)


def test_two_devices_with_the_right_name_are_an_error() -> None:
    twins = [listed("dev1", ["tag:server"], number=number) for number in ("a", "b")]
    with pytest.raises(ApprovalError, match="Two devices"):
        newcomer(twins, frozenset(), SERVER)


def test_a_device_from_before_is_ignored() -> None:
    old = listed("dev1", ["tag:server"], number="old")
    assert newcomer([old], frozenset({"old"}), SERVER) is None


@dataclass(slots=True)
class FakeTailnet:
    devices: list[ListedDevice]
    approved: list[str] = field(default_factory=list)

    def send(self, request: Request) -> Response:
        if request.method == "GET":
            rows = [
                device.model_dump(mode="json", by_alias=True) for device in self.devices
            ]
            return Response(200, json.dumps({"devices": rows}))
        assert request.body == '{"authorized": true}'
        self.approved.append(request.path)
        return Response(200, "")

    def api(self) -> TailnetApi:
        rights = frozenset({"devices:core"})
        return TailnetApi(self.send, SecretStr("test-token"), rights)


def test_only_a_device_that_came_after_the_start_is_approved() -> None:
    tailnet = FakeTailnet([listed("phone", number="old")])
    approver = Approver.before_sign_in(tailnet.api(), PROJECT)
    tailnet.devices.append(listed("dev1-p1"))
    approver.approve_newcomer()
    assert tailnet.approved == ["/api/v2/device/new/authorized"]


@pytest.mark.parametrize("yours", [True, False])
def test_an_earlier_sign_in_needs_your_yes(yours: bool) -> None:
    tailnet = FakeTailnet([listed("dev1-p1")])
    approver = Approver.before_sign_in(tailnet.api(), PROJECT)
    assert approver.approve_earlier(lambda _device: yours) is yours
    assert len(tailnet.approved) == int(yours)


def test_a_wrong_earlier_device_is_not_even_asked_about() -> None:
    tailnet = FakeTailnet([listed("dev1-p1", ["tag:server"])])
    approver = Approver.before_sign_in(tailnet.api(), PROJECT)
    assert not approver.approve_earlier(lambda _device: True)
    assert tailnet.approved == []
