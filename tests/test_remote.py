"""Offline tests of how scripts run on a server, and of what its answer may do."""

from pathlib import Path

import pytest
from fakes import LINK, device
from lib import remote


def test_ssh_accepts_only_the_keys_tailscale_knows() -> None:
    dev1 = device("dev1", ["tag:server"])
    command = remote.ssh_command(dev1, Path("/keys"), ["echo", "a b"])
    assert "StrictHostKeyChecking=yes" in command
    assert "UserKnownHostsFile=/keys" in command
    assert command[-2:] == ["ubuntu@100.64.0.9", "echo 'a b'"]


def test_the_sign_in_link_is_opened_and_not_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(remote, "open_link", opened.append)
    lines = [f"# To authenticate, visit: {LINK}\n", "ok    test\n"]
    remote.show_output(lines, remote.print_line)
    printed = capsys.readouterr().out
    assert opened == [LINK]
    assert LINK not in printed
    assert "ok    test" in printed


def test_a_link_from_the_server_is_never_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(remote, "open_link", opened.append)
    remote.show_output(["ok    test\n", f"# visit: {LINK}\n"], remote.print_line)
    assert opened == []
