"""Offline tests of what may come from a project to this Mac."""

import pytest
from lib.incoming import is_program, problem_with_name
from lib.shared_folder import Shared

SHARED = Shared(to_server=(".env",), both_ways=("list", "notes"))
KNOWN = ["notes/a.md", "notes/Ä.md", "notes/data.json"]


@pytest.mark.parametrize(
    "name", ["list", "notes/a.md", "notes/new.md", "notes/deep/er/new.JSON"]
)
def test_data_like_what_is_here_may_come(name: str) -> None:
    assert problem_with_name(name, SHARED, KNOWN) is None


@pytest.mark.parametrize(
    ("name", "problem"),
    [
        (".env", "direction"),
        ("other", "direction"),
        ("notes", "file and a folder"),
        ("notes/a.md/b.md", "file and a folder"),
        ("notes/../../.zshrc", "direction"),
        ("/etc/hosts", "direction"),
        ("notes//a.md", "direction"),
        ("notes/a\n.md", "direction"),
        ("notes/\u202egpj.md", "direction"),  # turns the rest of the name around
        ("notes/.vscode/tasks.json", "direction"),
        ("notes/A.md", "another one"),
        ("notes/A\u0308.md", "another one"),
        ("notes/run.command", "kind of file"),
        ("notes/Makefile", "kind of file"),
        ("notes/a.md.app/Contents/run", "kind of file"),
    ],
)
def test_anything_else_stays_there(name: str, problem: str) -> None:
    assert problem in (problem_with_name(name, SHARED, KNOWN) or "")


def test_an_empty_folder_takes_nothing_new() -> None:
    assert problem_with_name("notes/a.md", SHARED, ["list"]) is not None


@pytest.mark.parametrize(
    "contents", [b"#!/bin/sh", b"\x7fELF\x02", b"\xcf\xfa\xed\xfe"]
)
def test_programs_are_recognized(contents: bytes) -> None:
    assert is_program(contents)


def test_text_is_no_program() -> None:
    assert not is_program(b"# Notes")
