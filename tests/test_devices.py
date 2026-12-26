"""Offline tests of which devices on the tailnet are accepted."""

import pytest
from fakes import device, tailnet_with
from lib.devices import Device, DeviceError, find_project, find_server, online_server


def test_a_device_without_the_tag_is_refused() -> None:
    with pytest.raises(DeviceError, match="does not have the tag"):
        find_server(tailnet_with(device("dev1", [])), "dev1")


@pytest.mark.parametrize(
    "stranger",
    [device("dev1-p1", [], owner=2), device("dev1-p1", ["tag:server"])],
    ids=["someone else's", "tagged"],
)
def test_a_project_that_is_not_yours_is_refused(stranger: Device) -> None:
    with pytest.raises(DeviceError, match="does not belong to you"):
        find_project(tailnet_with(stranger), "dev1-p1")


def test_a_paused_server_is_reported() -> None:
    paused = tailnet_with(device("dev1", ["tag:server"], online=False))
    with pytest.raises(DeviceError, match="Run start"):
        online_server(paused, "dev1")
