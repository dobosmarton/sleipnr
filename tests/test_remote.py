"""Offline tests of how scripts run on a server, and of what its answer may do."""

import time
from pathlib import Path

import pytest
from fakes import LINK, device
from lib import remote, sign_in
from lib.common import InfraError

IN = f"{remote.CONNECTED}\n"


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
    monkeypatch.setattr(sign_in, "open_link", opened.append)
    lines = [f"# To authenticate, visit: {LINK}\n", IN, "ok    test\n"]
    remote.show_output(lines, remote.print_line)
    printed = capsys.readouterr().out
    assert opened == [LINK]
    assert LINK not in printed
    assert printed.endswith("\nok    test\n")
    assert remote.CONNECTED not in printed


def test_a_link_from_the_server_is_never_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not even as its first line, when Tailscale didn't ask for a sign-in."""
    opened: list[str] = []
    monkeypatch.setattr(sign_in, "open_link", opened.append)
    remote.show_output([IN, f"# visit: {LINK}\n"], remote.print_line)
    assert opened == []


def test_a_refused_connection_is_shown(capsys: pytest.CaptureFixture[str]) -> None:
    remote.show_output(["ssh: Connection refused\n"], remote.print_line)
    assert "Connection refused" in capsys.readouterr().out


def test_looking_ends_when_a_sign_in_would_be_needed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real ssh waits for the sign-in. This one waits for a minute."""
    waits = ["/bin/sh", "-c", f"echo '# visit: {LINK}'; exec sleep 60"]
    monkeypatch.setattr(remote, "_saying_when_connected", lambda _command: waits)

    def refuse(_link: str) -> None:
        raise InfraError("not now")

    started = time.monotonic()
    with pytest.raises(InfraError, match="not now"):
        remote.run_on_server(device("dev1", []), "", [], sign_in=refuse)
    assert time.monotonic() - started < 10
