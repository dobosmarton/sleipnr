"""Offline tests of how code gets into a project's account."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import pytest
from fakes import CLIENT, DEV1, Repository, device, tailnet_with
from lib import delivery
from lib.delivery import DeliveryError, deliver, set_author
from lib.devices import Device
from lib.server_config import Source


@dataclass
class FakeServer:
    arrives: bool = True
    accounts: list[str] = field(default_factory=list)
    commands: list[Sequence[str]] = field(default_factory=list)
    sent: list[int] = field(default_factory=list)

    def send(
        self, _device: Device, account: str, command: Sequence[str], parcel: IO[bytes]
    ) -> bool:
        self.sent.append(parcel.tell())
        self.accounts.append(account)
        self.commands.append(command)
        return self.arrives


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    fake = FakeServer()
    here = tailnet_with(device("dev1", ["tag:server"]))
    monkeypatch.setattr(delivery, "read_tailnet", lambda: here)
    monkeypatch.setattr(delivery, "send_to_server", fake.send)
    return fake


@pytest.fixture
def source(tmp_path: Path) -> Source:
    return Source(place=str(Repository.create(tmp_path / "app").folder))


def test_it_runs_as_the_project_and_inside_its_network(
    server: FakeServer, source: Source
) -> None:
    deliver(DEV1, "p1", source)
    assert server.accounts == ["p1"]
    assert server.commands[0][:2] == ["systemd-run", "--user"]
    assert server.sent[0] > 0


def test_the_server_learns_what_the_code_is_called(
    server: FakeServer, source: Source
) -> None:
    deliver(DEV1, "p1", source)
    label = ["app", "main", "", "Ann", "ann@example.com"]
    assert server.commands[0][-5:] == label


def test_code_that_did_not_arrive_is_an_error(
    server: FakeServer, source: Source
) -> None:
    server.arrives = False
    with pytest.raises(DeliveryError, match="did not reach p1"):
        deliver(DEV1, "p1", source)


def test_the_author_is_set_by_the_project_itself(
    server: FakeServer, source: Source
) -> None:
    set_author(DEV1, "p1", source, CLIENT)
    assert server.accounts == ["p1"]
    assert server.commands[0][:2] == ["systemd-run", "--user"]
    assert server.commands[0][-3:] == ["app", CLIENT.name, CLIENT.email]
    assert server.sent == [0]
    server.arrives = False
    with pytest.raises(DeliveryError, match="app in p1 still has"):
        set_author(DEV1, "p1", source, CLIENT)
