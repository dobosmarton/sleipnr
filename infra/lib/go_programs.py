"""Builds the programs of this repository from their Go code: one for a server, one for this Mac."""

import hashlib
import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from lib.common import INFRA, InfraError

ROOT: Final = INFRA.parent
# Where the code names other files that become a part of the program.
EMBEDS: Final = re.compile(r"^//go:embed (.+)$", re.MULTILINE)
# The same code gives the same program, whatever the folder is and whatever is committed.
REPRODUCIBLE: Final = ("-trimpath", "-buildvcs=false")
WITHOUT_DEBUG_DATA: Final = "-ldflags=-s -w"


class BuildError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class GoProgram:
    name: str
    # All code that could be a part of it, as patterns from the root of this repository.
    code: tuple[str, ...]
    # Which kind of computer it is for. Without C, it needs nothing that this computer
    # might have in another version.
    target: Mapping[str, str]
    # A folder that the patterns find too, but that is only for another program.
    without: str | None = None

    def sources(self, root: Path = ROOT) -> list[Path]:
        """Everything that it is made of: Go code, and the files that this embeds."""
        code = {
            file
            for pattern in self.code
            for file in root.glob(pattern)
            if not file.name.endswith("_test.go") and not self._leaves_out(root, file)
        }
        embedded = {
            file
            for source in code
            for names in EMBEDS.findall(source.read_text())
            for name in names.split()
            for file in files_in(source.parent / name)
        }
        return sorted(code | embedded)

    def _leaves_out(self, root: Path, file: Path) -> bool:
        return self.without is not None and file.is_relative_to(root / self.without)

    def fingerprint(self, root: Path = ROOT) -> str:
        """Changes with the code. It needs no build, so it also works before Go is there."""
        digest = hashlib.sha256()
        for file in self.sources(root):
            name = str(file.relative_to(root))
            digest.update(f"{name}\0{file.read_text()}\0".encode())
        return digest.hexdigest()

    def build(self, folder: Path) -> Path:
        """Go gets the version that go.mod names by itself, and checks where it comes from.

        If the folder has the newest program already, Go leaves it as it is. Otherwise it
        puts the new one in its place, and one that runs goes on with the old code.
        """
        if shutil.which("go") is None:
            raise BuildError("Go is missing on this Mac. Run: brew install go")
        program = folder / self.name
        done = subprocess.run(
            [
                "go",
                "build",
                *REPRODUCIBLE,
                WITHOUT_DEBUG_DATA,
                "-o",
                program,
                f"./cmd/{self.name}",
            ],
            cwd=ROOT,
            env={**os.environ, **self.target},
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            raise BuildError(f"Go could not build {self.name}:\n{done.stderr.strip()}")
        return program


def files_in(place: Path) -> list[Path]:
    """Go leaves out the hidden ones in a folder, such as those that macOS makes."""
    if not place.is_dir():
        return [place]
    return [file for file in place.rglob("[!._]*") if file.is_file()]


SERVER_PROGRAM: Final = GoProgram(
    name="sleipnr-server",
    code=("go.*", "cmd/sleipnr-server/*.go", "infra/*.go", "internal/**/*.go"),
    target={"GOOS": "linux", "GOARCH": "arm64", "CGO_ENABLED": "0"},
    # A change there must not look as if the server needed another setup.
    without="internal/mac",
)
MAC_PROGRAM: Final = GoProgram(
    name="sleipnr",
    code=(
        "go.*",
        "cmd/sleipnr/*.go",
        "internal/mac/**/*.go",
        "internal/sharing/*.go",
        "internal/wire/*.go",
    ),
    target={"CGO_ENABLED": "0"},
)
