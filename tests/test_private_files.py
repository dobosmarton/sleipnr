"""Offline tests of how private files are found in a push."""

import hashlib
from pathlib import Path

import pytest
from gatekeeper.mirror import NewFile
from gatekeeper.private_files import copies_among, private_among
from lib.shared_folder import Shared

SHARED = {"app": Shared(to_server=(".env", "keys"), both_ways=())}


def pushed(contents: bytes, path: str = "copy.txt", kind: str = "sha1") -> NewFile:
    text = f"blob {len(contents)}\0".encode() + contents
    return NewFile(hashlib.new(kind, text).hexdigest(), len(contents), path)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    (tmp_path / "app/keys").mkdir(parents=True)
    (tmp_path / "app/.env").write_bytes(b"KEY=1")
    (tmp_path / "app/keys/one").write_bytes(b"first")
    (tmp_path / "app/public.txt").write_bytes(b"known")
    return tmp_path


def test_by_name_also_in_a_folder() -> None:
    paths = [".env", "keys/one", "keys.txt", "app/.env", ".env.example"]
    assert private_among(paths, SHARED["app"]) == {".env", "keys/one"}


@pytest.mark.parametrize("kind", ["sha1", "sha256"])
def test_by_contents(work: Path, kind: str) -> None:
    new = [pushed(b"KEY=1", "a", kind), pushed(b"first", "b", kind)]
    assert copies_among(new, work, SHARED) == {"a", "b"}


def test_other_files_of_the_project_are_not_private(work: Path) -> None:
    assert copies_among([pushed(b"known"), pushed(b"KEY=2")], work, SHARED) == set()


def test_an_empty_file_says_nothing(work: Path) -> None:
    (work / "app/keys/empty").touch()
    assert copies_among([pushed(b"")], work, SHARED) == set()


def test_a_link_leads_nowhere(work: Path) -> None:
    (work / "app/keys/link").symlink_to(work / "app/public.txt")
    assert copies_among([pushed(b"known")], work, SHARED) == set()


def test_a_shared_file_that_does_not_exist_yet_is_fine(tmp_path: Path) -> None:
    assert copies_among([pushed(b"x")], tmp_path, SHARED) == set()


def test_a_folder_that_can_not_be_read_stops_the_push(work: Path) -> None:
    (work / "app/keys").chmod(0)
    try:
        with pytest.raises(PermissionError):
            copies_among([pushed(b"x")], work, SHARED)
    finally:
        (work / "app/keys").chmod(0o755)
