"""Offline tests of the background program that wakes a server when Rex opens."""

from pathlib import Path

from fakes import DEV1, only_on_a_mac
from lib.watcher import watcher


def test_it_waits_for_rex_and_holds_no_secret(tmp_path: Path) -> None:
    command = watcher(DEV1, tmp_path / "dev1.json").command
    assert command[4:5] == ["com.superlogical.rex"]
    assert command[-2:] == ["now", str((tmp_path / "dev1.json").resolve())]
    assert all(Path(part).exists() for part in (command[3], command[5]))


@only_on_a_mac
def test_macos_has_the_program_that_runs_it(tmp_path: Path) -> None:
    assert Path(watcher(DEV1, tmp_path / "dev1.json").command[0]).exists()
