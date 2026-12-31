"""Tests of the sync between two folders here, through the real exchange of the server."""

import os
import shutil
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Final

import pytest
from fakes import DEV1, INFRA, only_on_a_mac
from lib import transfer
from lib.comparison import Result, describe
from lib.config_files import ConfigFiles
from lib.file_account import Exchange
from lib.project_sync import ProjectSync, SyncError, shared_list, start_over
from lib.server_config import Source
from lib.shared_folder import MAX_FILE_BYTES, MAX_ONE_WAY_BYTES
from lib.sources import folder_name
from lib.sync_store import SyncStore
from lib.writers import QUIET_SECONDS

SERVE: Final = """
import sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/scripts"]
from exchange import Exchange
Exchange(Path(sys.argv[2]), Path(sys.argv[3])).serve(sys.stdin.buffer, sys.stdout.buffer)
"""
LONG_AGO: Final = 1_700_000_000
SHARED: Final = {
    "private_files": [".env", "keys"],
    "shared_files": ["list.yaml", "notes"],
}


@dataclass(slots=True)
class Side:
    root: Path

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.settle(name)

    def settle(self, name: str) -> None:
        """As if it was written a while ago."""
        os.utime(self.root / name, (LONG_AGO, LONG_AGO))

    def read(self, name: str) -> str | None:
        path = self.root / name
        return path.read_text() if path.exists() else None


@dataclass(slots=True)
class Pair:
    """A folder on "this Mac", one on "the server", and the sync between them."""

    mac: Side
    server: Side
    store: SyncStore
    exchange: Exchange
    project: ProjectSync
    told: list[str] = field(default_factory=list)

    def sync(self) -> Result:
        return self.project.run(self.exchange)["app"]

    def compare(self) -> Result:
        return self.project.compare(self.exchange)["app"]

    def old_versions(self) -> set[tuple[str, str]]:
        """Each with its name and its contents."""
        found = self.store.old_versions.glob("*/**/*")
        return {
            (
                "/".join(path.relative_to(self.store.old_versions).parts[1:]),
                path.read_text(),
            )
            for path in found
            if path.is_file()
        }


def new_server_folder(root: Path) -> None:
    (root / ".git").mkdir(parents=True)


@contextmanager
def real_exchange(folder: Path) -> Generator[Exchange]:
    """The program of the server, on the folder "work" in this one."""
    places = (INFRA, folder / "work", folder / "list.json")
    command = [sys.executable, "-c", SERVE, *map(str, places)]
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as process:
        exchange = Exchange(process)
        exchange.greet()
        yield exchange
        process.kill()


@contextmanager
def connected(folder: Path, source: Source) -> Generator[Pair]:
    """This one source on both sides, with the real exchange between them."""
    config = DEV1.model_copy(update={"sources": {"p1": [source]}})
    files = ConfigFiles("dev1", folder / "private")
    files.save_server(config)
    (folder / "list.json").write_text(shared_list(config, "p1"))
    name = folder_name(source)
    told: list[str] = []
    with real_exchange(folder) as exchange:
        yield Pair(
            mac=Side(Path(source.place)),
            server=Side(folder / "work" / name),
            store=SyncStore(files.shared_folder / "p1" / name),
            exchange=exchange,
            project=ProjectSync(files, "p1", told.append),
            told=told,
        )


@pytest.fixture
def pair(tmp_path: Path) -> Generator[Pair]:
    mac = tmp_path / "mac/app"
    mac.mkdir(parents=True)
    new_server_folder(tmp_path / "work/app")
    source = Source.model_validate({"place": str(mac), **SHARED})
    with connected(tmp_path, source) as pair:
        yield pair


@pytest.fixture
def filled(pair: Pair) -> Pair:
    """Everything is the same on both sides."""
    for name in (".env", "keys/one", "list.yaml", "notes/a.md", "notes/b.md"):
        pair.mac.write(name, f"{name} 1")
    assert pair.sync() == Result(same=5, different=0, refused={})
    return pair


class TestBothWays:
    def test_what_is_only_here_goes_there(self, filled: Pair) -> None:
        assert filled.server.read(".env") == ".env 1"
        assert filled.server.read("notes/a.md") == "notes/a.md 1"
        assert (filled.server.root / "list.yaml").stat().st_mtime == LONG_AGO

    def test_a_change_there_comes_back_and_the_old_version_is_kept(
        self, filled: Pair
    ) -> None:
        filled.server.write("list.yaml", "from the agent")
        filled.server.write("notes/deep/new.md", "a report")
        filled.sync()
        assert filled.mac.read("list.yaml") == "from the agent"
        assert filled.mac.read("notes/deep/new.md") == "a report"
        assert filled.old_versions() == {("list.yaml", "list.yaml 1")}
        assert filled.told == []

    def test_a_change_here_goes_there(self, filled: Pair) -> None:
        filled.mac.write("notes/a.md", "mine")
        filled.sync()
        assert filled.server.read("notes/a.md") == "mine"

    def test_after_a_change_on_both_sides_yours_counts_and_both_are_kept(
        self, filled: Pair
    ) -> None:
        filled.mac.write("list.yaml", "mine")
        filled.server.write("list.yaml", "from the agent")
        filled.sync()
        assert filled.mac.read("list.yaml") == filled.server.read("list.yaml") == "mine"
        assert filled.old_versions() == {("list.yaml", "from the agent")}
        assert "both sides" in filled.told[0]

    def test_a_file_that_is_just_being_written_waits(self, filled: Pair) -> None:
        (filled.server.root / "list.yaml").write_text("half")
        assert filled.sync().different == 1
        assert filled.mac.read("list.yaml") == "list.yaml 1"

    def test_looking_changes_nothing(self, filled: Pair) -> None:
        filled.server.write("list.yaml", "from the agent")
        assert filled.compare() == Result(same=4, different=1, refused={})
        assert filled.mac.read("list.yaml") == "list.yaml 1"

    def test_nothing_else_leaves_this_mac(self, pair: Pair) -> None:
        pair.mac.write("other.txt", "")
        pair.mac.write("notes/.hidden", "")
        pair.mac.write("notes/.DS_Store", "")
        (pair.mac.root / "notes/link.md").symlink_to("/etc/hosts")
        assert pair.sync() == Result(same=0, different=0, refused={})
        assert [path.name for path in pair.server.root.iterdir()] == [".git"]

    def test_git_ignores_them_on_the_server_too(self, filled: Pair) -> None:
        rules = (filled.server.root / ".git/info/exclude").read_text().splitlines()
        assert rules == ["/.env", "/keys", "/list.yaml", "/notes"]


class TestDeleting:
    def test_inside_a_folder_it_counts_on_the_other_side_too(
        self, filled: Pair
    ) -> None:
        (filled.server.root / "notes/a.md").unlink()
        (filled.mac.root / "notes/b.md").unlink()
        filled.sync()
        assert filled.mac.read("notes/a.md") is None
        assert filled.server.read("notes/b.md") is None
        assert filled.old_versions() == {("notes/a.md", "notes/a.md 1")}

    def test_a_change_counts_more_than_a_deletion(self, filled: Pair) -> None:
        (filled.server.root / "notes/a.md").unlink()
        filled.mac.write("notes/a.md", "mine")
        (filled.mac.root / "notes/b.md").unlink()
        filled.server.write("notes/b.md", "from the agent")
        filled.sync()
        assert filled.server.read("notes/a.md") == "mine"
        assert filled.mac.read("notes/b.md") == "from the agent"

    @pytest.mark.parametrize("side", ["mac", "server"])
    def test_what_is_gone_as_a_whole_comes_back(self, filled: Pair, side: str) -> None:
        cleaned: Side = getattr(filled, side)
        shutil.rmtree(cleaned.root / "notes")
        (cleaned.root / "list.yaml").unlink()
        filled.sync()
        assert cleaned.read("notes/a.md") == "notes/a.md 1"
        assert cleaned.read("list.yaml") == "list.yaml 1"

    def test_a_new_server_gets_everything(self, filled: Pair) -> None:
        shutil.rmtree(filled.server.root)
        new_server_folder(filled.server.root)
        (filled.server.root / "notes").mkdir()
        filled.sync()
        assert filled.server.read("notes/a.md") == "notes/a.md 1"
        assert filled.mac.read("notes/a.md") == "notes/a.md 1"

    def test_an_older_disk_brings_nothing_older_back(
        self, filled: Pair, tmp_path: Path
    ) -> None:
        """The folder there is the same one as before, only with yesterday's files."""
        for name in (".env", "list.yaml"):
            filled.mac.write(name, "from today")
        filled.sync()
        for name in (".env", "list.yaml"):
            filled.server.write(name, "from yesterday")
        start_over(ConfigFiles("dev1", tmp_path / "private"), "p1")
        assert filled.sync().different == 0
        for name in (".env", "list.yaml"):
            assert filled.mac.read(name) == filled.server.read(name) == "from today"
        assert ("list.yaml", "from yesterday") in filled.old_versions()

    def test_a_limited_key_stays_limited_after_an_older_disk(
        self, pair: Pair, tmp_path: Path
    ) -> None:
        pair.mac.write(".env", "full")
        pair.mac.write(".env.sleipnr", "limited")
        pair.sync()
        start_over(ConfigFiles("dev1", tmp_path / "private"), "p1")
        (pair.mac.root / ".env.sleipnr").unlink()
        pair.sync()
        assert pair.server.read(".env") == "limited"

    def test_a_folder_that_can_not_be_read_looks_not_deleted(
        self, filled: Pair
    ) -> None:
        folder = filled.mac.root / "notes"
        folder.chmod(0)
        try:
            with pytest.raises(SyncError, match="Permission denied"):
                filled.sync()
        finally:
            folder.chmod(0o700)
        assert filled.server.read("notes/a.md") == "notes/a.md 1"

    def test_a_file_that_got_too_large_looks_not_deleted(self, filled: Pair) -> None:
        with (filled.server.root / "notes/a.md").open("wb") as file:
            file.truncate(MAX_FILE_BYTES + 1)
        filled.server.settle("notes/a.md")
        for _ in range(2):
            result = filled.sync()
            assert result.different == 0
            assert "for its size" in result.refused["notes/a.md"]
        assert filled.mac.read("notes/a.md") == "notes/a.md 1"
        assert len(filled.told) == 1

    @pytest.mark.parametrize("name", ["notes", "list.yaml"])
    def test_what_a_link_replaced_looks_not_deleted(
        self, filled: Pair, tmp_path: Path, name: str
    ) -> None:
        """An agent may only have moved it."""
        moved, place = tmp_path / "moved", filled.server.root / name
        place.rename(moved)
        place.symlink_to(moved)
        filled.mac.write(".env", "new")
        for _ in range(2):
            result = filled.sync()
            assert (result.different, result.refused) == (
                0,
                {name: "it is a link on the server"},
            )
        for one in ("notes/a.md", "notes/b.md", "list.yaml"):
            assert filled.mac.read(one) == f"{one} 1"
        assert filled.server.read(".env") == "new"
        news = f"app: {name} isn't synced: it is a link on the server."
        assert filled.told == [news]

    def test_after_the_link_it_goes_on_as_before(
        self, filled: Pair, tmp_path: Path
    ) -> None:
        moved, place = tmp_path / "moved", filled.server.root / "notes"
        place.rename(moved)
        place.symlink_to(moved)
        filled.sync()
        place.unlink()
        moved.rename(place)
        filled.server.write("notes/a.md", "from the agent")
        filled.sync()
        assert filled.mac.read("notes/a.md") == "from the agent"

    def test_a_link_on_this_mac_deletes_nothing_there(
        self, filled: Pair, tmp_path: Path
    ) -> None:
        moved, place = tmp_path / "moved", filled.mac.root / "notes"
        place.rename(moved)
        place.symlink_to(moved)
        assert filled.sync().refused == {"notes": "it is a link on this Mac"}
        assert filled.server.read("notes/a.md") == "notes/a.md 1"

    def test_without_the_folder_on_this_mac_nothing_happens(self, filled: Pair) -> None:
        filled.mac.root.rename(filled.mac.root.with_name("moved"))
        with pytest.raises(SyncError, match="isn't on this Mac"):
            filled.sync()
        assert filled.server.read("list.yaml") == "list.yaml 1"


class TestKeys:
    def test_they_never_come_back(self, filled: Pair) -> None:
        filled.server.write(".env", "changed")
        filled.server.write("keys/two", "new")
        filled.sync()
        assert filled.mac.read(".env") == filled.server.read(".env") == ".env 1"
        assert filled.mac.read("keys/two") is None
        assert "Your version replaced it" in filled.told[0]

    def test_one_that_is_gone_here_stays_there(self, filled: Pair) -> None:
        (filled.mac.root / ".env").unlink()
        filled.sync()
        assert filled.mac.read(".env") is None
        assert filled.server.read(".env") == ".env 1"

    def test_the_server_can_get_one_of_its_own(self, filled: Pair) -> None:
        filled.mac.write(".env.sleipnr", "limited")
        filled.sync()
        assert filled.server.read(".env") == "limited"
        assert filled.mac.read(".env") == ".env 1"
        assert filled.server.read(".env.sleipnr") is None

    def test_a_limited_one_that_is_gone_never_brings_the_full_one(
        self, filled: Pair
    ) -> None:
        filled.mac.write(".env.sleipnr", "limited")
        filled.sync()
        (filled.mac.root / ".env.sleipnr").unlink()
        filled.mac.write(".env", "full and new")
        for _ in range(2):
            assert "is gone" in filled.sync().refused[".env"]
        assert filled.server.read(".env") == "limited"
        assert len(filled.told) == 1
        filled.store.allow_full_keys()
        filled.sync()
        assert filled.server.read(".env") == "full and new"

    def test_a_link_to_a_limited_one_does_not_count_as_none(self, pair: Pair) -> None:
        pair.mac.write(".env", "full")
        pair.mac.write("limited", "limited")
        (pair.mac.root / ".env.sleipnr").symlink_to("limited")
        assert "is a link" in pair.sync().refused[".env"]
        assert "is a link" in pair.compare().refused[".env"]
        assert pair.server.read(".env") is None


class TestCopies:
    """Data that a program on this Mac keeps up to date, such as a database."""

    @pytest.fixture
    def copies(self, tmp_path: Path) -> Generator[Pair]:
        mac = Side(tmp_path / "mac/app")
        mac.write("base.db", "monday")
        mac.write("tables/a", "a 1")
        mac.write("tables/b", "b 1")
        new_server_folder(tmp_path / "work/app")
        copied = ["base.db", "tables"]
        with connected(
            tmp_path, Source(place=str(mac.root), copied_files=copied)
        ) as pair:
            assert pair.sync() == Result(same=3, different=0, refused={})
            yield pair

    def test_an_agent_can_work_with_it_until_the_next_version(
        self, copies: Pair
    ) -> None:
        copies.server.write("base.db", "from the agent")
        for _ in range(2):
            assert copies.sync().different == 0
            assert copies.compare().different == 0
            assert copies.server.read("base.db") == "from the agent"
        copies.mac.write("base.db", "tuesday")
        copies.sync()
        assert copies.server.read("base.db") == "tuesday"
        assert copies.mac.read("base.db") == "tuesday"
        news = "app: base.db changed on the server. Your version replaced it."
        assert copies.told == [news]

    def test_it_never_comes_back(self, copies: Pair) -> None:
        copies.server.write("tables/new", "from the agent")
        copies.server.write("tables/a", "from the agent")
        copies.sync()
        assert copies.mac.read("tables/new") is None
        assert copies.mac.read("tables/a") == "a 1"

    def test_what_is_gone_there_is_sent_again(self, copies: Pair) -> None:
        (copies.server.root / "base.db").unlink()
        (copies.server.root / "tables/a").unlink()
        copies.sync()
        assert copies.server.read("base.db") == "monday"
        assert copies.server.read("tables/a") == "a 1"

    @only_on_a_mac
    def test_it_waits_until_the_program_has_finished(self, copies: Pair) -> None:
        path = copies.mac.root / "base.db"
        path.write_text("half of tuesday")
        a_while_ago = time() - QUIET_SECONDS - 10
        os.utime(path, (a_while_ago, a_while_ago))
        with path.open("ab"):
            result = copies.sync()
            assert (result.different, result.busy) == (0, ("base.db",))
            assert "base.db follows when no program here" in describe(result)
            assert copies.server.read("base.db") == "monday"
        assert copies.sync().busy == ()
        assert copies.server.read("base.db") == "half of tuesday"
        assert copies.told == []

    def test_a_folder_changes_as_a_whole(self, copies: Pair) -> None:
        copies.mac.write("tables/a", "a 2")
        (copies.mac.root / "tables/b").write_text("half of b 2")
        assert copies.sync().busy == ("tables",)
        assert copies.server.read("tables/a") == "a 1"
        copies.mac.write("tables/b", "b 2")
        copies.sync()
        assert copies.server.read("tables/a") == "a 2"
        assert copies.server.read("tables/b") == "b 2"

    @pytest.mark.parametrize(
        ("size", "arrives"),
        [(MAX_FILE_BYTES + 100, True), (MAX_ONE_WAY_BYTES + 1, False)],
    )
    def test_it_can_be_larger_than_what_comes_back(
        self, copies: Pair, size: int, arrives: bool
    ) -> None:
        with (copies.mac.root / "base.db").open("wb") as file:
            file.truncate(size)
        copies.mac.settle("base.db")
        result = copies.sync()
        assert ("base.db" not in result.refused) is arrives
        there = (copies.server.root / "base.db").stat().st_size
        assert (there == size) is arrives


class TestWhatAnAgentMightTry:
    @pytest.mark.parametrize(
        ("name", "text", "reason"),
        [
            ("notes/run.md", "#!/bin/sh\n", "program"),
            ("notes/run.sh", "echo", "kind of file"),
            ("notes/Makefile", "all:", "kind of file"),
        ],
    )
    def test_it_stays_on_the_server(
        self, filled: Pair, name: str, text: str, reason: str
    ) -> None:
        filled.server.write(name, text)
        filled.sync()
        result = filled.sync()
        assert reason in result.refused[name]
        assert result.different == 0
        assert (filled.mac.root / "notes").exists()
        assert name not in {
            str(path.relative_to(filled.mac.root))
            for path in filled.mac.root.rglob("*")
        }
        assert len(filled.told) == 1

    @pytest.mark.parametrize(
        "name", ["notes/.git/hooks/pre-commit", "notes/.x", "a.txt"]
    )
    def test_hidden_and_other_files_are_not_even_considered(
        self, filled: Pair, name: str
    ) -> None:
        filled.server.write(name, "echo")
        assert filled.sync() == Result(same=5, different=0, refused={})
        assert filled.mac.read(name) is None

    def test_a_link_is_not_followed(self, filled: Pair) -> None:
        secret = filled.server.root.parent / "secret.md"
        secret.write_text("secret")
        (filled.server.root / "notes/link.md").symlink_to(secret)
        filled.sync()
        assert filled.mac.read("notes/link.md") is None

    def test_one_sync_can_not_fill_the_disk(
        self, filled: Pair, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(transfer, "MAX_BYTES_HERE", 2_000)
        for number in range(20):
            filled.server.write(f"notes/{number}.md", "x" * 1_000)
        assert "too much space" in filled.sync().refused["notes/9.md"]
        arrived = sum(path.stat().st_size for path in filled.mac.root.rglob("*.md"))
        assert arrived <= 3_000 + len("notes/a.md 1") * 2

    def test_nothing_that_arrives_can_be_started(self, filled: Pair) -> None:
        filled.server.write("notes/new.md", "")
        (filled.server.root / "notes/new.md").chmod(0o777)
        filled.sync()
        assert (filled.mac.root / "notes/new.md").stat().st_mode & 0o777 == 0o600


class TestSeveralRepositoriesInOneProject:
    def test_each_gets_only_its_own_keys(self, tmp_path: Path) -> None:
        sources = []
        for name in ("one", "two", "three"):
            mac = Side(tmp_path / "mac" / name)
            mac.root.mkdir(parents=True)
            new_server_folder(tmp_path / "work" / name)
            if name != "three":
                mac.write(".env", f"key of {name}")
            keys = [] if name == "three" else [".env"]
            sources.append(Source(place=str(mac.root), private_files=keys))
        config = DEV1.model_copy(update={"sources": {"p1": sources}})
        files = ConfigFiles("dev1", tmp_path / "private")
        files.save_server(config)
        (tmp_path / "list.json").write_text(shared_list(config, "p1"))
        with real_exchange(tmp_path) as exchange:
            ProjectSync(files, "p1", print).run(exchange)
        work = tmp_path / "work"
        assert (work / "one/.env").read_text() == "key of one"
        assert (work / "two/.env").read_text() == "key of two"
        found = {str(path.relative_to(work)) for path in work.rglob(".env")}
        assert found == {"one/.env", "two/.env"}

    def test_only_the_named_file_leaves_a_folder_that_is_no_project(
        self, tmp_path: Path
    ) -> None:
        keys = Side(tmp_path / "my keys")
        keys.root.mkdir()
        keys.write(".env", "key of app")
        keys.write("other.env", "not for app")
        new_server_folder(tmp_path / "work" / "app")
        source = Source(
            place="https://example.com/me/app.git",
            folder=str(keys.root),
            private_files=[".env"],
        )
        config = DEV1.model_copy(update={"sources": {"p1": [source]}})
        files = ConfigFiles("dev1", tmp_path / "private")
        files.save_server(config)
        (tmp_path / "list.json").write_text(shared_list(config, "p1"))
        with real_exchange(tmp_path) as exchange:
            ProjectSync(files, "p1", print).run(exchange)
        assert (tmp_path / "work/app/.env").read_text() == "key of app"
        assert not list((tmp_path / "work").rglob("other.env"))


class TestWholeFolder:
    """Next to the code, for data that isn't inside a repository there."""

    @pytest.fixture
    def data(self, tmp_path: Path) -> Generator[Pair]:
        mac = Side(tmp_path / "mac/data")
        mac.write("list.yaml", "list 1")
        mac.write("notes/a.yaml", "a 1")
        mac.write(".git/config", "")
        mac.write(".env", "key")
        source = Source(place=str(mac.root), shared_files=["."])
        with connected(tmp_path, source) as pair:
            assert self.sync(pair) == Result(same=2, different=0, refused={})
            yield pair

    def sync(self, data: Pair) -> Result:
        return data.project.run(data.exchange)["data"]

    def test_it_arrives_without_its_hidden_files(self, data: Pair) -> None:
        assert data.server.read("list.yaml") == "list 1"
        assert data.server.read("notes/a.yaml") == "a 1"
        assert data.server.read(".env") is None
        assert not (data.server.root / ".git").exists()

    def test_changes_new_files_and_deletions_come_back(self, data: Pair) -> None:
        data.server.write("list.yaml", "from the agent")
        data.server.write("new/b.yaml", "b")
        (data.server.root / "notes/a.yaml").unlink()
        self.sync(data)
        assert data.mac.read("list.yaml") == "from the agent"
        assert data.mac.read("new/b.yaml") == "b"
        assert data.mac.read("notes/a.yaml") is None
        assert data.old_versions() == {("list.yaml", "list 1"), ("notes/a.yaml", "a 1")}

    def test_nothing_comes_back_that_could_run_or_configure(self, data: Pair) -> None:
        for name in ("start.sh", ".git/hooks/pre-commit", ".envrc", "notes/.x.yaml"):
            data.server.write(name, "from the agent")
        data.server.write("bad.yaml", "#!/bin/sh")
        assert {*self.sync(data).refused} == {"start.sh", "bad.yaml"}
        here = {path.name for path in data.mac.root.rglob("*") if path.is_file()}
        assert here == {"list.yaml", "a.yaml", "config", ".env"}

    def test_a_folder_that_is_gone_there_comes_back(self, data: Pair) -> None:
        shutil.rmtree(data.server.root)
        self.sync(data)
        assert (
            data.server.read("notes/a.yaml") == data.mac.read("notes/a.yaml") == "a 1"
        )

    def test_a_link_there_deletes_nothing_here(
        self, data: Pair, tmp_path: Path
    ) -> None:
        data.server.root.rename(tmp_path / "moved")
        data.server.root.symlink_to(tmp_path / "moved")
        refused = {"the whole folder": "it is a link on the server"}
        assert self.sync(data).refused == refused
        assert data.mac.read("list.yaml") == "list 1"
        assert data.mac.read("notes/a.yaml") == "a 1"

    def test_a_repository_that_an_agent_makes_there_stays_there(
        self, data: Pair
    ) -> None:
        data.server.write(".git/config", "from the agent")
        (data.server.root / "notes/a.yaml").unlink()
        assert self.sync(data) == Result(same=1, different=0, refused={})
        assert data.mac.read(".git/config") == ""

    @pytest.mark.parametrize("side", ["mac", "server"])
    def test_a_name_that_is_not_allowed_does_not_block_the_rest(
        self, data: Pair, side: str
    ) -> None:
        where = data.mac if side == "mac" else data.server
        where.write("two\nlines.yaml", "")
        where.write("list.yaml", "new")
        result = self.sync(data)
        assert (result.same, result.different) == (2, 0)
        assert len(result.refused) == 1
