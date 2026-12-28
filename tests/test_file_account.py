"""Offline tests of how this Mac uses a project's file account."""

from contextlib import nullcontext
from pathlib import Path

import pytest
from fakes import device
from lib import file_account
from lib.file_account import GREETING, ExchangeError, open_exchange


@pytest.fixture
def leaves_after_greeting(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server that stops listening, as it does when it goes to sleep."""
    server = ["/bin/bash", "-c", f"exec 0<&-; echo '{GREETING}'"]
    monkeypatch.setattr(file_account, "known_hosts_of", lambda _: nullcontext(Path()))
    monkeypatch.setattr(file_account, "ssh_command", lambda *_: server)


@pytest.mark.usefixtures("leaves_after_greeting")
def test_a_server_that_goes_to_sleep_is_an_expected_problem() -> None:
    with (
        pytest.raises(ExchangeError, match="broke off"),
        open_exchange(device("dev1", ["tag:server"]), "p1") as exchange,
    ):
        exchange.look()
