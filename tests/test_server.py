"""Offline tests. No test reaches AWS, Tailscale or a server."""

import json
from pathlib import Path

import pytest
import server
from fakes import DEV1, EXAMPLE, INFRA, FakeAws, device, tailnet_with
from lib.common import ConfigError, InfraError, read_config
from lib.devices import Device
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
        for name in server.template_values(DEV1):
            assert f"\n  {name}:\n" in template


class TestApply:
    @pytest.mark.parametrize("exists", [True, False])
    def test_a_change_is_deployed_protected_and_checked(self, exists: bool) -> None:
        aws = FakeAws(exists=exists, replacement="False")
        server.apply(aws, DEV1)
        order = ["deploy", "set-stack-policy", "describe-security-groups"]
        assert [action for action in aws.asked if action in order] == order

    def test_without_a_change_nothing_is_deployed(self) -> None:
        aws = FakeAws()
        server.apply(aws, DEV1)
        assert "deploy" not in aws.asked
        assert "set-stack-policy" in aws.asked

    def test_an_open_firewall_is_an_error(self) -> None:
        with pytest.raises(InfraError, match="not closed"):
            server.apply(FakeAws(inbound=[{"FromPort": 22}]), DEV1)


class TestConnect:
    def test_a_connected_project_needs_no_sign_in(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ready = tailnet_with(device("dev1", ["tag:server"]), device("dev1-p1", []))
        monkeypatch.setattr(server, "read_tailnet", lambda: ready)
        server.connect(DEV1)
        assert '"p1": "100.64.0.9"' in capsys.readouterr().out

    def test_a_server_that_pauses_during_a_sign_in_is_reported(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        paused = device("dev1", ["tag:server"], online=False)
        signed_in = tailnet_with(paused, device("dev1-p1", []))
        monkeypatch.setattr(server, "read_tailnet", lambda: signed_in)
        with pytest.raises(InfraError, match="paused"):
            server.connect(DEV1)

    def test_an_old_device_is_not_taken_for_a_new_server(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        old = tailnet_with(device("dev1", ["tag:server"], online=False))
        monkeypatch.setattr(server, "read_tailnet", lambda: old)
        with pytest.raises(InfraError, match="offline"):
            server.join(FakeAws(), DEV1)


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
        monkeypatch.setattr(server, "is_open", lambda _, port: port in open_ports)
        with pytest.raises(InfraError, match=problem):
            server.check_project(tailnet_with(*others), "dev1-p1")
