"""Runs network.sh with stand-ins for the programs that change a server's network."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from fakes import INFRA

ONLINE = "default via 10.20.1.1 dev ens5 proto dhcp src 10.20.1.227 metric 100"
STAND_IN = """#!/bin/bash
name=$(basename "$0")
echo "$name $*" >> "{root}/calls"
case "$name $*" in
  "id -u p1") echo 1001 ;;
  "id -u p2") echo 1002 ;;
  "ip route show default") cat "{root}/route" ;;
  "nft -f -") cat > "{root}/rules" ;;
esac
"""


@dataclass(frozen=True, slots=True)
class FakeServer:
    root: Path

    def run(self, project: str, route: str = ONLINE) -> int:
        (self.root / "route").write_text(route)
        for name in ("id", "ip", "nft", "sysctl", "flock"):
            program = self.root / name
            program.write_text(STAND_IN.format(root=self.root))
            program.chmod(0o755)
        path = f"{self.root}:{os.environ['PATH']}"
        script = ["bash", str(INFRA / "scripts/network.sh"), project]
        return subprocess.run(
            script, env={"PATH": path}, capture_output=True, check=False
        ).returncode

    def calls(self) -> list[str]:
        return (self.root / "calls").read_text().splitlines()

    def rules(self) -> str:
        return (self.root / "rules").read_text()


@pytest.fixture
def server(tmp_path: Path) -> FakeServer:
    return FakeServer(tmp_path)


def test_every_project_has_a_network_and_addresses_of_its_own(
    server: FakeServer,
) -> None:
    assert server.run("p1") == 0
    assert server.run("p2") == 0
    calls = server.calls()
    for number in (1, 2):
        assert f"ip netns add p{number}" in calls
        address = f"address replace 10.213.{number}.2/30 dev eth0"
        assert f"ip -n p{number} {address}" in calls


def test_the_rules_are_there_before_the_network(server: FakeServer) -> None:
    server.run("p1")
    calls = server.calls()
    assert calls.index("nft -f -") < calls.index("ip netns add p1")


def test_a_project_reaches_only_the_internet(server: FakeServer) -> None:
    server.run("p1")
    assert 'oifname != "ens5" reject' in server.rules()
    assert "ip daddr 169.254.169.254 reject" in server.rules()


def test_the_server_passes_on_only_what_the_project_needs(server: FakeServer) -> None:
    server.run("p1")
    (passed_on,) = [call for call in server.calls() if call.startswith("sysctl")]
    assert passed_on.split()[3:] == [
        "net.ipv4.conf.sleipnr1.forwarding=1",
        "net.ipv4.conf.ens5.forwarding=1",
    ]


def test_without_internet_it_fails_and_changes_nothing(server: FakeServer) -> None:
    assert server.run("p1", route="") != 0
    assert server.calls() == ["id -u p1", "ip route show default"]
