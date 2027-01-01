"""Offline tests of how look_at_keys.sh asks the program on a server about its keys."""

import json
import subprocess
from pathlib import Path

from fakes import FakeApi, open_repository
from lib.common import parse
from lib.key_store import NO_KEY_YET, SavedKey
from lib.server_program import ROOT

KEY = "github_pat_made_up"
NOWHERE = "http://127.0.0.1:1"


def look(program: Path, root: Path, api: str) -> subprocess.CompletedProcess[str]:
    """p1 has a key for me/app, and none for me/data."""
    repositories = root / "repositories.json"
    repositories.write_text(json.dumps({"me/app": "app", "me/data": "data"}))
    (root / "me@app").write_text(f"{KEY}\n")
    settings = {
        **dict.fromkeys(("state", "keys", "work", "shared_list"), str(root)),
        **dict.fromkeys(("github", "api"), api),
        "repositories": str(repositories),
    }
    (root / "settings.json").write_text(json.dumps(settings))
    return subprocess.run(
        [program, "saved-keys", "p1", root / "settings.json"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_wizard_understands_what_it_prints(
    tmp_path: Path, api: FakeApi, go_program: Path
) -> None:
    open_repository(api, "me/app")
    done = look(go_program, tmp_path, api.address)
    good, none = (parse(SavedKey, line) for line in done.stdout.splitlines())
    assert good == SavedKey(
        project="p1",
        repository="me/app",
        folder="app",
        login="me",
        expires="2027-03-30",
        problem="",
    )
    assert (none.repository, none.problem) == ("me/data", NO_KEY_YET)


def test_the_key_itself_is_never_printed(
    tmp_path: Path, api: FakeApi, go_program: Path
) -> None:
    open_repository(api, "me/app")
    for github in (api.address, NOWHERE):
        done = look(go_program, tmp_path, github)
        assert KEY not in done.stdout + done.stderr


def test_a_reason_is_all_that_it_says_if_it_cannot_look(
    tmp_path: Path, go_program: Path
) -> None:
    done = look(go_program, tmp_path, NOWHERE)
    assert done.returncode == 1
    assert done.stderr.startswith("GitHub gives no proper answer: ")
    assert done.stderr.count("\n") == 1


def test_it_understands_the_settings_that_a_setup_writes(
    tmp_path: Path, go_program: Path
) -> None:
    """Nobody has named a repository yet, so there is no key to look at."""
    written = ROOT / "internal/setup/files/project/gatekeeper.json"
    settings = tmp_path / "settings.json"
    settings.write_text(written.read_text().replace("{{.Name}}", "p1"))
    look = [str(go_program), "saved-keys", "p1", str(settings)]
    done = subprocess.run(look, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
