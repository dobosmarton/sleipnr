"""Offline tests of the server's side: what it refuses, whatever this Mac asks for."""

import io
import json
import subprocess
from pathlib import Path

import pytest
from exchange import Exchange, RequestError, hide_from_git
from fakes import Repository
from lib import shared_folder
from lib.frames import receive_line

LIST = {"app": {"to_server": [".env"], "both_ways": ["notes"]}}


@pytest.fixture
def exchange(tmp_path: Path) -> Exchange:
    Repository.create(tmp_path / "work/app").write("notes/a.md", "a")
    (tmp_path / "work/app/.env").write_text("secret")
    (tmp_path / ".bashrc").write_text("start")
    (tmp_path / "list.json").write_text(json.dumps(LIST))
    return Exchange(tmp_path / "work", tmp_path / "list.json")


def ask(exchange: Exchange, request: dict[str, object], contents: bytes = b"") -> str:
    """Everything that it answers after the greeting."""
    answers = io.BytesIO()
    exchange.serve(io.BytesIO(json.dumps(request).encode() + b"\n" + contents), answers)
    answers.seek(0)
    receive_line(answers)
    return answers.read().decode()


def test_a_shared_file_can_be_read(exchange: Exchange) -> None:
    answer = ask(exchange, {"do": "get", "folder": "app", "name": "notes/a.md"})
    assert answer.endswith("\na")


@pytest.mark.parametrize("what", ["get", "put", "delete"])
@pytest.mark.parametrize(
    ("folder", "name"),
    [
        ("app", "kept.txt"),
        ("app", ".git/config"),
        ("app", "../../.bashrc"),
        ("app", "notes/../../../.bashrc"),
        ("app", "/etc/hosts"),
        ("../work/app", "notes/a.md"),
        ("other", "notes/a.md"),
    ],
)
def test_everything_else_is_refused(
    exchange: Exchange, tmp_path: Path, what: str, folder: str, name: str
) -> None:
    request = {"do": what, "folder": folder, "name": name, "size": 0, "modified": 0}
    with pytest.raises(RequestError):
        ask(exchange, request)
    assert (tmp_path / ".bashrc").read_text() == "start"


@pytest.mark.parametrize("what", ["get", "put", "delete"])
@pytest.mark.parametrize(
    "name", ["../.bashrc", "/etc/hosts", ".", "", ".env", "a/../../.bashrc", "a/.x"]
)
def test_a_whole_folder_ends_where_it_ends(
    tmp_path: Path, what: str, name: str
) -> None:
    (tmp_path / ".bashrc").write_text("start")
    shared = {"data": {"to_server": [], "both_ways": ["."]}}
    (tmp_path / "list.json").write_text(json.dumps(shared))
    exchange = Exchange(tmp_path, tmp_path / "list.json")
    ask(exchange, {"do": "look"})
    request = {"do": what, "folder": "data", "name": name, "size": 0, "modified": 0}
    with pytest.raises(RequestError):
        ask(exchange, request)
    assert (tmp_path / ".bashrc").read_text() == "start"


def test_a_key_can_not_be_read(exchange: Exchange) -> None:
    with pytest.raises(RequestError, match="only to the server"):
        ask(exchange, {"do": "get", "folder": "app", "name": ".env"})


@pytest.mark.parametrize(("name", "most"), [(".env", 9), ("notes/a.md", 5)])
def test_what_only_goes_there_can_be_larger(
    exchange: Exchange, monkeypatch: pytest.MonkeyPatch, name: str, most: int
) -> None:
    monkeypatch.setattr(shared_folder, "MAX_FILE_BYTES", 5)
    monkeypatch.setattr(shared_folder, "MAX_ONE_WAY_BYTES", 9)
    put = {"do": "put", "folder": "app", "name": name, "modified": 0, "expected": "no"}
    assert "done" in ask(exchange, {**put, "size": most}, b"x" * most)
    with pytest.raises(RequestError, match="not allowed"):
        ask(exchange, {**put, "size": most + 1}, b"x" * (most + 1))


def test_without_a_list_nothing_is_shared(tmp_path: Path) -> None:
    exchange = Exchange(tmp_path, tmp_path / "none.json")
    assert json.loads(ask(exchange, {"do": "look"})) == {"folders": {}}


@pytest.mark.parametrize("name", ["a b*.md", "[x].md", "what?.md", "back\\slash", "#a"])
def test_git_ignores_exactly_this_file(tmp_path: Path, name: str) -> None:
    app = Repository.create(tmp_path / "app")
    app.write(name, "")
    for _ in range(2):
        hide_from_git(app.folder, [name])
    rules = (app.folder / ".git/info/exclude").read_text()
    assert rules.count("\n/") == 1
    found = subprocess.run(["git", "-C", app.folder, "check-ignore", "-q", name])
    assert found.returncode == 0
    app.write("another.md", "")
    assert app.git("status", "--porcelain") == "?? another.md"
