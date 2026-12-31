"""Offline tests of the project's side. The rest of it is tested in test_gatekeeper.py."""

import os
import subprocess
from pathlib import Path

from fakes import INFRA, GatePrograms


def test_git_reads_a_repository_that_only_starts_the_same(
    tmp_path: Path, programs: GatePrograms
) -> None:
    git = tmp_path / "git"
    git.write_text('#!/bin/sh\necho "$@"\n')
    git.chmod(0o755)
    done = subprocess.run(
        [*programs.door, "origin", "me/app:-two.git"],
        cwd=INFRA,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "remote-https origin https://github.com/me/app-two.git\n"
