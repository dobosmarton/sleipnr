"""Offline tests of the background program that syncs shared files."""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fakes import DEV1, device, tailnet_with
from lib import sync_agent
from lib.config_files import ConfigFiles
from lib.devices import DeviceError, Tailnet
from lib.file_account import ExchangeError
from lib.project_sync import ProjectSync
from lib.sync_agent import keep_in_sync, server_if_awake


class EnoughError(Exception):
    """Ends the loop, which otherwise goes on forever."""


def test_each_project_has_its_own_and_finds_tailscale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: "/opt/some/bin/tailscale")
    one, two = (
        sync_agent.sync_agent(DEV1, project, tmp_path / "dev1.json")
        for project in ("p1", "p2")
    )
    assert one.label != two.label
    assert one.command[-3:] == ["watch", str((tmp_path / "dev1.json").resolve()), "p1"]
    assert Path(one.command[1]).exists()
    assert one.environment["PATH"].startswith("/opt/some/bin:")


@pytest.mark.parametrize("online", [True, False])
def test_a_sleeping_server_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, online: bool
) -> None:
    tailnet = tailnet_with(device("dev1", ["tag:server"], online=online))
    monkeypatch.setattr(sync_agent, "read_tailnet", lambda: tailnet)
    assert (server_if_awake("dev1") is not None) is online


def test_without_tailscale_it_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    def off() -> Tailnet:
        raise DeviceError("Tailscale is off")

    monkeypatch.setattr(sync_agent, "read_tailnet", off)
    assert server_if_awake("dev1") is None


def test_it_goes_on_after_a_problem_and_logs_each_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    waits: list[float] = []

    def wait(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            raise EnoughError

    def broken(*_all: object) -> None:
        raise ExchangeError("The server ended the exchange.")

    server = device("dev1", ["tag:server"])
    monkeypatch.setattr(sync_agent, "server_if_awake", lambda _name: server)
    monkeypatch.setattr(sync_agent, "open_exchange", broken)
    monkeypatch.setattr("time.sleep", wait)
    with pytest.raises(EnoughError):
        keep_in_sync(ConfigFiles("dev1", tmp_path), "p1")
    assert waits == [sync_agent.TRY_AGAIN_AFTER_SECONDS] * 3
    assert capsys.readouterr().err == "p1: The server ended the exchange.\n"


def test_while_connected_it_looks_again_and_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs: list[object] = []

    @contextmanager
    def connected(*_all: object) -> Generator[str]:
        yield "exchange"

    def wait(seconds: float) -> None:
        assert seconds == sync_agent.LOOK_EVERY_SECONDS
        if len(runs) == 3:
            raise EnoughError

    server = device("dev1", ["tag:server"])
    monkeypatch.setattr(sync_agent, "server_if_awake", lambda _name: server)
    monkeypatch.setattr(sync_agent, "open_exchange", connected)
    monkeypatch.setattr(ProjectSync, "run", lambda _self, one: runs.append(one))
    monkeypatch.setattr("time.sleep", wait)
    with pytest.raises(EnoughError):
        keep_in_sync(ConfigFiles("dev1", tmp_path), "p1")
    assert runs == ["exchange"] * 3
