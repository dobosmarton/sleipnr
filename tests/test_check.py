"""Runs some of the tests that check.sh does, with fake commands and a fake disk.

They must fail when updates stop or when a lock does nothing, because nobody would notice
that otherwise.
"""

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from fakes import INFRA, shell_function

CHECK: Final = (INFRA / "scripts/check.sh").read_text()
DAY: Final = 24 * 60 * 60
LOOKED: Final = "var/lib/apt/periodic/update-success-stamp"
INSTALLED: Final = "var/lib/apt/periodic/upgrade-stamp"
FIRST_START: Final = "etc/machine-id"
SETTINGS: Final = (
    "APT::Periodic::Update-Package-Lists=1",
    "APT::Periodic::Unattended-Upgrade=1",
    "Unattended-Upgrade::Origins-Pattern::=site=pkgs.tailscale.com",
)
WAITING: Final = """\
Listing...
curl/resolute-updates,resolute-security 8.2 arm64 [upgradable from: 8.1]
linux-perf/resolute-updates 7.1 arm64 [upgradable from: 7.0]
rex/stable 1.1 arm64 [upgradable from: 1.0]
tailscale/resolute 1.108 arm64 [upgradable from: 1.106]
"""


NEEDED: Final = "\n".join(
    shell_function(CHECK, name)
    for name in (
        "installed",
        "updates_itself",
        "updates_soon_after_a_start",
        "just_started",
        "in_last_3_days",
        "looked_for_updates",
        "installed_updates",
        "show_waiting_updates",
    )
)


@dataclass(slots=True)
class FakeServer:
    """A server that has been awake for an hour and on which everything is right."""

    root: Path
    settings: tuple[str, ...] = SETTINGS
    package: str = "installed"
    timer: str = "active"
    delay: str = "5min"
    wants: str = "apt-daily.service"
    awake_minutes: int = 60
    waiting: str = "Listing...\n"

    def __post_init__(self) -> None:
        for file in (LOOKED, INSTALLED, FIRST_START):
            (self.root / file).parent.mkdir(parents=True, exist_ok=True)
        self.happened(LOOKED, days_ago=0)
        self.happened(INSTALLED, days_ago=0)
        self.happened(FIRST_START, days_ago=30)

    def happened(self, file: str, days_ago: float) -> None:
        moment = time.time() - days_ago * DAY
        (self.root / file).touch()
        os.utime(self.root / file, (moment, moment))

    def _commands(self) -> str:
        (self.root / "settings").write_text("\n".join(self.settings) + "\n")
        (self.root / "waiting").write_text(self.waiting)
        (self.root / "uptime").write_text(f"{self.awake_minutes * 60}.12 0.00\n")
        return f"""
apt-config() {{ cat "{self.root}/settings"; }}
apt() {{ cat "{self.root}/waiting"; }}
dpkg-query() {{ echo "{self.package}"; }}
systemctl() {{
  case "$*" in
    is-*) [ "{self.timer}" = active ] ;;
    *RandomizedDelayUSec*) echo "{self.delay}" ;;
    *Wants*) echo "{self.wants}" ;;
  esac
}}
"""

    def run(self, name: str) -> subprocess.CompletedProcess[str]:
        script = NEEDED.replace("/proc/uptime", f"{self.root}/uptime")
        for folder in ("/var/lib/apt", "/etc/machine-id"):
            script = script.replace(folder, f"{self.root}{folder}")
        return subprocess.run(
            ["bash", "-uo", "pipefail", "-c", f"{self._commands()}\n{script}\n{name}"],
            capture_output=True,
            text=True,
            check=False,
        )

    def passes(self, name: str) -> bool:
        return self.run(name).returncode == 0


@pytest.fixture
def server(tmp_path: Path) -> FakeServer:
    return FakeServer(tmp_path)


@pytest.mark.parametrize(
    "name",
    [
        "updates_itself",
        "updates_soon_after_a_start",
        "looked_for_updates",
        "installed_updates",
    ],
)
def test_a_server_that_updates_itself_passes(server: FakeServer, name: str) -> None:
    assert server.passes(name)


@pytest.mark.parametrize("missing", SETTINGS)
def test_every_setting_counts(server: FakeServer, missing: str) -> None:
    server.settings = tuple(line for line in SETTINGS if line != missing)
    assert not server.passes("updates_itself")


def test_updates_that_are_switched_off_fail(server: FakeServer) -> None:
    server.settings = tuple(line.replace("=1", "=0") for line in SETTINGS)
    assert not server.passes("updates_itself")


def test_the_program_that_installs_them_must_be_there(server: FakeServer) -> None:
    server.package = "config-files"
    assert not server.passes("updates_itself")


def test_ubuntus_long_wait_after_a_start_fails(server: FakeServer) -> None:
    server.delay = "1h"
    assert not server.passes("updates_soon_after_a_start")


def test_installing_without_looking_first_fails(server: FakeServer) -> None:
    server.wants = ""
    assert not server.passes("updates_soon_after_a_start")


def test_a_stopped_timer_fails(server: FakeServer) -> None:
    server.timer = "inactive"
    assert not server.passes("updates_soon_after_a_start")


@pytest.mark.parametrize(
    ("file", "name"),
    [(LOOKED, "looked_for_updates"), (INSTALLED, "installed_updates")],
)
class TestWhenItLastHappened:
    def test_two_days_ago_is_fine(
        self, server: FakeServer, file: str, name: str
    ) -> None:
        server.happened(file, days_ago=2)
        assert server.passes(name)

    def test_four_days_ago_fails(
        self, server: FakeServer, file: str, name: str
    ) -> None:
        server.happened(file, days_ago=4)
        assert not server.passes(name)

    def test_never_fails(self, server: FakeServer, file: str, name: str) -> None:
        (server.root / file).unlink()
        assert not server.passes(name)

    def test_after_a_long_sleep_it_gets_15_minutes(
        self, server: FakeServer, file: str, name: str
    ) -> None:
        server.happened(file, days_ago=10)
        server.awake_minutes = 14
        assert server.passes(name)
        server.awake_minutes = 15
        assert not server.passes(name)


def test_a_new_server_had_no_updates_yet(server: FakeServer) -> None:
    (server.root / INSTALLED).unlink()
    server.happened(FIRST_START, days_ago=1)
    assert server.passes("installed_updates")


def test_only_updates_that_install_themselves_are_announced(server: FakeServer) -> None:
    server.waiting = WAITING
    news = server.run("show_waiting_updates").stdout
    assert news.startswith("info  ")
    assert news.endswith(": curl tailscale\n")


def test_nothing_is_announced_when_nothing_waits(server: FakeServer) -> None:
    assert server.run("show_waiting_updates").stdout == ""


@pytest.mark.parametrize(
    ("open_unit", "closed_unit", "passes"),
    [
        pytest.param("true", "false", True, id="the lock works"),
        pytest.param("true", "true", False, id="the lock does nothing"),
        pytest.param(
            "false", "false", False, id="nothing gets out, so nothing is proven"
        ),
    ],
)
def test_a_lock_that_does_nothing_is_noticed(
    open_unit: str, closed_unit: str, passes: bool
) -> None:
    script = f"""
INTERNET=(reach-the-internet)
systemd-run() {{
  [ "${{!#}}" = reach-the-internet ] || return 0
  case "$*" in *--property=IPAddressDeny=any*) {closed_unit} ;; *) {open_unit} ;; esac
}}
{shell_function(CHECK, "can_close_the_network")}
can_close_the_network
"""
    done = subprocess.run(["bash", "-uo", "pipefail", "-c", script], check=False)
    assert (done.returncode == 0) == passes
