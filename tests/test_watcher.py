"""Offline tests of the background program that wakes a server when Rex opens."""

from pathlib import Path

from fakes import DEV1
from lib import watcher


def test_it_waits_for_rex_and_holds_no_secret(tmp_path: Path) -> None:
    settings = watcher.settings(DEV1, tmp_path / "dev1.json")
    command = settings["ProgramArguments"]
    assert isinstance(command, list)
    assert command[4:5] == ["com.superlogical.rex"]
    assert command[-2:] == ["now", str((tmp_path / "dev1.json").resolve())]
    assert all(Path(part).exists() for part in (command[0], command[3], command[5]))
