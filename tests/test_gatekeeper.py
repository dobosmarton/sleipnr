"""Offline tests of the whole way of a push, with real Git and a folder as GitHub."""

import json
import os
import re
import shlex
import socket
import subprocess
import tempfile
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from typing import Literal

import pytest
from fakes import FakeApi, Repository
from lib.json_shapes import as_object

APP = "https://github.com/me/app.git"
OWN_BRANCH = "refs/heads/agent/fix"
PUSH = ("push", "origin", "HEAD:agent/fix")
# Where the program looks for its socket, and what it tells the hook of Git.
PLACE = "SLEIPNR_GATE"
SETTINGS = "SLEIPNR_GATE_SETTINGS"
REPOSITORY = "SLEIPNR_GATE_REPOSITORY"

type Tool = Literal["confirm_push", "list_pull_requests", "open_pull_request"]


@dataclass(frozen=True, slots=True)
class World:
    root: Path
    socket: Path
    api: FakeApi
    program: Path

    @property
    def github(self) -> Path:
        return self.root / "github/me/app.git"

    @property
    def code(self) -> Repository:
        """For the steps before a test. They fail loudly, and don't need the gatekeeper."""
        return Repository(self.root / "work/app")

    def git(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """As the agent does it. Its Git finds the helper on the PATH."""
        return subprocess.run(
            ["git", *arguments],
            cwd=self.code.folder,
            env={
                **os.environ,
                "GIT_CONFIG_GLOBAL": str(self.root / "rules"),
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                PLACE: str(self.socket),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def commit(self, name: str, contents: str = "new") -> str:
        self.code.write(name, contents)
        self.code.git("add", "--force", name)
        self.code.git("commit", "--quiet", "--message", f"Change {name}")
        return self.code.git("rev-parse", "HEAD")

    def on_github(self) -> dict[str, str]:
        command = ["git", "for-each-ref", "--format=%(refname) %(objectname)"]
        lines = subprocess.check_output(command, cwd=self.github, text=True)
        return dict(line.split() for line in lines.splitlines())

    def become(self, *, private: bool) -> None:
        facts = {"private": private, "default_branch": "main"}
        self.api.answers["GET", "/repos/me/app"] = facts

    def use(self, tool: Tool, details: dict[str, object]) -> tuple[bool, str]:
        """As the agent's program does it. Says whether it worked, and the text."""
        call = {"name": tool, "arguments": {"repository": "me/app", **details}}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}
        done = subprocess.run(
            [self.program, "agent-tools"],
            env={**os.environ, PLACE: str(self.socket)},
            input=json.dumps(message) + "\n",
            capture_output=True,
            text=True,
            check=True,
        )
        result = as_object(as_object(json.loads(done.stdout))["result"])
        content = result["content"]
        assert isinstance(content, list)
        return not result["isError"], str(as_object(content[0])["text"])

    def say_yes(self, printed: str) -> dict[str, object]:
        """What the agent does with the message of git push, after you agreed."""
        found = re.search(r"\{.*\}", printed)
        assert found, printed
        question = as_object(json.loads(found[0]))
        worked, text = self.use("confirm_push", question)
        assert worked, text
        return question


@pytest.fixture
def world(tmp_path: Path, api: FakeApi, go_program: Path) -> Generator[World]:
    """A project whose repository is on GitHub, with one commit on main."""
    # The address of a socket can't be as long as tmp_path.
    with tempfile.TemporaryDirectory() as short, socket.socket(socket.AF_UNIX) as gate:
        world = World(tmp_path, Path(short) / "gate", api, go_program)
        code = Repository.create(world.code.folder)
        world.github.parent.mkdir(parents=True)
        code.git("clone", "--quiet", "--bare", ".", str(world.github))
        code.git("remote", "add", "origin", APP)
        world.become(private=False)
        gate.bind(str(world.socket))
        gate.listen()
        settings = write_settings(tmp_path, api.address)
        lead_git_to_the_gatekeeper(tmp_path, go_program)
        answer = (gate, [str(go_program), "gate", str(settings)])
        Thread(target=answer_all, args=answer, daemon=True).start()
        yield world


def lead_git_to_the_gatekeeper(root: Path, program: Path) -> None:
    """What setup.sh does for a project, and github.sh for its repositories."""
    command = [str(program), "git-rules", str(root / "repositories.json")]
    (root / "rules").write_bytes(subprocess.check_output(command))
    helper = root / "bin/git-remote-sleipnr"
    helper.parent.mkdir()
    helper.write_text(f'#!/bin/sh\nexec {shlex.quote(str(program))} git-remote "$@"\n')
    helper.chmod(0o755)


def write_settings(root: Path, api: str) -> Path:
    shared = {
        "app": {"to_server": [".env"], "both_ways": ["notes"]},
        "data": {"to_server": [], "both_ways": ["."]},
    }
    (root / "shared.json").write_text(json.dumps(shared))
    settings = {
        "github": str(root / "github"),
        "api": api,
        "state": str(root / "state"),
        "keys": str(root / "keys"),
        "work": str(root / "work"),
        "shared_list": str(root / "shared.json"),
        "repositories": str(root / "repositories.json"),
        "banned_words": ["robot"],
    }
    (root / "repositories.json").write_text(json.dumps({"me/app": "app"}))
    (root / "settings.json").write_text(json.dumps(settings))
    return root / "settings.json"


def answer_all(gate: socket.socket, program: Sequence[str]) -> None:
    """What systemd does on the server: one program for each connection."""
    while True:
        try:
            connection, _ = gate.accept()
        except OSError:
            return  # the test is over
        with connection:
            subprocess.run(
                program,
                stdin=connection.fileno(),
                stdout=connection.fileno(),
                stderr=subprocess.DEVNULL,
                check=False,
            )


class TestPrivateRepository:
    @pytest.fixture(autouse=True)
    def private(self, world: World) -> None:
        world.become(private=True)

    def test_the_agent_can_push_its_own_branch(self, world: World) -> None:
        commit = world.commit("a.txt")
        done = world.git(*PUSH)
        assert done.returncode == 0, done.stderr
        assert world.on_github()[OWN_BRANCH] == commit

    def test_the_agent_can_fetch_what_others_pushed(self, world: World) -> None:
        someone = Repository.create(world.root / "someone")
        someone.git("fetch", "--quiet", str(world.github), "main")
        someone.git("reset", "--quiet", "--hard", "FETCH_HEAD")
        someone.write("theirs.txt", "")
        someone.commit()
        someone.git("push", "--quiet", str(world.github), "HEAD:main")
        assert world.git("fetch", "origin").returncode == 0
        assert "theirs.txt" in world.git("ls-tree", "--name-only", "FETCH_HEAD").stdout

    @pytest.mark.parametrize(
        ("target", "reason"),
        [
            ("HEAD:main", "refs/heads/main is not yours"),
            ("HEAD:refs/tags/v1", "refs/tags/v1 is not yours"),
            ("HEAD:refs/heads/agent", "refs/heads/agent is not yours"),
            ("HEAD:refs/pull/1/head", "is not yours"),
        ],
    )
    def test_nothing_else_can_be_pushed(
        self, world: World, target: str, reason: str
    ) -> None:
        before = world.on_github()
        world.commit("a.txt")
        done = world.git("push", "--force", "origin", target)
        assert done.returncode != 0
        assert reason in done.stderr
        assert world.on_github() == before

    def test_one_wrong_branch_stops_the_whole_push(self, world: World) -> None:
        before = world.on_github()
        world.commit("a.txt")
        done = world.git("push", "origin", "HEAD:agent/fix", "HEAD:main")
        assert done.returncode != 0
        assert world.on_github() == before

    def test_commits_on_github_are_never_lost(self, world: World) -> None:
        world.commit("a.txt")
        assert world.git(*PUSH).returncode == 0
        before = world.on_github()
        world.code.git("reset", "--quiet", "--hard", "HEAD~1")
        world.commit("b.txt")
        rewritten = world.git("push", "--force", "origin", "HEAD:agent/fix")
        assert "has other commits on GitHub" in rewritten.stderr
        deleted = world.git("push", "origin", ":agent/fix")
        assert "Only a person deletes" in deleted.stderr
        assert world.on_github() == before

    def test_what_github_runs_can_not_be_changed(self, world: World) -> None:
        world.commit(".github/workflows/test.yml")
        done = world.git(*PUSH)
        assert "Only a person changes what GitHub runs" in done.stderr
        assert OWN_BRANCH not in world.on_github()

    def test_a_message_with_a_banned_word_has_to_change(self, world: World) -> None:
        world.commit("a.txt")
        amend = ("commit", "--quiet", "--amend", "--message")
        world.code.git(*amend, "Add a\n\nCo-Authored-By: Robot <robot@example.com>")
        refused = world.git(*PUSH)
        assert "doesn't want some words in commit messages" in refused.stderr
        assert OWN_BRANCH not in world.on_github()
        world.code.git(*amend, "Add a")
        assert world.git(*PUSH).returncode == 0

    def test_a_merge_can_not_hide_a_change(self, world: World) -> None:
        world.code.git("switch", "--quiet", "--create", "agent/fix")
        world.commit("a.txt")
        world.code.git("switch", "--quiet", "--create", "agent/other", "main")
        world.commit("b.txt")
        world.code.git("merge", "--quiet", "--no-commit", "agent/fix")
        world.commit(".github/workflows/test.yml")
        world.code.git("rev-parse", "--verify", "HEAD^2")  # it is a merge
        done = world.git(*PUSH)
        assert "Only a person changes what GitHub runs" in done.stderr

    def test_a_merge_can_not_bring_back_what_github_ran_before(
        self, world: World
    ) -> None:
        """The file is then the same as on one of the two sides, so it looks unchanged."""
        world.commit(".github/workflows/test.yml", "old")
        world.code.git("branch", "older")
        world.commit(".github/workflows/test.yml", "safe")
        world.code.git("push", "--quiet", str(world.github), "main", "older")
        world.code.git("switch", "--quiet", "--create", "agent/fix")
        world.commit("a.txt")
        world.code.git("switch", "--quiet", "older")
        world.commit("b.txt")
        world.code.git("switch", "--quiet", "agent/fix")
        world.code.git("merge", "--quiet", "--no-commit", "older")
        world.commit(".github/workflows/test.yml", "old")
        world.code.git("rev-parse", "--verify", "HEAD^2")  # it is a merge
        done = world.git("push", "origin", "agent/fix")
        assert "Only a person changes what GitHub runs" in done.stderr
        assert OWN_BRANCH not in world.on_github()

    def test_a_merge_of_many_branches_is_refused(self, world: World) -> None:
        for name in ("one", "two"):
            world.code.git("switch", "--quiet", "--create", name, "main")
            world.commit(f"{name}.txt")
        world.code.git("switch", "--quiet", "--create", "agent/fix", "main")
        world.commit("a.txt")
        world.code.git("merge", "--quiet", "--no-edit", "one", "two")
        done = world.git("push", "origin", "agent/fix")
        assert "Merge them one at a time" in done.stderr
        assert OWN_BRANCH not in world.on_github()

    @pytest.mark.parametrize("name", [".github", ".github/workflows"])
    def test_a_link_can_not_stand_in_for_what_github_runs(
        self, world: World, name: str
    ) -> None:
        link = world.code.folder / name
        link.parent.mkdir(exist_ok=True)
        link.symlink_to("elsewhere")
        world.code.git("add", name)
        world.code.git("commit", "--quiet", "--message", "Link")
        done = world.git(*PUSH)
        assert "Only a person changes what GitHub runs" in done.stderr

    def test_a_branch_can_not_have_a_name_that_deceives_you(self, world: World) -> None:
        world.commit("a.txt")
        done = world.git("push", "origin", "HEAD:refs/heads/agent/a\u202eb")
        assert "characters that can't be shown" in done.stderr
        assert len(world.on_github()) == 1

    def test_a_copy_without_the_history_can_push(self, world: World) -> None:
        assert world.git("fetch", "--depth=1", "origin", "main").returncode == 0
        world.code.git("reset", "--quiet", "--hard", "FETCH_HEAD")
        assert world.code.git("rev-parse", "--is-shallow-repository") == "true"
        commit = world.commit("a.txt")
        done = world.git(*PUSH)
        assert done.returncode == 0, done.stderr
        assert world.on_github()[OWN_BRANCH] == commit

    def test_a_workflow_that_came_from_main_is_no_change(self, world: World) -> None:
        world.code.git("switch", "--quiet", "--create", "agent/fix")
        world.commit("a.txt")
        world.code.git("switch", "--quiet", "main")
        world.commit(".github/workflows/test.yml")
        world.code.git("push", "--quiet", str(world.github), "main")
        world.code.git("switch", "--quiet", "agent/fix")
        world.code.git("merge", "--quiet", "--no-edit", "main")
        done = world.git("push", "origin", "agent/fix")
        assert done.returncode == 0, done.stderr


class TestPublicRepository:
    def test_a_new_branch_needs_your_yes_and_later_pushes_do_not(
        self, world: World
    ) -> None:
        commit = world.commit("a.txt")
        first = world.git(*PUSH)
        assert first.returncode != 0
        assert "Nothing was pushed yet" in first.stderr
        assert OWN_BRANCH not in world.on_github()
        question = world.say_yes(first.stderr)
        assert (question["branch"], question["commit"]) == ("agent/fix", commit)
        assert world.git(*PUSH).returncode == 0
        later = world.commit("b.txt")
        assert world.git(*PUSH).returncode == 0
        assert world.on_github()[OWN_BRANCH] == later

    def test_a_yes_is_only_for_what_you_saw(self, world: World) -> None:
        world.commit("a.txt")
        world.say_yes(world.git(*PUSH).stderr)
        world.commit("b.txt")
        assert world.git(*PUSH).returncode != 0
        assert OWN_BRANCH not in world.on_github()

    @pytest.mark.parametrize(
        ("name", "contents"),
        [
            (".env", "anything"),
            ("notes/today.md", "anything"),
            ("harmless.txt", "KEY=12345"),
            ("copy.csv", "a,b,c"),
        ],
    )
    def test_no_yes_makes_a_private_file_public(
        self, world: World, name: str, contents: str
    ) -> None:
        """By its name, or because it is a copy of one that has another name."""
        world.commit("a.txt")
        world.say_yes(world.git(*PUSH).stderr)
        assert world.git(*PUSH).returncode == 0
        (world.code.folder / ".env").write_text("KEY=12345")
        (world.root / "work/data").mkdir()
        (world.root / "work/data/prices.csv").write_text("a,b,c")
        before = world.on_github()
        commit = world.commit(name, contents)
        assert f"private files or copies of them: {name}." in world.git(*PUSH).stderr
        yes = world.use("confirm_push", {"branch": "agent/fix", "commit": commit})
        assert yes == (True, "{}")
        assert world.git(*PUSH).returncode != 0
        assert world.on_github() == before

    def test_the_agent_can_go_on_without_the_private_file(self, world: World) -> None:
        world.commit(".env", "KEY=12345")
        assert "Nothing was pushed yet" not in world.git(*PUSH).stderr
        world.code.git("reset", "--quiet", "--hard", "HEAD~1")
        commit = world.commit("a.txt")
        world.say_yes(world.git(*PUSH).stderr)
        assert world.git(*PUSH).returncode == 0
        assert world.on_github()[OWN_BRANCH] == commit

    def test_a_new_branch_can_not_pass_as_an_old_one(self, world: World) -> None:
        """What a push says about the branch comes from the project, so it can be a lie."""
        assert (
            world.git("fetch", "origin").returncode == 0
        )  # fills the gatekeeper's copy
        main = world.on_github()["refs/heads/main"]
        lie = f"{main} {main} {OWN_BRANCH}\n"
        about = {
            SETTINGS: str(world.root / "settings.json"),
            REPOSITORY: "me/app",
        }
        done = subprocess.run(
            [world.program, "check-push"],
            env={**os.environ, **about},
            input=lie,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode != 0
        assert "changed on GitHub in the meantime" in done.stderr
        assert OWN_BRANCH not in world.on_github()

    def test_a_private_file_is_found_although_a_later_commit_deletes_it(
        self, world: World
    ) -> None:
        world.commit(".env", "KEY=12345")
        world.code.git("rm", "--quiet", ".env")
        world.code.git("commit", "--quiet", "--message", "Remove it")
        assert "private files or copies of them: .env." in world.git(*PUSH).stderr
        assert OWN_BRANCH not in world.on_github()

    def test_a_repository_that_github_says_nothing_about_counts_as_public(
        self, world: World
    ) -> None:
        world.api.answers.clear()
        world.commit("a.txt")
        done = world.git(*PUSH)
        assert "Nothing was pushed yet" in done.stderr


def test_the_agent_proposes_what_it_pushed(world: World) -> None:
    world.become(private=True)
    world.commit("a.txt")
    assert world.git(*PUSH).returncode == 0
    opened = {"number": 7, "html_url": "https://github.com/me/app/pull/7"}
    world.api.answers["POST", "/repos/me/app/pulls"] = opened
    details: dict[str, object] = {"branch": "agent/fix", "title": "Fix", "text": "Why"}
    worked, text = world.use("open_pull_request", details)
    assert worked, text
    assert json.loads(text)["address"] == opened["html_url"]
    (written,) = world.api.written()
    assert written.path == "/repos/me/app/pulls"
    assert as_object(written.content)["draft"] is True


def test_the_agent_hears_why_not(world: World) -> None:
    details: dict[str, object] = {"branch": "main", "title": "Fix", "text": "Why"}
    worked, text = world.use("open_pull_request", details)
    assert not worked
    assert text == "main is not yours. Your branches start with agent/."
    other = world.use("list_pull_requests", {"repository": "me/other"})
    assert other == (False, "This project doesn't use me/other. It has: me/app.")


def test_a_new_clone_starts_on_the_main_branch(world: World) -> None:
    def branch_of_clone(folder: str) -> str:
        done = world.git("clone", "--quiet", APP, str(world.root / folder))
        assert done.stderr == ""
        clone = Repository(world.root / folder)
        return clone.git("symbolic-ref", "--short", "HEAD").strip()

    assert branch_of_clone("first") == "main"
    github = Repository(world.github)
    github.git("branch", "--move", "main", "develop")
    assert branch_of_clone("second") == "develop"


def test_git_says_so_if_the_gatekeeper_is_not_there(world: World) -> None:
    world.socket.unlink()
    done = world.git("fetch", "origin")
    assert done.returncode != 0
    assert "The gatekeeper can't be reached" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_project_that_hangs_up_early_leaves_a_short_message(world: World) -> None:
    project, gate = socket.socketpair()
    with gate:
        with project:
            project.sendall(b'{"do": "git-upload-pack", "repository": "me/other"}\n')
        done = subprocess.run(
            [world.program, "gate", world.root / "settings.json"],
            stdin=gate.fileno(),
            stdout=gate.fileno(),
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    assert done.stderr == "This project doesn't use me/other. It has: me/app.\n"


def test_another_repository_is_out_of_reach(world: World) -> None:
    other = world.git("ls-remote", "sleipnr::me/other:.git")
    assert "This project doesn't use me/other" in other.stderr
    outside = world.git("ls-remote", "sleipnr::../../github/me/app:.git")
    assert "This project doesn't use" in outside.stderr
