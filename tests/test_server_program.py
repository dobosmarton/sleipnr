"""Offline tests of the build. It is the real one, for the kind of computer a server is."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Final

import pytest
from lib import server_program
from lib.server_program import (
    NAME,
    ROOT,
    TARGET,
    BuildError,
    build,
    fingerprint,
    sources,
)

# From the format of programs on Linux: 64 bits, and at byte 18 the kind of processor.
LINUX_64_BIT: Final = b"\x7fELF\x02"
ARM_64: Final = b"\xb7\x00"
# What Go itself says about the files of one package. Other makers' packages have no such line.
OWN_FILES: Final = """
{{if .Module}}{{$folder := .Dir}}
{{range .GoFiles}}{{$folder}}/{{.}}
{{end}}{{range .EmbedFiles}}{{$folder}}/{{.}}
{{end}}{{end}}"""
STARTS: Final = re.compile(rf"/{NAME} ([\w-]+)")
# lib/servers.py starts these two. test_servers.py looks at the words.
STARTED_FROM_THE_MAC: Final = {"setup", "check"}


def test_the_program_is_for_a_server_and_always_the_same(tmp_path: Path) -> None:
    (tmp_path / "again").mkdir()
    first = build(tmp_path).read_bytes()
    assert first.startswith(LINUX_64_BIT)
    assert first[18:20] == ARM_64
    assert str(ROOT).encode() not in first
    assert build(tmp_path / "again").read_bytes() == first


def test_code_that_does_not_build_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "go.mod").write_text("module example\n")
    monkeypatch.setattr(server_program, "ROOT", tmp_path)
    with pytest.raises(BuildError, match="could not build"):
        build(tmp_path)


def test_a_mac_without_go_says_how_to_get_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(BuildError, match="brew install go"):
        build(tmp_path)


def test_all_files_of_the_program_are_known() -> None:
    """Otherwise a change in one of them would never reach a server."""
    ask = ["go", "list", "-deps", "-f", OWN_FILES, f"./cmd/{NAME}"]
    said = subprocess.check_output(
        ask, cwd=ROOT, env={**os.environ, **TARGET}, text=True
    )
    files = {Path(line) for line in said.split("\n") if line}
    assert ROOT / "infra/scripts/network.sh" in files
    assert files <= {*sources()}


def test_the_program_knows_every_part_that_something_starts(go_program: Path) -> None:
    """A part with another name would only fail on the server."""
    settings = (ROOT / "internal/setup/files").rglob("*")
    scripts = (ROOT / "infra/scripts").glob("*.sh")
    started = {
        part
        for file in (*settings, *scripts)
        if file.is_file()
        for part in STARTS.findall(file.read_text())
    }
    assert started == {
        "gate",
        "git-remote",
        "agent-tools",
        "git-rules",
        "saved-keys",
        "file-door",
        "exchange-files",
    }
    usage = subprocess.run([go_program], capture_output=True, text=True, check=False)
    known = {*re.findall(r"^  (\S+)", usage.stderr, re.MULTILINE)}
    assert started | STARTED_FROM_THE_MAC <= known


class TestFingerprint:
    @pytest.fixture
    def code(self, tmp_path: Path) -> Path:
        for name in ("cmd", "internal", "infra"):
            shutil.copytree(ROOT / name, tmp_path / name)
        shutil.copy(ROOT / "go.mod", tmp_path)
        assert fingerprint(tmp_path) == fingerprint()
        return tmp_path

    @pytest.mark.parametrize(
        "name",
        [
            "go.mod",
            "cmd/sleipnr-server/main.go",
            "internal/gate/rules.go",
            "internal/setup/files/project/gatekeeper@.service",
            "infra/for_server.go",
            "infra/scripts/network.sh",
        ],
    )
    def test_it_changes_with_the_code(self, code: Path, name: str) -> None:
        with (code / name).open("a") as file:
            file.write("\n// changed\n")
        assert fingerprint(code) != fingerprint()

    def test_it_stays_if_only_a_test_changes(self, code: Path) -> None:
        with (code / "internal/gate/rules_test.go").open("a") as file:
            file.write("\n// changed\n")
        assert fingerprint(code) == fingerprint()

    def test_files_that_macos_makes_do_not_count(self, code: Path) -> None:
        (code / "internal/setup/files/.DS_Store").write_bytes(b"\xff")
        assert fingerprint(code) == fingerprint()
