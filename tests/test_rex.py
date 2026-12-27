"""Offline tests of asking Rex. Its answers here look like the real ones."""

import json
import subprocess
from dataclasses import dataclass, field

import pytest
from lib import rex
from lib.rex import RexError

ADDRESS = "https://dev1-p1.example.ts.net"
REFUSED = "Error: Rex.app is not accepting actions. Turn on Remote Control."


def client(name: str, kind: str, platform: str, state: str = "connected") -> object:
    info = {"kind": kind, "platform": platform}
    return {"client_id": name, "connection_state": state, "info": info}


@dataclass(slots=True)
class FakeCommand:
    clients: list[object] = field(default_factory=list)
    # What each app says to an action. Without an entry, it does it.
    says: dict[str, str] = field(default_factory=dict)
    hosts: list[tuple[str, str]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(" ".join(arguments))
        error = ""
        if "do" in arguments:
            error = self.says.get(arguments[arguments.index("-C") + 1], "")
        return subprocess.CompletedProcess(
            arguments, int(bool(error)), self._answer(arguments), error
        )

    def _answer(self, arguments: tuple[str, ...]) -> str:
        if "client" in arguments:
            return json.dumps({"clients": self.clients})
        hosts = [
            {"host": {"label": label, "endpoints": [at]}} for label, at in self.hosts
        ]
        return json.dumps({"hosts": hosts})


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch) -> FakeCommand:
    fake = FakeCommand()
    monkeypatch.setattr(rex, "_run", fake.run)
    return fake


def test_an_app_that_refuses_is_safe(command: FakeCommand) -> None:
    command.clients = [client("a", "app", "macos"), client("b", "cli", "macos")]
    command.says = {"a": REFUSED}
    assert rex.refuses_actions("macos")
    assert command.calls[-1] == "-C a do client.scroll.lines count=0"


@pytest.mark.parametrize("said", ["", "Error: no terminal is focused"])
def test_any_other_answer_is_not_safe(command: FakeCommand, said: str) -> None:
    command.clients = [client("a", "app", "ios"), client("b", "app", "ios")]
    command.says = {"a": REFUSED, "b": said}
    assert not rex.refuses_actions("ios", ADDRESS)


def test_an_app_that_is_not_connected_proves_nothing(command: FakeCommand) -> None:
    command.clients = [client("a", "app", "ios", "lost"), client("b", "app", "macos")]
    assert not rex.is_connected("ios", ADDRESS)
    assert not rex.refuses_actions("ios", ADDRESS)
    assert all(call.startswith(f"-S {ADDRESS} client") for call in command.calls)


def test_a_client_that_says_nothing_about_itself_is_no_app(
    command: FakeCommand,
) -> None:
    command.clients = [{"client_id": "a", "connection_state": "connected"}]
    assert not rex.is_connected("macos")


def test_only_the_host_with_this_address_is_forgotten(command: FakeCommand) -> None:
    command.hosts = [("mine", "https://other.example.ts.net"), ("dev1", ADDRESS)]
    assert rex.knows_host(ADDRESS)
    rex.forget_host(ADDRESS)
    assert command.calls[-1] == "hosts remove dev1"
    assert sum("remove" in call for call in command.calls) == 1


def test_what_rex_complains_about_is_passed_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(arguments, 1, "", "that name is taken")

    monkeypatch.setattr(rex, "_run", fail)
    with pytest.raises(RexError, match="that name is taken"):
        rex.knows_host(ADDRESS)


def test_the_window_for_a_new_host_opens_and_nothing_keeps_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[list[str]] = []
    started: list[subprocess.Popen[bytes]] = []
    real = subprocess.Popen

    def start(command: list[str], **_options: int) -> subprocess.Popen[bytes]:
        asked.append(command)
        started.append(real(["sleep", "60"]))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", start)
    with rex.add_host_window():
        assert started[0].poll() is None
    assert started[0].poll() is not None
    assert asked == [["osascript", "-e", rex.KEEP_ADD_HOST_OPEN]]
