"""Tests of how the wizard talks with the program that holds the key for Tailscale.

What that program does is tested in internal/mac/tailscale.
"""

import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen, FakeTailscale, config_with
from lib import mac_program
from lib.common import ConfigError, InfraError
from lib.config_files import ConfigFiles
from lib.mac_program import MacProgramError
from lib.screen import StoppedError
from lib.tailscale import (
    EndedError,
    NotAllowedError,
    Tailscale,
    WaitingDevice,
)
from pydantic import SecretStr
from steps import network
from steps.context import Context

LENT = "tskey-api-kLENT-madeup"
OLD = WaitingDevice(id="old", name="dev1", since="")


@pytest.mark.parametrize(
    "use",
    [
        Tailscale.has_key,
        Tailscale.look_at_key,
        Tailscale.delete_key,
        lambda it: it.lend(SecretStr("no token")),
        Tailscale.has_tag,
        Tailscale.add_tag,
        Tailscale.make_key,
        Tailscale.give_back,
        Tailscale.names_are_on,
        Tailscale.turn_on_names,
        Tailscale.plan,
        Tailscale.apply,
        Tailscale.update,
        lambda it: it.trust(["p1"]),
        Tailscale.close_network,
        lambda it: it.expect_server("dev1"),
        lambda it: it.expect_project("dev1-p1"),
        lambda it: it.approve_earlier(OLD),
        Tailscale.approve_newcomer,
        lambda it: it.find_devices(["dev1"]),
        lambda it: it.remove_devices(["dev1"]),
    ],
)
def test_the_program_knows_each_command(
    tmp_path: Path, use: Callable[[Tailscale], object]
) -> None:
    """Without a config, each has a problem. But not the one that it doesn't know."""
    tailscale = Tailscale(ConfigFiles("dev1", tmp_path))
    with pytest.raises(MacProgramError) as caught:
        use(tailscale)
    tailscale.end()
    assert "doesn't know" not in str(caught.value)
    assert not isinstance(caught.value, EndedError)


def test_no_test_opens_the_real_keychain(tmp_path: Path) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_tailnet(config_with(1))
    with pytest.raises(ConfigError, match="a test asked"):
        Tailscale(files).has_key()


def use_program(monkeypatch: pytest.MonkeyPatch, code: str) -> list[int]:
    """Puts this Python code in its place. The answer has one number for each start."""
    starts: list[int] = []

    def start(*_words: str) -> subprocess.Popen[str]:
        starts.append(1)
        return subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )

    monkeypatch.setattr(mac_program, "start", start)
    return starts


ANSWERS = """
import sys
for line in sys.stdin:
    print('{"answer": true, "lacks_right": false}', flush=True)
"""


def test_one_program_answers_for_the_whole_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    starts = use_program(monkeypatch, ANSWERS)
    tailscale = Tailscale(ConfigFiles("dev1", tmp_path))
    assert tailscale.has_key()
    assert tailscale.names_are_on()
    tailscale.end()
    tailscale.end()
    assert starts == [1]


def test_a_program_that_is_gone_is_not_started_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It would not know what the other one was told, such as your access token."""
    starts = use_program(monkeypatch, "")
    tailscale = Tailscale(ConfigFiles("dev1", tmp_path))
    for _ in range(2):
        with pytest.raises(EndedError):
            tailscale.has_key()
    tailscale.end()
    assert starts == [1]


def test_an_answer_that_nobody_waited_for_is_not_taken_for_the_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_program(monkeypatch, f"import time; time.sleep(0.5)\n{ANSWERS}")

    def stop(_number: int, _frame: object) -> None:
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGALRM, stop)
    tailscale = Tailscale(ConfigFiles("dev1", tmp_path))
    try:
        signal.setitimer(signal.ITIMER_REAL, 0.2)
        with pytest.raises(KeyboardInterrupt):
            tailscale.has_key()
    finally:
        signal.signal(signal.SIGALRM, before)
    with pytest.raises(EndedError):
        tailscale.give_back()
    tailscale.end()


# --- Making the key ---


@pytest.fixture
def context(tmp_path: Path) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    files.save_tailnet(config_with(1))
    return Context(FakeScreen(answers=[LENT]), files)


@pytest.fixture
def tailscale(context: Context) -> FakeTailscale:
    made = {"description": "Sleipnr wizard for dev1", "older": "none"}
    context.tailscale = FakeTailscale(
        context.files, has_tag=True, make_key=made, give_back=True
    )
    return context.tailscale


def shown_by(context: Context) -> str:
    assert isinstance(context.screen, FakeScreen)
    return "\n".join([*context.screen.shown, *context.screen.questions])


def test_the_access_token_goes_to_the_program_and_is_given_back(
    context: Context, tailscale: FakeTailscale
) -> None:
    network.make_key(context)
    assert tailscale.asked[0] == {"do": "lend", "token": LENT}
    assert tailscale.did == ["lend", "has tag", "make key", "give back"]
    assert "The access token no longer works." in shown_by(context)
    assert LENT not in shown_by(context)


def test_a_missing_tag_needs_your_yes(
    context: Context, tailscale: FakeTailscale
) -> None:
    tailscale.answers["has_tag"] = False
    assert isinstance(context.screen, FakeScreen)
    context.screen.says_yes = False
    with pytest.raises(StoppedError):
        network.make_key(context)
    assert tailscale.did == ["lend", "has tag", "give back"]
    context.screen.says_yes, context.screen.answers = True, [LENT]
    network.make_key(context)
    assert tailscale.did[3:] == ["lend", "has tag", "add tag", "make key", "give back"]


def test_somebody_without_the_role_is_told_who_can_do_it(
    context: Context, tailscale: FakeTailscale
) -> None:
    tailscale.answers["make_key"] = NotAllowedError("the key lacks a right")
    with pytest.raises(InfraError, match="owner or admin"):
        network.make_key(context)
    assert tailscale.did[-1] == "give back"


@pytest.mark.parametrize(
    ("command", "answer", "told"),
    [
        ("give_back", False, "missing: Delete the access token yourself"),
        (
            "make_key",
            {"description": "Sleipnr wizard for dev1", "older": "stay"},
            'missing: Delete older keys "Sleipnr wizard for dev1" yourself',
        ),
        (
            "make_key",
            {"description": "Sleipnr wizard for dev1", "older": "deleted"},
            "The key from an earlier setup is deleted.",
        ),
    ],
)
def test_you_are_told_what_is_left(
    context: Context,
    tailscale: FakeTailscale,
    command: str,
    answer: object,
    told: str,
) -> None:
    tailscale.answers[command] = answer
    network.make_key(context)
    assert told in shown_by(context)


@pytest.mark.parametrize(
    ("exit_code", "told"),
    [(0, False), (2, True)],
    ids=["it gave the token back and said so", "it broke off"],
)
def test_if_the_program_is_gone_you_hear_about_the_token_from_one_of_both(
    context: Context, monkeypatch: pytest.MonkeyPatch, exit_code: int, told: bool
) -> None:
    """It takes the token, and is gone when it should make the key."""
    answer = """print('{"answer": null, "lacks_right": false}', flush=True)"""
    code = f"import sys; input(); {answer}; input(); sys.exit({exit_code})"
    use_program(monkeypatch, code)
    with pytest.raises(EndedError):
        network.make_key(context)
    assert ("Delete the access token yourself" in shown_by(context)) is told
    assert "no longer works" not in shown_by(context)
