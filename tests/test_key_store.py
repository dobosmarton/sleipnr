"""Offline tests of how keys for GitHub get to a server, and what comes back."""

import json
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import pytest
from fakes import DEV1, INFRA, device, tailnet_with
from lib import key_store
from lib.devices import Device
from lib.key_store import (
    KeyStoreError,
    NewKey,
    look_at_keys,
    save_repositories,
    try_connection,
)
from pydantic import SecretStr

KEY = "github_pat_made_up"
NEW = NewKey("me/app", SecretStr(KEY))


@dataclass
class FakeServer:
    """Remembers what it should run, and says what a test wants."""

    works: bool = True
    says: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    arguments: list[Sequence[str]] = field(default_factory=list)
    accounts: list[str] = field(default_factory=list)

    def run(
        self,
        _device: Device,
        script: str,
        arguments: Sequence[str],
        show: Callable[[str], None] = print,
        _confirm: object = None,
    ) -> bool:
        self.scripts.append(script)
        self.arguments.append(arguments)
        for line in self.says:
            show(line)
        return self.works

    def send(
        self,
        _device: Device,
        account: str,
        command: Sequence[str],
        _nothing: IO[bytes],
        show: Callable[[str], None],
    ) -> bool:
        self.accounts.append(account)
        return self.run(_device, "", command, show)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    fake = FakeServer()
    here = tailnet_with(device("dev1", ["tag:server"]))
    monkeypatch.setattr(key_store, "read_tailnet", lambda: here)
    monkeypatch.setattr(key_store, "run_on_server", fake.run)
    monkeypatch.setattr(key_store, "send_to_server", fake.send)
    return fake


def refuse(_link: str) -> None:
    raise AssertionError("nobody asked for a sign-in")


class TestLooking:
    def test_each_line_is_one_repository(self, server: FakeServer) -> None:
        about = {"project": "p1", "repository": "me/app", "folder": "app"}
        state = {"login": "me", "expires": "", "problem": "GitHub doesn't accept it"}
        server.says = [json.dumps({**about, **state}) + "\n"]
        (found,) = look_at_keys(DEV1, refuse)
        assert found.model_dump() == {**about, **state}
        assert server.arguments == [["p1"]]

    def test_a_server_that_cannot_look_says_why(self, server: FakeServer) -> None:
        server.works, server.says = False, ["GitHub gives no proper answer: 502\n"]
        with pytest.raises(KeyStoreError, match=r"no proper answer: 502$"):
            look_at_keys(DEV1, refuse)


class TestSaving:
    def test_the_key_is_never_an_argument(self, server: FakeServer) -> None:
        save_repositories(DEV1, "p1", {"me/app": "app", "me/data": "data"}, NEW)
        assert server.arguments == [["p1", "me/app", "app", "me/data", "data"]]
        assert server.scripts[0].startswith(
            f"NEW_KEY_FOR=me/app\nNEW_KEY={KEY}\n#!/bin/bash\n"
        )

    def test_without_a_new_key_only_the_list_changes(self, server: FakeServer) -> None:
        save_repositories(DEV1, "p1", {})
        assert server.arguments == [["p1"]]
        assert server.scripts[0].startswith("#!/bin/bash\n")

    def test_a_key_is_never_shown(self) -> None:
        assert KEY not in repr(NEW)

    def test_a_server_that_did_not_save_it_is_an_error(
        self, server: FakeServer
    ) -> None:
        server.works = False
        with pytest.raises(KeyStoreError, match="did not save") as caught:
            save_repositories(DEV1, "p1", {"me/app": "app"}, NEW)
        assert KEY not in str(caught.value)


class TestConnection:
    def test_it_is_tried_as_the_project_and_inside_its_network(
        self, server: FakeServer
    ) -> None:
        try_connection(DEV1, "p1", "me/app")
        assert server.accounts == ["p1"]
        assert server.arguments[0][:2] == ["systemd-run", "--user"]
        assert server.arguments[0][-1] == "me/app"

    def test_what_git_said_is_passed_on(self, server: FakeServer) -> None:
        server.works, server.says = False, ["fatal: no\n"]
        with pytest.raises(KeyStoreError, match=r"reach me/app: fatal: no$"):
            try_connection(DEV1, "p1", "me/app")


class TestOnTheServer:
    """The part of github.sh that keeps the keys, with a folder of our own."""

    @pytest.fixture
    def folder(self, tmp_path: Path) -> Path:
        (tmp_path / "keys").mkdir()
        (tmp_path / "keys/me@app").write_text("old-app\n")
        (tmp_path / "keys/me@data").write_text("old-data\n")
        return tmp_path

    @staticmethod
    def save(folder: Path, *pairs: str, new: NewKey | None = None) -> dict[str, str]:
        """The keys that are there afterwards."""
        script = (INFRA / "scripts/github.sh").read_text()
        functions = script[
            script.index("keep_keys() {") : script.index("rules_for_git() {")
        ]
        only_root_can = "chgrp() { :; }"
        setting = f"project=p1 folder='{folder}'"
        start = f"{new.as_settings() if new else ''}{only_root_can}\n{setting}\n"
        subprocess.run(
            ["bash", "-euo", "pipefail", "-s", "--", *pairs],
            input=f'{start}{functions}save_for_gatekeeper "$@"\n',
            text=True,
            check=True,
        )
        files = (folder / "keys").iterdir()
        return {file.name: file.read_text().strip() for file in files}

    def test_a_new_key_leaves_the_others_as_they_are(self, folder: Path) -> None:
        keys = self.save(folder, "me/app", "app", "me/data", "data", new=NEW)
        assert keys == {"me@app": KEY, "me@data": "old-data"}

    def test_what_is_not_named_is_gone(self, folder: Path) -> None:
        assert self.save(folder, "me/data", "data") == {"me@data": "old-data"}
        assert self.save(folder) == {}

    def test_a_repository_can_be_named_before_it_has_a_key(self, folder: Path) -> None:
        keys = self.save(folder, "me/app", "app", "me/web", "web")
        assert keys == {"me@app": "old-app"}
        listed = json.loads((folder / "repositories.json").read_text())
        assert listed == {"me/app": "app", "me/web": "web"}

    def test_nobody_else_can_read_them(self, folder: Path) -> None:
        self.save(folder, "me/app", "app", new=NEW)
        assert (folder / "keys").stat().st_mode & 0o777 == 0o750
        assert (folder / "keys/me@app").stat().st_mode & 0o777 == 0o640

    def test_nothing_else_stays_behind(self, folder: Path) -> None:
        self.save(folder, "me/app", "app", new=NEW)
        names = {file.name for file in folder.iterdir()}
        assert names == {"keys", "repositories.json"}
