"""Offline tests of how this Mac uses a project's file account."""

from contextlib import nullcontext
from pathlib import Path
from typing import Final

import pytest
from fakes import device
from lib import file_account
from lib.file_account import GREETING, ExchangeError, open_exchange
from lib.shared_folder import File

DEVICE: Final = device("dev1", ["tag:server"])


def let_server_run(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    server = ["/bin/bash", "-c", script]
    monkeypatch.setattr(file_account, "known_hosts_of", lambda _: nullcontext(Path()))
    monkeypatch.setattr(file_account, "ssh_command", lambda *_: server)


def test_a_server_that_goes_to_sleep_is_an_expected_problem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    let_server_run(monkeypatch, f"exec 0<&-; echo '{GREETING}'")
    with (
        pytest.raises(ExchangeError, match="broke off"),
        open_exchange(DEVICE, "p1") as exchange,
    ):
        exchange.look()


def test_a_large_file_may_take_longer(monkeypatch: pytest.MonkeyPatch) -> None:
    answers_late = f"echo '{GREETING}'; read -r; sleep 0.5; echo '{{\"done\": true}}'"
    let_server_run(monkeypatch, answers_late)
    monkeypatch.setattr(file_account, "ANSWER_WITHIN_SECONDS", 0.2)
    monkeypatch.setattr(file_account, "MIN_BYTES_PER_SECOND", 1)
    with open_exchange(DEVICE, "p1") as exchange:
        assert exchange.put("app", "base.db", File(b"12345", 0), None)
    with (
        pytest.raises(ExchangeError),
        open_exchange(DEVICE, "p1") as exchange,
    ):
        exchange.put("app", "base.db", File(b"", 0), None)
