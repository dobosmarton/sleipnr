"""Offline tests. No test reaches AWS, Tailscale or a server."""

import json
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import pytest
from fakes import DEV1, EXAMPLE, INFRA, LINK, FakeAws, device, tailnet_with
from lib import servers, sign_in
from lib.common import ConfigError, InfraError, read_config
from lib.devices import Device
from lib.go_programs import GoProgram, SourceCode
from lib.server_config import Server


class TestConfig:
    @pytest.mark.parametrize(
        "change",
        [
            {"name": "Dev 1"},
            {"image": "latest"},
            {"instance_type": "m7g.large"},
            {"disk_gib": 8},
            {"projects": []},
            {"projects": ["my-client"]},
            {"extra": 1},
        ],
        ids=lambda change: next(iter(change)),
    )
    def test_a_wrong_value_is_refused(
        self, tmp_path: Path, change: dict[str, object]
    ) -> None:
        path = tmp_path / "server.json"
        path.write_text(json.dumps({**json.loads(EXAMPLE.read_text()), **change}))
        with pytest.raises(ConfigError, match=next(iter(change))):
            read_config(Server, path)

    def test_the_values_have_the_names_the_template_uses(self) -> None:
        template = (INFRA / "aws/server.yaml").read_text()
        for name in servers.template_values(DEV1):
            assert f"\n  {name}:\n" in template


class TestApply:
    @pytest.mark.parametrize("exists", [True, False])
    def test_a_change_is_deployed_protected_and_checked(self, exists: bool) -> None:
        aws = FakeAws(exists=exists, replacement="False")
        servers.apply(aws, DEV1)
        order = ["deploy", "set-stack-policy", "describe-security-groups"]
        assert [action for action in aws.asked if action in order] == order

    def test_without_a_change_nothing_is_deployed(self) -> None:
        aws = FakeAws()
        servers.apply(aws, DEV1)
        assert "deploy" not in aws.asked
        assert "set-stack-policy" in aws.asked

    def test_an_open_firewall_is_an_error(self) -> None:
        with pytest.raises(InfraError, match="not closed"):
            servers.apply(FakeAws(inbound=[{"FromPort": 22}]), DEV1)


@dataclass(slots=True)
class FakeServer:
    """Notes what runs on it as root."""

    works: bool = True
    ran: list[Sequence[str]] = field(default_factory=list)

    def send(
        self, _to: Device, account: str, command: Sequence[str], source: IO[bytes]
    ) -> bool:
        assert account == "ubuntu"
        assert source.read() == b"the program"
        as_root = ("sudo", "bash", "-euc", servers.RUN_PROGRAM, "bash")
        assert command[: len(as_root)] == as_root
        self.ran.append(command[len(as_root) :])
        return self.works


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    def build(_self: GoProgram, folder: Path) -> Path:
        (folder / "program").write_text("the program")
        return folder / "program"

    fake = FakeServer()
    dev1 = tailnet_with(device("dev1", ["tag:server"]))
    monkeypatch.setattr(servers, "read_tailnet", lambda: dev1)
    monkeypatch.setattr(GoProgram, "build", build)
    monkeypatch.setattr(servers, "send_to_server", fake.send)
    return fake


class TestSetUp:
    def test_the_server_gets_its_order(self, server: FakeServer) -> None:
        servers.set_up(DEV1)
        assert server.ran == [("setup", servers.setup_id(DEV1), "dev1", "p1")]

    def test_one_that_fails_is_an_error(self, server: FakeServer) -> None:
        server.works = False
        with pytest.raises(InfraError, match="did not finish"):
            servers.set_up(DEV1)

    @pytest.mark.parametrize("change", [{"name": "dev2"}, {"projects": ["p1", "p2"]}])
    def test_another_order_has_another_id(self, change: dict[str, object]) -> None:
        other = DEV1.model_copy(update=change)
        assert servers.setup_id(other) != servers.setup_id(DEV1)

    def test_a_change_in_the_program_needs_a_new_setup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        before = servers.setup_id(DEV1)
        monkeypatch.setattr(SourceCode, "fingerprint", lambda _self: "another one")
        assert servers.setup_id(DEV1) != before


class TestConnect:
    def test_a_connected_project_needs_no_sign_in(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ready = tailnet_with(device("dev1", ["tag:server"]), device("dev1-p1", []))
        monkeypatch.setattr(servers, "read_tailnet", lambda: ready)
        servers.connect(DEV1)
        assert '"p1": "100.64.0.9"' in capsys.readouterr().out

    def test_a_server_that_pauses_during_a_sign_in_is_reported(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        paused = device("dev1", ["tag:server"], online=False)
        signed_in = tailnet_with(paused, device("dev1-p1", []))
        monkeypatch.setattr(servers, "read_tailnet", lambda: signed_in)
        with pytest.raises(InfraError, match="paused"):
            servers.connect(DEV1)

    def test_an_old_device_is_not_taken_for_a_new_server(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        old = tailnet_with(device("dev1", ["tag:server"], online=False))
        monkeypatch.setattr(servers, "read_tailnet", lambda: old)
        with pytest.raises(InfraError, match="offline"):
            servers.join(FakeAws(), DEV1)


class TestCheck:
    @pytest.mark.parametrize(
        ("others", "open_ports", "problem"),
        [
            ([], {443}, "Run connect"),
            ([device("dev1-p1", [], online=False)], {443}, "Run connect"),
            ([device("dev1-p1", [])], set(), "must reach"),
            ([device("dev1-p1", [])], {443, 22}, "must reach"),
        ],
        ids=["missing", "offline", "blocked", "too open"],
    )
    def test_a_project_that_does_not_work_fails_the_check(
        self,
        monkeypatch: pytest.MonkeyPatch,
        others: list[Device],
        open_ports: set[int],
        problem: str,
    ) -> None:
        monkeypatch.setattr(servers, "is_open", lambda _, port: port in open_ports)
        with pytest.raises(InfraError, match=problem):
            servers.check_project(tailnet_with(*others), "dev1-p1")

    def test_a_failed_test_on_the_server_fails_the_check(
        self,
        server: FakeServer,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        server.works = False
        monkeypatch.setattr(servers, "is_open", lambda _, port: port == 22)
        with pytest.raises(InfraError, match="At least one test failed"):
            servers.check(FakeAws(), DEV1)
        assert server.ran == [("check", tailnet_with().this_mac.address, "p1")]
        assert "All tests passed" not in capsys.readouterr().out


class TestTheProgramOnTheServer:
    """Runs the real script, with a folder and a program of its own."""

    @staticmethod
    def run(folder: Path, program: str) -> subprocess.CompletedProcess[str]:
        script = servers.RUN_PROGRAM.replace(servers.SETUP_FOLDER, str(folder))
        command = ["bash", "-euc", script, "bash", "check", "100.64.0.1", "p1", "p2"]
        return subprocess.run(
            command, input=program, capture_output=True, text=True, check=False
        )

    def test_the_program_gets_everything_and_its_result_counts(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / "new"
        done = self.run(folder, '#!/bin/sh\necho "$@"\nexit 3\n')
        assert (done.stdout, done.returncode) == ("check 100.64.0.1 p1 p2\n", 3)
        assert folder.stat().st_mode & 0o777 == 0o700

    @pytest.mark.parametrize(
        "program", ["#!/bin/sh\n", "#!/bin/sh\nexit 1\n", "#!/not/there\n"]
    )
    def test_the_program_is_gone_afterwards(self, tmp_path: Path, program: str) -> None:
        done = self.run(tmp_path, program)
        assert (done.returncode == 0) == (program == "#!/bin/sh\n")
        assert list(tmp_path.iterdir()) == []


class TestConnectingAProject:
    @pytest.fixture
    def opened(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """Sign-in links that were opened. Waiting looks three times and never sleeps."""
        opened: list[str] = []

        def wait[T](what: str, look: Callable[[], T | None]) -> T:
            for _ in range(3):
                if (found := look()) is not None:
                    return found
            raise AssertionError(f"waited too long for {what}")

        monkeypatch.setattr(servers, "wait_for", wait)
        monkeypatch.setattr(sign_in, "open_link", opened.append)
        return opened

    def test_one_that_was_just_approved_needs_no_link(
        self, opened: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host = device("dev1", ["tag:server"])
        still_offline = tailnet_with(host, device("dev1-p1", [], online=False))
        online = tailnet_with(host, device("dev1-p1", []))
        answers = iter([still_offline, still_offline, online])
        monkeypatch.setattr(servers, "read_tailnet", lambda: next(answers, online))
        monkeypatch.setattr(servers, "rex_sign_in_link", lambda *_arguments: None)
        assert servers.connect_project(DEV1, "p1").name == "dev1-p1"
        assert opened == []

    def test_a_new_one_is_approved_after_its_link_was_opened(
        self, opened: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host = device("dev1", ["tag:server"])
        now = [tailnet_with(host)]
        monkeypatch.setattr(servers, "read_tailnet", lambda: now[-1])
        monkeypatch.setattr(servers, "rex_sign_in_link", lambda *_arguments: LINK)

        def approve() -> None:
            assert opened == [LINK]
            now.append(tailnet_with(host, device("dev1-p1", [])))

        assert servers.connect_project(DEV1, "p1", approve).name == "dev1-p1"

    def test_you_are_told_to_click_connect_for_the_right_device(
        self,
        opened: list[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        told: list[str] = []
        monkeypatch.setattr(sign_in, "your_turn", told.append)
        servers.open_connect_page("dev1-p1", LINK)
        assert opened == [LINK]
        assert "shows the device dev1-p1, and click Connect" in told[0]


class TestOpenShell:
    @pytest.mark.parametrize(
        ("account", "command"),
        [("p1", servers.PROJECT_SHELL), ("ubuntu", servers.SHELL)],
    )
    def test_a_project_shell_opens_in_the_projects_network(
        self,
        monkeypatch: pytest.MonkeyPatch,
        account: str,
        command: tuple[str, ...],
    ) -> None:
        dev1 = device("dev1", ["tag:server"])
        opened: list[tuple[object, ...]] = []
        monkeypatch.setattr(servers, "read_tailnet", lambda: tailnet_with(dev1))
        monkeypatch.setattr(
            servers, "open_terminal", lambda *asked: opened.append(asked)
        )
        servers.open_shell(DEV1, account)
        assert opened == [(dev1, account, command)]

    def test_a_project_shell_also_takes_a_script(self) -> None:
        """With --pty alone, a script on standard input would wait forever."""
        assert {"--pty", "--pipe"} <= set(servers.PROJECT_SHELL)

    def test_an_unknown_account_is_refused(self) -> None:
        with pytest.raises(InfraError, match="no root"):
            servers.open_shell(DEV1, "root")
