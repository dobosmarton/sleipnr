"""Offline tests that only the server's own refusal counts as one."""

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from fakes import device
from lib import door_test
from lib.door_test import possible_misuse

SERVER = device("dev1", ["tag:server"])
GREETING = '{"sleipnr": "shared files"}\n'
NO_TERMINAL = "This account opens no terminal.\n"
REFUSALS = {
    "-tt": NO_TERMINAL,
    "-s": "sftp disabled\n",
    "-W": "channel 0: open failed: administratively prohibited: port forwarding\n",
    "-N": "Error: remote port forwarding failed for listen port 0\n",
    "": GREETING,
}


def use_answers(monkeypatch: pytest.MonkeyPatch, answers: dict[str, str]) -> None:
    def run(command: Sequence[str], **_all: object) -> object:
        option = command[1] if command[1] in answers else ""
        out = answers[option].encode()
        return subprocess.CompletedProcess(command, 1, stdout=out)

    monkeypatch.setattr(door_test, "send_to_server", lambda *_all: True)
    monkeypatch.setattr("lib.door_test.subprocess.run", run)


def test_the_real_program_says_this_first(go_program: Path, tmp_path: Path) -> None:
    """Otherwise every new server would fail the tests."""
    places = (str(tmp_path), str(tmp_path / "list.json"))
    command = [str(go_program), "exchange-files", *places]
    said = subprocess.run(command, input=b"", stdout=subprocess.PIPE, check=False)
    assert said.stdout.decode() == GREETING
    assert door_test.GREETING in GREETING


def test_a_server_that_refuses_all_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    use_answers(monkeypatch, REFUSALS)
    assert possible_misuse(SERVER, "p1") == []


def test_a_dead_connection_passes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    use_answers(monkeypatch, dict.fromkeys(REFUSALS, "Connection refused\n"))
    assert len(possible_misuse(SERVER, "p1")) == len(door_test.ATTEMPTS)


def test_an_account_with_a_shell_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    shell = f"{GREETING}{door_test.SAID_BY_A_SHELL}\n"
    use_answers(monkeypatch, {**REFUSALS, "": shell, "-tt": NO_TERMINAL + shell})
    assert possible_misuse(SERVER, "p1") == ["running a command", "opening a terminal"]
