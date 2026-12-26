"""Runs idle.sh against a folder that stands for the server, with a fake power button.

All times are minutes after the start. The files get a matching age before every check.
"""

import json
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import INFRA

CONF = "IDLE_MINUTES=60\nUNUSED_MINUTES=15\nCPU_PERCENT=10\n"
BEFORE_THE_START = -100.0


@dataclass(slots=True)
class FakeServer:
    root: Path
    processor_seconds: float = 0
    typed: float = BEFORE_THE_START
    screen_changed: float = BEFORE_THE_START
    message: float = BEFORE_THE_START
    conversation_reopened: float = BEFORE_THE_START

    def __post_init__(self) -> None:
        for folder in ("etc/sleipnr", "run", "proc", "dev/pts", "bin"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "sys/fs/cgroup/user.slice").mkdir(parents=True)
        (self.root / "home/p1/.claude/projects/work").mkdir(parents=True)
        (self.root / "etc/sleipnr/idle.conf").write_text(CONF)
        button = self.root / "bin/systemctl"
        button.write_text(f'#!/bin/bash\necho "$@" >> "{self.root}/pressed"\n')
        button.chmod(0o755)

    def _write_files(self, minute: int) -> None:
        started = time.time() - minute * 60
        uptime = f"{minute * 60}.00 0.00\n"
        (self.root / "proc/uptime").write_text(uptime)
        usage = self.root / "sys/fs/cgroup/user.slice/cpu.stat"
        usage.write_text(f"usage_usec {int(self.processor_seconds * 1_000_000)}\n")

        terminal = self.root / "dev/pts/0"
        terminal.touch()
        read, written = self.typed, self.screen_changed
        os.utime(terminal, (started + read * 60, started + written * 60))

        sent = datetime.fromtimestamp(started + self.message * 60, UTC)
        rows = [
            {"type": "user", "timestamp": sent.strftime("%Y-%m-%dT%H:%M:%S.000Z")},
            # Claude Code adds rows like this one when it only comes back.
            {"type": "last-prompt", "lastPrompt": "hello"},
        ]
        chat = self.root / "home/p1/.claude/projects/work/chat.jsonl"
        chat.write_text(
            "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
        )
        changed = started + max(self.message, self.conversation_reopened) * 60
        os.utime(chat, (changed, changed))

    def is_off_after_check(self, minute: int) -> bool:
        self._write_files(minute)
        path = f"{self.root / 'bin'}:{os.environ['PATH']}"
        command = ["bash", str(INFRA / "scripts/idle.sh"), str(self.root)]
        subprocess.run(command, check=True, env={**os.environ, "PATH": path})
        return (self.root / "pressed").exists()

    def minute_it_goes_off(self, start: int = 5, end: int = 90) -> int | None:
        for minute in range(start, end + 1, 5):
            if self.is_off_after_check(minute):
                return minute
        return None


@pytest.fixture
def fake(tmp_path: Path) -> FakeServer:
    """Right after a start, the programs come back by themselves."""
    return FakeServer(tmp_path, typed=0.3, screen_changed=0.4, conversation_reopened=1)


def test_a_start_that_nobody_uses_ends_after_15_minutes(fake: FakeServer) -> None:
    assert fake.minute_it_goes_off() == 15


def test_looking_at_an_old_conversation_is_not_use(fake: FakeServer) -> None:
    fake.screen_changed = 8  # another window size draws the screen again
    assert fake.minute_it_goes_off() == 15


@pytest.mark.parametrize("typed", [3.5, 8, 12])
def test_typing_keeps_it_on_for_an_hour(fake: FakeServer, typed: float) -> None:
    fake.typed = typed
    off = fake.minute_it_goes_off()
    assert off is not None
    assert typed + 60 <= off <= typed + 70


def test_a_message_in_the_first_minutes_counts(fake: FakeServer) -> None:
    fake.message = 1
    assert fake.minute_it_goes_off() == 65


def test_a_busy_processor_keeps_it_on(fake: FakeServer) -> None:
    for minute in range(5, 95, 5):
        fake.processor_seconds += 60  # 20% of one core
        assert not fake.is_off_after_check(minute)


def test_a_nearly_idle_processor_does_not(fake: FakeServer) -> None:
    for minute in (5, 10):
        fake.processor_seconds += 15  # 5% of one core
        assert not fake.is_off_after_check(minute)
    assert fake.is_off_after_check(15)


def test_the_keep_on_file_keeps_it_on(fake: FakeServer) -> None:
    (fake.root / "etc/sleipnr/keep-on").touch()
    assert fake.minute_it_goes_off() is None
