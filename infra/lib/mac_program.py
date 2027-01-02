"""Runs the program for this Mac, cmd/sleipnr. Its code is in internal/mac."""

import subprocess
from threading import Lock
from typing import Final

from pydantic import BaseModel, ConfigDict

from lib.common import InfraError, parse
from lib.go_programs import MAC_PROGRAM, ROOT

# Git ignores it. The background programs run from there.
PROGRAMS: Final = ROOT / "build"
# Checks run at the same time, and two builds would be in each other's way.
ONE_BUILD_AT_A_TIME: Final = Lock()


class MacProgramError(InfraError):
    pass


class Answer[T](BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    answer: T


def run(*words: str) -> subprocess.CompletedProcess[str]:
    with ONE_BUILD_AT_A_TIME:
        program = MAC_PROGRAM.build(PROGRAMS)
    return subprocess.run(
        [program, *words],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )


def check(done: subprocess.CompletedProcess[str]) -> None:
    if done.returncode != 0:
        reason = done.stderr.strip() or f"{MAC_PROGRAM.name} broke off."
        raise MacProgramError(reason)


def do(*words: str) -> None:
    check(run(*words))


def ask[T](kind: type[Answer[T]], *words: str) -> T:
    done = run(*words)
    check(done)
    return parse(kind, done.stdout).answer
