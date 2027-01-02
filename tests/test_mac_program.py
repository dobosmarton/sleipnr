"""Tests of how the wizard runs the program for this Mac."""

import signal
import subprocess
from pathlib import Path
from typing import Literal

import pytest
from fakes import script
from lib import common, mac_program
from lib.common import ConfigError, InfraError, wait_until
from lib.go_programs import MAC_PROGRAM
from lib.mac_program import Answer, MacProgramError


def answering(
    monkeypatch: pytest.MonkeyPatch, says: str, problem: str, code: int
) -> None:
    done = subprocess.CompletedProcess[str]([], code, says, problem)
    monkeypatch.setattr(mac_program, "run", lambda *_words: done)


def test_an_answer_is_one_of_those_that_the_wizard_knows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answering(monkeypatch, '{"answer":"running"}', "", 0)
    assert mac_program.ask(Answer[Literal["running"]], "files") == "running"
    with pytest.raises(InfraError):
        mac_program.ask(Answer[Literal["absent"]], "files")


@pytest.mark.parametrize(
    ("problem", "reason"), [("not allowed\n", "^not allowed$"), ("", "broke off")]
)
def test_a_problem_is_passed_on(
    monkeypatch: pytest.MonkeyPatch, problem: str, reason: str
) -> None:
    answering(monkeypatch, '{"answer":true}', problem, 1)
    with pytest.raises(MacProgramError, match=reason):
        mac_program.ask(Answer[bool], "wake")


def test_the_background_program_ends_when_macos_says_so(
    tmp_path: Path, programs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(tmp_path / "tailscale", f"/usr/bin/touch '{tmp_path}/asked'\nexit 1")
    program = MAC_PROGRAM.build(programs)
    monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0.05)
    with subprocess.Popen(
        [program, "files", "watch", tmp_path / "dev1.json", "p1"],
        env={"PATH": str(tmp_path)},
        stderr=subprocess.PIPE,
    ) as process:
        # macOS checks a new program before its first start, and that takes a while.
        wait_until("the program", (tmp_path / "asked").exists, minutes=0.5)
        process.send_signal(signal.SIGTERM)
        _, problems = process.communicate(timeout=10)
    assert (process.returncode, problems) == (0, b"")


def test_no_test_changes_this_mac(tmp_path: Path) -> None:
    """Without the guard in conftest.py, this would start a program in the background."""
    config = tmp_path / "dev1.json"
    config.write_text("{}")
    with pytest.raises(ConfigError, match="a test asked"):
        mac_program.do("files", "start", str(config), "p1")
