"""Offline tests of the wake command."""

from pathlib import Path

import pytest
import wake
from fakes import DEV1, EXAMPLE
from lib import launch_agent, phone_list, wake_service
from lib.phone_list import Entry, PhoneList
from lib.wake_service import Access


@pytest.mark.parametrize("command", ["now", "phone", "watch"])
def test_a_server_that_was_never_applied_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setattr(wake_service, "find_access", lambda _: None)
    monkeypatch.setattr(launch_agent, "AGENTS", tmp_path)
    with pytest.raises(wake_service.WakeError, match="Run apply first"):
        wake.run([command, str(EXAMPLE)])
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("listed", [True, False])
def test_a_new_secret_reaches_only_an_iphone_that_wakes_this_server(
    monkeypatch: pytest.MonkeyPatch, listed: bool
) -> None:
    old = Entry(name="dev1", address="https://one.example/", secret="old")
    new = Access(secret="new", address="https://one.example/")
    saved: list[Access] = []
    servers = PhoneList(servers=[old] if listed else [])
    monkeypatch.setattr(phone_list, "read", lambda: servers)
    monkeypatch.setattr(phone_list, "save", lambda _name, access: saved.append(access))
    monkeypatch.setattr(wake_service, "ready_access", lambda _server: new)
    wake.update_phone(DEV1)
    assert saved == ([new] if listed else [])
