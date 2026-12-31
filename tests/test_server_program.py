"""Offline tests of the build. It is the real one, for the kind of computer a server is."""

import shutil
from pathlib import Path
from typing import Final

import pytest
from lib import server_program
from lib.server_program import ROOT, BuildError, build, fingerprint

# From the format of programs on Linux: 64 bits, and at byte 18 the kind of processor.
LINUX_64_BIT: Final = b"\x7fELF\x02"
ARM_64: Final = b"\xb7\x00"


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
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    with pytest.raises(BuildError, match="brew install go"):
        build(tmp_path)


class TestFingerprint:
    @pytest.fixture
    def code(self, tmp_path: Path) -> Path:
        for name in ("cmd", "internal"):
            shutil.copytree(ROOT / name, tmp_path / name)
        shutil.copy(ROOT / "go.mod", tmp_path)
        assert fingerprint(tmp_path) == fingerprint()
        return tmp_path

    @pytest.mark.parametrize(
        "name", ["go.mod", "cmd/sleipnr-server/main.go", "internal/gate/rules.go"]
    )
    def test_it_changes_with_the_code(self, code: Path, name: str) -> None:
        with (code / name).open("a") as file:
            file.write("\n// changed\n")
        assert fingerprint(code) != fingerprint()

    def test_it_stays_if_only_a_test_changes(self, code: Path) -> None:
        with (code / "internal/gate/rules_test.go").open("a") as file:
            file.write("\n// changed\n")
        assert fingerprint(code) == fingerprint()
