"""Builds the program that runs on a server, from the Go code of this repository."""

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Final

from lib.common import INFRA, InfraError

NAME: Final = "sleipnr-server"
ROOT: Final = INFRA.parent
GO_CODE: Final = ("go.*", "cmd/**/*.go", "infra/*.go", "internal/**/*.go")
# Where the code names other files that become a part of the program.
EMBEDS: Final = re.compile(r"^//go:embed (.+)$", re.MULTILINE)
# Without C, the program needs nothing that a server might have in another version.
TARGET: Final = {"GOOS": "linux", "GOARCH": "arm64", "CGO_ENABLED": "0"}
# The same code gives the same program, whatever the folder is and whatever is committed.
REPRODUCIBLE: Final = ("-trimpath", "-buildvcs=false")
WITHOUT_DEBUG_DATA: Final = "-ldflags=-s -w"


class BuildError(InfraError):
    pass


def sources(root: Path = ROOT) -> list[Path]:
    """Everything that the program is made of: Go code, and the files that it embeds."""
    code = {
        file
        for pattern in GO_CODE
        for file in root.glob(pattern)
        if not file.name.endswith("_test.go")
    }
    embedded = {
        file
        for source in code
        for names in EMBEDS.findall(source.read_text())
        for name in names.split()
        for file in files_in(source.parent / name)
    }
    return sorted(code | embedded)


def files_in(place: Path) -> list[Path]:
    """Go leaves out the hidden ones in a folder, such as those that macOS makes."""
    if not place.is_dir():
        return [place]
    return [file for file in place.rglob("[!._]*") if file.is_file()]


def fingerprint(root: Path = ROOT) -> str:
    """Changes with the code. It needs no build, so it also works before Go is there."""
    digest = hashlib.sha256()
    for file in sources(root):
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
