"""Offline tests of finding what a project has only on the server."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import IO

import pytest
from fakes import DEV1, INFRA, Repository, device, tailnet_with
from lib import unsaved_work
from lib.devices import Device
from lib.remote import confirm_in_browser
from lib.servers import PROJECT_SHELL
from lib.unsaved_work import MOST_LINES, UnsavedWorkError, find_unsaved_work

SCRIPT = INFRA / "scripts/unsaved_work.sh"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """With a timeout command, which macOS doesn't have."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/timeout").write_text('#!/bin/bash\nshift\nexec "$@"\n')
    (tmp_path / "bin/timeout").chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    return home


def look(home: Path) -> str:
    path = f"{home.parent / 'bin'}:/usr/bin:/bin:/usr/sbin:/sbin"
    environment = {"HOME": str(home), "PATH": path, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(
        ["bash", SCRIPT],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
    )
    assert done.stderr == ""
    return done.stdout


def pushed(home: Path, name: str = "app") -> Repository:
    """Everything in it is also somewhere else."""
    repository = Repository.create(home / "work" / name)
    other = home.parent / f"{name}.git"
    subprocess.run(["git", "init", "--quiet", "--bare", other], check=True)
    repository.git("remote", "add", "origin", str(other))
    repository.git("push", "--quiet", "origin", "main")
    return repository


class TestTheScript:
    def test_nothing_is_said_if_all_is_saved(self, home: Path) -> None:
        pushed(home)
        assert look(home) == ""

    def test_changes_commits_and_stashes_are_counted(self, home: Path) -> None:
        repository = pushed(home)
        repository.write("kept.txt", "two")
        repository.git("stash")
        repository.git("switch", "--quiet", "--create", "agent/idea")
        repository.write("idea.txt", "one")
        repository.commit()
        repository.git("switch", "--quiet", "main")
        repository.write("new.txt", "one")
        found = "app: 1 changed files, 1 commits not pushed, 1 stashes"
        assert found in look(home)

    def test_a_commit_on_no_branch_counts_too(self, home: Path) -> None:
        repository = pushed(home)
        repository.git("switch", "--quiet", "--detach")
        repository.write("lost.txt", "one")
        repository.commit()
        assert "0 changed files, 1 commits not pushed" in look(home)

    def test_a_repository_without_a_commit_does_not_end_the_list(
        self, home: Path
    ) -> None:
        for name in ("a-new-one", "z-new-one"):
            folder = home / "work" / name
            subprocess.run(["git", "init", "--quiet", folder], check=True)
            (folder / "draft.txt").touch()
        found = look(home)
        assert "a-new-one: 1 changed files, 0 commits" in found
        assert "z-new-one: 1 changed files, 0 commits" in found

    def test_a_repository_that_git_cannot_read_is_not_called_saved(
        self, home: Path
    ) -> None:
        repository = pushed(home)
        (repository.folder / ".git/index").write_text("broken")
        assert "app: Git can't read it" in look(home)

    def test_only_some_of_many_loose_files_are_named(self, home: Path) -> None:
        (home / ".hidden").touch()
        for number in range(3000):
            (home / f"a-file-with-a-long-name-{number}").touch()
        found = look(home)
        assert "3000 files outside a repository" in found
        assert found.count("a-file-with-a-long-name") == 20
        assert ".hidden" not in found

    def test_a_folder_that_is_shared_as_a_whole_is_on_the_mac(self, home: Path) -> None:
        for name in ("shared", "own"):
            (home / "work" / name).mkdir(parents=True)
            (home / "work" / name / "data.txt").touch()
        (home / "work/shared/.sleipnr-id").touch()
        found = look(home)
        assert "own/data.txt" in found
        assert "shared/data.txt" not in found

    def test_conversations_are_counted(self, home: Path) -> None:
        folder = home / ".claude/projects/app"
        folder.mkdir(parents=True)
        (folder / "one.jsonl").touch()
        assert look(home) == "1 conversations with Claude\n"


type Answer = Callable[[list[str], bool], list[tuple[str, tuple[str, ...]]]]


@pytest.fixture
def answer(monkeypatch: pytest.MonkeyPatch) -> Answer:
    """The server prints these lines. Returns who was asked, and with which command."""

    def use(lines: list[str], works: bool) -> list[tuple[str, tuple[str, ...]]]:
        asked: list[tuple[str, tuple[str, ...]]] = []

        def send(
            _device: Device,
            account: str,
            command: tuple[str, ...],
            script: IO[bytes],
            show: Callable[[str], None],
            _confirm: Callable[[str], None],
        ) -> bool:
            assert script.read() == SCRIPT.read_bytes()
            asked.append((account, command))
            for line in lines:
                show(line)
            return works

        monkeypatch.setattr(unsaved_work, "send_to_server", send)
        return asked

    tailnet = tailnet_with(device("dev1", ["tag:server"]))
    monkeypatch.setattr(unsaved_work, "read_tailnet", lambda: tailnet)
    return use


class TestAsking:
    def test_git_of_a_project_runs_only_in_its_own_network(
        self, answer: Answer
    ) -> None:
        asked = answer(["app: 1 changed files\n"], True)
        found = find_unsaved_work(DEV1, "p1", confirm_in_browser)
        assert found == ["app: 1 changed files"]
        assert asked == [("p1", PROJECT_SHELL)]

    def test_an_agent_cannot_change_what_the_terminal_shows(
        self, answer: Answer
    ) -> None:
        answer(["\x1b[2Jall is saved\n", *["x" * 999 + "\n"] * 999], True)
        found = find_unsaved_work(DEV1, "p1", confirm_in_browser)
        assert found[0] == r"'\x1b[2Jall is saved'"
        assert len(found[1]) == 200

    def test_a_long_list_says_that_it_is_shortened(self, answer: Answer) -> None:
        answer(["a line\n"] * (MOST_LINES + 5), True)
        found = find_unsaved_work(DEV1, "p1", confirm_in_browser)
        assert found[MOST_LINES:] == ["... and 5 more lines"]

    def test_a_look_that_failed_does_not_count_as_saved(self, answer: Answer) -> None:
        answer([], False)
        with pytest.raises(UnsavedWorkError):
            find_unsaved_work(DEV1, "p1", confirm_in_browser)
