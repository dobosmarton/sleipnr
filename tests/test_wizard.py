"""Offline tests of the wizard's command."""

import os
import subprocess
from pathlib import Path

import pytest
import wizard
from fakes import DEV1, INFRA, FakeScreen
from lib.common import ConfigError
from lib.config_files import ConfigFiles
from lib.remote import confirm_in_browser
from lib.step import Step
from steps import machine
from steps.context import Context


@pytest.mark.parametrize(
    ("known", "given", "picked"),
    [
        ([], [], "dev1"),
        (["dev3"], [], "dev3"),
        (["dev1", "dev2"], [], "dev1"),
        (["dev1"], ["dev2"], "dev2"),
    ],
    ids=["first server", "the only one", "asks which", "named"],
)
def test_which_server_is_meant(
    monkeypatch: pytest.MonkeyPatch, known: list[str], given: list[str], picked: str
) -> None:
    monkeypatch.setattr(wizard, "known_servers", lambda: known)
    assert wizard.pick_server(FakeScreen(), given) == picked


@pytest.mark.parametrize("arguments", [[], ["other"], ["setup", "a", "b"]])
def test_anything_else_shows_how_to_use_it(arguments: list[str]) -> None:
    with pytest.raises(ConfigError, match=r"\./sleipnr setup"):
        wizard.run(arguments)


@pytest.mark.parametrize(
    ("command", "opens"),
    [
        ("setup", True),
        ("add", True),
        ("files", True),
        ("restore", True),
        ("status", False),
    ],
)
def test_only_what_changes_something_may_open_a_sign_in_page(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str, opens: bool
) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    contexts: list[Context] = []

    def remember(context: Context) -> list[Step]:
        contexts.append(context)
        return []

    monkeypatch.setattr(wizard, "ConfigFiles", lambda _name: files)
    monkeypatch.setattr(wizard, "all_steps", remember)
    monkeypatch.setattr(wizard, "show_status", lambda *_all: True)
    monkeypatch.setattr(machine, "final_check", lambda _context: None)
    monkeypatch.setattr(wizard, "add_project", lambda _context: None)
    monkeypatch.setattr(wizard, "choose_again", lambda _context: None)
    monkeypatch.setattr(wizard, "restore", lambda _context: None)
    wizard.run([command, "dev1"])
    assert (contexts[0].confirm is confirm_in_browser) is opens


@pytest.mark.parametrize(
    ("system", "says"),
    [("Darwin", "./sleipnr status"), ("Linux", "This wizard runs on a Mac.\n")],
)
def test_the_launcher_starts_the_wizard_only_on_a_mac(
    tmp_path: Path, system: str, says: str
) -> None:
    (tmp_path / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    (tmp_path / "uname").chmod(0o755)
    done = subprocess.run(
        [INFRA.parent / "sleipnr"],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert says in done.stderr
