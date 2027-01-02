"""Tests of how the wizard syncs, with the real programs of this Mac and of a server.

Which file goes where, and what an agent might try, is tested in internal/mac/filesync.
"""

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from fakes import DEV1, script
from lib.common import ConfigError
from lib.config_files import ConfigFiles
from lib.file_sync import (
    allow_full_keys,
    compare_now,
    start_over,
    sync_now,
)
from lib.go_programs import ROOT
from lib.mac_program import MacProgramError
from lib.server_config import Server, Source
from lib.shared_folder import (
    MAX_BYTES_HERE,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_ONE_WAY_BYTES,
)
from lib.shared_list import shared_list
from lib.sources import folder_name

LONG_AGO: Final = 1_700_000_000
LIMITS: Final = {
    "MaxFileBytes": MAX_FILE_BYTES,
    "MaxOneWayBytes": MAX_ONE_WAY_BYTES,
    "MaxFiles": MAX_FILES,
    "maxBytesHere": MAX_BYTES_HERE,
}


@dataclass(frozen=True, slots=True)
class Pair:
    """The folder "app" on this Mac and on a server, which is only another folder here."""

    files: ConfigFiles
    mac: Path
    server: Path
    source: Source
    told: list[str]

    def share(self, *sources: Source) -> None:
        config = DEV1.model_copy(update={"sources": {"p1": [*sources]}})
        self.files.save_server(config)

    def sync(self) -> list[str]:
        return [one.text for one in sync_now(self.files, "p1", self.told.append)]


def write(path: Path, text: str) -> None:
    """As if it was written a while ago. What is newer waits."""
    path.write_text(text)
    os.utime(path, (LONG_AGO, LONG_AGO))


def use_tailscale(folder: Path, *, online: bool) -> None:
    server = {
        "DNSName": "dev1.example.ts.net.",
        "TailscaleIPs": ["100.64.0.1"],
        "Online": online,
        "Tags": ["tag:server"],
        "sshHostKeys": ["ssh-ed25519 AAAA"],
    }
    answer = json.dumps({"BackendState": "Running", "Peer": {"1": server}})
    script(folder / "tailscale", f"echo '{answer}'")


@pytest.fixture
def pair(go_program: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Pair:
    for folder in ("mac/app", "work/app/.git", "bin"):
        (tmp_path / folder).mkdir(parents=True)
    places = f"'{tmp_path}/work' '{tmp_path}/list.json'"
    script(tmp_path / "bin/ssh", f"exec '{go_program}' exchange-files {places}")
    use_tailscale(tmp_path / "bin", online=True)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    mac = tmp_path / "mac/app"
    source = Source(place=str(mac), private_files=[".env"], shared_files=["list"])
    files = ConfigFiles("dev1", tmp_path / "private")
    pair = Pair(files, mac, tmp_path / "work/app", source, [])
    pair.share(source)
    (tmp_path / "list.json").write_text(shared_list(files.server(), "p1"))
    return pair


def test_afterwards_both_sides_are_the_same(pair: Pair) -> None:
    write(pair.mac / ".env", "a key")
    write(pair.server / "list", "from the agent")
    (before,) = compare_now(pair.files, "p1")
    assert (before.name, before.different) == ("app", 2)
    assert pair.sync() == ["2 files are the same on both sides"]
    (after,) = compare_now(pair.files, "p1")
    assert (after.different, after.refused) == (0, {})
    assert (pair.server / ".env").read_text() == "a key"
    assert (pair.mac / "list").read_text() == "from the agent"


def test_news_arrive_also_if_another_folder_has_a_problem(pair: Pair) -> None:
    pair.share(pair.source, Source(place="/other", private_files=[".env"]))
    write(pair.server / "list", "\x7fELF")
    with pytest.raises(MacProgramError, match=r"^other isn't on the server yet$"):
        pair.sync()
    assert pair.told == ["app: list stays on the server, because it is a program."]


def test_a_sleeping_server_is_a_problem_to_read(pair: Pair, tmp_path: Path) -> None:
    use_tailscale(tmp_path / "bin", online=False)
    with pytest.raises(MacProgramError, match="dev1 is paused or offline"):
        pair.sync()


def test_after_starting_over_an_older_disk_changes_nothing_here(pair: Pair) -> None:
    write(pair.mac / "list", "from today")
    pair.sync()
    write(pair.server / "list", "from yesterday")
    start_over(pair.files, "p1")
    pair.sync()
    assert (pair.mac / "list").read_text() == "from today"


def test_a_full_key_goes_only_after_your_yes(pair: Pair) -> None:
    write(pair.mac / ".env", "full")
    write(pair.mac / ".env.sleipnr", "limited")
    pair.sync()
    (pair.mac / ".env.sleipnr").unlink()
    pair.sync()
    assert (pair.server / ".env").read_text() == "limited"
    allow_full_keys(pair.files, "p1", pair.source)
    pair.sync()
    assert (pair.server / ".env").read_text() == "full"


class TestBothLanguagesHaveTheSameRules:
    """The wizard asks by those in Python, and the sync follows those in Go."""

    def test_for_sizes(self) -> None:
        code = "\n".join(
            file.read_text()
            for part in ("mac/filesync", "sharing")
            for file in (ROOT / "internal" / part).glob("*.go")
        )
        found = {
            name: int(number) << int(shift or 0)
            for name, number, shift in re.findall(
                r"^(?:const|\t)\s*(\w+) = ([\d_]+)(?: << (\d+))?$", code, re.MULTILINE
            )
        }
        assert {name: found[name] for name in LIMITS} == LIMITS

    def test_for_what_becomes_a_part_of_other_names(self) -> None:
        """The name of the server, its region, and its projects."""
        code = (ROOT / "internal/mac/config/config.go").read_text()
        there = re.findall(r"regexp\.MustCompile\(`(.+)`\)", code)
        here = json.dumps(Server.model_json_schema())
        assert len(there) == 3
        assert [
            rule for rule in there if f'"pattern": {json.dumps(rule)}' not in here
        ] == []

    @pytest.mark.parametrize(
        "place",
        [
            "/work/My App",
            "/work/app.git/",
            "/work/-Ünder.",
            "https://example.com/team/app.git",
            "git@example.com:app.git",
        ],
    )
    def test_for_the_name_of_a_folder(self, pair: Pair, place: str) -> None:
        source = Source(place=place, folder="/work", private_files=[".env"])
        pair.share(source)
        start_over(pair.files, "p1")
        remembered = pair.files.shared_folder / "p1"
        folders = [one.name for one in remembered.iterdir() if one.is_dir()]
        assert folders == [folder_name(source)]

    @pytest.mark.parametrize("kind", ["private_files", "copied_files", "shared_files"])
    def test_for_the_names_of_files(self, pair: Pair, kind: str) -> None:
        names = (
            "a",
            "a b",
            "a/.b",
            ".a",
            "../a",
            "/a",
            "a//b",
            "a/",
            ".",
            "",
            "a\u200b",
        )
        config = json.loads(pair.files.server_path.read_text())
        for place in ("/work/app", "git@example.com:app.git"):
            for name in names:
                config["sources"] = {"p1": [{"place": place, kind: [name]}]}
                pair.files.server_path.write_text(json.dumps(config))
                here, there = is_valid_here(pair), is_valid_there(pair)
                assert here == there, (place, name)


def is_valid_here(pair: Pair) -> bool:
    try:
        pair.files.server()
    except ConfigError:
        return False
    return True


def is_valid_there(pair: Pair) -> bool:
    shutil.rmtree(pair.files.shared_folder, ignore_errors=True)
    try:
        start_over(pair.files, "p1")
    except MacProgramError as problem:
        assert "is not valid" in str(problem)
        return False
    return True
