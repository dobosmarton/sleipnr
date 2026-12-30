"""Offline tests of the way from this Mac to a project: pack it, then run unpack.sh."""

import os
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Protocol

import pytest
from fakes import CLIENT, INFRA, Repository
from lib.parcel import pack
from lib.server_config import GitHubAccount, Source

UNPACK = INFRA / "scripts/unpack.sh"


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    return Repository.create(tmp_path / "mac/app")


class Send(Protocol):
    def __call__(
        self, source: Source, account: GitHubAccount | None = None
    ) -> Repository: ...


@pytest.fixture
def send(tmp_path: Path) -> Send:
    """Everything but the network. The home of the project is a folder here."""

    def through(source: Source, account: GitHubAccount | None = None) -> Repository:
        with tempfile.TemporaryFile() as parcel:
            label = pack(source, account, parcel)
            parcel.seek(0)
            subprocess.run(
                ["bash", UNPACK, *label.arguments()],
                stdin=parcel,
                check=True,
                env={**os.environ, "HOME": str(tmp_path / "server")},
            )
        return Repository(tmp_path / "server/work" / label.name)

    return through


def test_work_that_is_not_committed_arrives_as_it_was(
    app: Repository, send: Send
) -> None:
    app.write("gone.txt", "")
    app.commit()
    app.write("kept.txt", "two")
    app.write("new.txt", "new")
    (app.folder / "gone.txt").unlink()
    (app.folder / "link").symlink_to("kept.txt")
    arrived = send(Source(place=str(app.folder)))
    status = arrived.git("status", "--porcelain")
    assert status == app.git("status", "--porcelain")
    assert "gone.txt" in status and "new.txt" in status
    assert (arrived.folder / "link").readlink() == Path("kept.txt")
    assert arrived.git("log", "--oneline") == app.git("log", "--oneline")


def test_ignored_files_stay_here_because_the_sync_brings_them(
    app: Repository, send: Send
) -> None:
    app.write(".env", "secret")
    app.write("limited.sleipnr", "secret that Git does not ignore")
    app.write("data/table", "1")
    arrived = send(Source(place=str(app.folder), private_files=[".env", "data"]))
    there = {path.name for path in arrived.folder.iterdir()}
    assert there == {".git", ".gitignore", "kept.txt"}


def test_a_repository_knows_what_was_pushed(
    app: Repository, send: Send, tmp_path: Path
) -> None:
    hub = tmp_path / "hub.git"
    app.git("clone", "--quiet", "--bare", str(app.folder), str(hub))
    app.git("remote", "add", "origin", str(hub))
    app.git("fetch", "--quiet")
    app.git("branch", "--quiet", "--set-upstream-to", "origin/main")
    app.git("tag", "v1")
    app.git("branch", "idea")
    app.git("commit", "--quiet", "--allow-empty", "--message", "Not pushed")
    arrived = send(Source(place=str(app.folder)))
    assert "[ahead 1]" in arrived.git("status", "--short", "--branch")
    # Git keeps origin/HEAD as a pointer, which a bundle would turn into a branch.
    without_head = "--exclude=refs/remotes/origin/HEAD"
    refs = ("for-each-ref", "--format=%(refname) %(objectname)", without_head)
    assert arrived.git(*refs) == app.git(*refs)
    assert arrived.git("remote", "get-url", "origin") == str(hub)


def test_settings_of_the_repository_stay_here(app: Repository, send: Send) -> None:
    app.git("remote", "add", "origin", "https://me:secret@example.com/app.git")
    app.git("config", "http.extraHeader", "secret")
    app.write(".git/hooks/pre-commit", "secret")
    arrived = send(Source(place=str(app.folder)))
    config = (arrived.folder / ".git/config").read_text()
    assert "secret" not in config
    assert "https://example.com/app.git" in config
    assert not (arrived.folder / ".git/hooks/pre-commit").exists()
    assert arrived.git("config", "user.email") == "ann@example.com"


def test_an_address_arrives_with_all_its_branches(
    app: Repository, send: Send, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.git("branch", "idea")
    # Git then takes the folder for what the address points to.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{app.folder}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://example.com/me/app")
    arrived = send(Source(place="https://example.com/me/app"))
    assert arrived.git("status", "--porcelain") == ""
    assert (arrived.folder / "kept.txt").read_text() == "one"
    assert arrived.git("switch", "--quiet", "idea") == ""
    assert arrived.git("config", "remote.origin.url") == "https://example.com/me/app"


def test_commits_on_the_server_are_by_the_account_of_the_project(
    app: Repository, send: Send
) -> None:
    arrived = send(Source(place=str(app.folder)), CLIENT)
    author = arrived.git("config", "user.name"), arrived.git("config", "user.email")
    assert author == (CLIENT.name, CLIENT.email)


def test_a_folder_without_git_arrives_whole(send: Send, tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    (notes / "a").mkdir(parents=True)
    (notes / "a/one.txt").write_text("1")
    arrived = send(Source(place=str(notes)))
    assert (arrived.folder / "a/one.txt").read_text() == "1"
    assert not (arrived.folder / ".git").exists()


def test_what_is_already_there_is_never_replaced(
    app: Repository, send: Send, tmp_path: Path
) -> None:
    source = Source(place=str(app.folder))
    send(source).write("kept.txt", "work on the server")
    with pytest.raises(subprocess.CalledProcessError):
        send(source)
    work = tmp_path / "server/work"
    assert (work / "app/kept.txt").read_text() == "work on the server"
    assert [path.name for path in work.iterdir()] == ["app"]


def test_a_delivery_that_broke_off_leaves_nothing(
    app: Repository, tmp_path: Path
) -> None:
    app.write("data/big", "x" * 100_000)
    with tempfile.TemporaryFile() as parcel:
        label = pack(Source(place=str(app.folder)), None, parcel)
        parcel.truncate(parcel.tell() // 2)
        parcel.seek(0)
        done = subprocess.run(
            ["bash", UNPACK, *label.arguments()],
            stdin=parcel,
            stderr=subprocess.DEVNULL,
            check=False,
            env={**os.environ, "HOME": str(tmp_path)},
        )
    assert done.returncode != 0
    assert list((tmp_path / "work").iterdir()) == []


def test_nobody_learns_who_owned_the_files(app: Repository) -> None:
    with tempfile.TemporaryFile() as parcel:
        pack(Source(place=str(app.folder)), None, parcel)
        parcel.seek(0)
        with tarfile.open(fileobj=parcel) as opened:
            assert {(one.uid, one.uname) for one in opened} == {(0, "")}
