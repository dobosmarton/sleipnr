"""Offline tests of the project's side. The rest of it is tested in test_gatekeeper.py."""

import os
import sys

import pytest
from gatekeeper.door import main


class LeftError(Exception):
    """Git took over."""


def test_git_reads_a_repository_that_only_starts_the_same(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def leave(_program: str, command: list[str]) -> None:
        raise LeftError(*command)

    monkeypatch.setattr(os, "execvp", leave)
    monkeypatch.setattr(sys, "argv", ["door", "origin", "me/app:-two.git"])
    with pytest.raises(LeftError) as left:
        main()
    address = "https://github.com/me/app-two.git"
    assert left.value.args == ("git", "remote-https", "origin", address)
