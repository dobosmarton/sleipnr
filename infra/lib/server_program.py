"""Builds the program that runs on a server, from the Go code of this repository."""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Final

from lib.common import INFRA, InfraError

NAME: Final = "sleipnr-server"
ROOT: Final = INFRA.parent
SOURCES: Final = ("go.*", "cmd/**/*.go", "internal/**/*.go")
# Without C, the program needs nothing that a server might have in another version.
TARGET: Final = {"GOOS": "linux", "GOARCH": "arm64", "CGO_ENABLED": "0"}
# The same code gives the same program, whatever the folder is and whatever is committed.
REPRODUCIBLE: Final = ("-trimpath", "-buildvcs=false")
WITHOUT_DEBUG_DATA: Final = "-ldflags=-s -w"


class BuildError(InfraError):
    pass


def fingerprint(root: Path = ROOT) -> str:
    """Changes with the code. It needs no build, so it also works before Go is there."""
    files = (file for pattern in SOURCES for file in sorted(root.glob(pattern)))
    digest = hashlib.sha256()
    for file in files:
        if not file.name.endswith("_test.go"):
            name = str(file.relative_to(root))
            digest.update(f"{name}\0{file.read_text()}\0".encode())
    return digest.hexdigest()


def build(folder: Path) -> Path:
    """Go gets the version that go.mod names by itself, and checks where it comes from."""
    if shutil.which("go") is None:
        raise BuildError("Go is missing on this Mac. Run: brew install go")
    program = folder / NAME
    done = subprocess.run(
        [
            "go",
            "build",
            *REPRODUCIBLE,
            WITHOUT_DEBUG_DATA,
            "-o",
            program,
            f"./cmd/{NAME}",
        ],
        cwd=ROOT,
        env={**os.environ, **TARGET},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise BuildError(f"Go could not build {NAME}:\n{done.stderr.strip()}")
    return program
